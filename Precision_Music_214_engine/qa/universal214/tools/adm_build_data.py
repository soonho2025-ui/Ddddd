"""Build the BS.2051 layout table and the BS.2094 common-definition table used by adm214.

Sources (read once, at build time; the engine itself does not need them):
  * ITU-R BS.2051 loudspeaker layouts, as tabulated in the EBU ADM Renderer's ``2051_layouts.yaml``
  * ITU-R BS.2094 common definitions, as shipped in the EBU ADM Renderer's ``2094_common_definitions.xml``
Usage: adm_build_data.py EAR_PACKAGE_DIR OUT_DIR
"""
import json
import os
import sys
import xml.etree.ElementTree as ET

import yaml  # build-time only


def layouts(path):
    out = {}
    for lay in yaml.safe_load(open(path)):
        chans = []
        for c in lay["channels"]:
            p = c["position"]
            chans.append({"name": c["name"], "az": float(p["az"]), "el": float(p["el"]), "lfe": bool(c.get("is_lfe", False)),
                          "az_range": c.get("az_range"), "el_range": c.get("el_range")})
        out[lay["name"]] = chans
    return out


def _strip(tag):
    return tag.split("}")[-1]


def common(path):
    root = ET.parse(path).getroot()
    chans, packs, tracks, streams = {}, {}, {}, {}
    for el in root.iter():
        t = _strip(el.tag)
        if t == "audioChannelFormat":
            bf = [b for b in el if _strip(b.tag) == "audioBlockFormat"]
            ent = {"name": el.get("audioChannelFormatName"), "type": el.get("typeDefinition") or el.get("typeLabel")}
            freq = [f for f in el if _strip(f.tag) == "frequency"]
            for f in freq:
                ent["frequency_" + f.get("typeDefinition", "")] = float(f.text)
            if bf:
                b = bf[0]
                ent["labels"] = [s.text for s in b if _strip(s.tag) == "speakerLabel"]
                pos = {}
                for p in b:
                    if _strip(p.tag) == "position":
                        pos[p.get("coordinate") + (":" + p.get("bound") if p.get("bound") else "")] = float(p.text)
                ent["position"] = pos
                for k in ("order", "degree", "normalization", "nfcRefDist", "screenRef"):
                    for p in b:
                        if _strip(p.tag) == k:
                            ent[k] = p.text
            chans[el.get("audioChannelFormatID")] = ent
        elif t == "audioPackFormat":
            packs[el.get("audioPackFormatID")] = {
                "name": el.get("audioPackFormatName"), "type": el.get("typeDefinition") or el.get("typeLabel"),
                "channels": [c.text for c in el if _strip(c.tag) == "audioChannelFormatIDRef"],
                "packs": [c.text for c in el if _strip(c.tag) == "audioPackFormatIDRef"]}
        elif t == "audioTrackFormat":
            tracks[el.get("audioTrackFormatID")] = [c.text for c in el if _strip(c.tag) == "audioStreamFormatIDRef"]
        elif t == "audioStreamFormat":
            streams[el.get("audioStreamFormatID")] = [c.text for c in el if _strip(c.tag) == "audioChannelFormatIDRef"]
    return {"channels": chans, "packs": packs, "tracks": tracks, "streams": streams}


def main():
    ear_dir, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "bs2051_layouts.json"), "w") as fh:
        json.dump({"source": "ITU-R BS.2051 (tabulated in EBU ADM Renderer 2051_layouts.yaml)",
                   "layouts": layouts(os.path.join(ear_dir, "core", "data", "2051_layouts.yaml"))}, fh, indent=1)
    with open(os.path.join(out, "bs2094_common.json"), "w") as fh:
        json.dump(dict(source="ITU-R BS.2094 common definitions (EBU ADM Renderer 2094_common_definitions.xml)",
                       **common(os.path.join(ear_dir, "fileio", "adm", "data", "2094_common_definitions.xml"))), fh)


if __name__ == "__main__":
    main()
