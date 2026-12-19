"""Validate adm214 against the EBU ADM Renderer (ear), the ITU-R BS.2127 reference implementation.

1. Point source panner: native gains vs the reference "psp_pvs" test vectors shipped with ear (31 x 15 grid of
   directions per layout).
2. Whole files: ADM BWF test files generated here (objects, motion, jumpPosition interpolation, object timing,
   nested objects with gain/mute, BS.2094 common-definition beds, chna-only files, features the native renderer
   refuses) rendered natively and with ``ear-render`` for every BS.2051 layout; maximum sample difference.

Usage: adm_validate.py OUT_DIR [--ear-python PATH]
"""
import argparse
import json
import os
import struct
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
from qa.universal214 import adm214 as A  # noqa: E402

LAYOUTS = ["0+2+0", "0+5+0", "2+5+0", "4+5+0", "4+5+1", "3+7+0", "4+9+0", "9+10+3", "0+7+0", "4+7+0"]
SR = 48000


def chna_bytes(entries, n_tracks):
    body = struct.pack("<HH", n_tracks, len(entries))
    for idx, uid, tref, pref in entries:
        body += struct.pack("<H", idx) + uid.encode().ljust(12, b"\0") + tref.encode().ljust(14, b"\0") + \
            pref.encode().ljust(11, b"\0") + b"\0"
    return body


def t(sec):
    h = int(sec // 3600); m = int(sec % 3600 // 60); s = sec - 3600 * h - 60 * m
    return "%02d:%02d:%08.5f" % (h, m, s)


class Doc:
    def __init__(self):
        self.objs, self.packs, self.chans, self.streams, self.tracks, self.uids = [], [], [], [], [], []
        self.content_refs, self.chna = [], []
        self.n = 0
        self.track = 0

    def obj_channel(self, name, blocks, start=None, duration=None, gain_db=None, mute=False, extra_obj="",
                    add_to_content=True, typ="Objects"):
        self.n += 1
        k = 0x1000 + self.n
        tl = "0003" if typ == "Objects" else "0001"
        ac, ap, as_, at = "AC_%s%04x" % (tl, k), "AP_%s%04x" % (tl, k), "AS_%s%04x" % (tl, k), "AT_%s%04x_01" % (tl, k)
        self.track += 1
        atu = "ATU_%08x" % self.track
        bl = []
        for i, b in enumerate(blocks):
            attrs = ""
            if "rtime" in b:
                attrs = ' rtime="%s" duration="%s"' % (t(b["rtime"]), t(b["duration"]))
            inner = "".join('<position coordinate="%s">%s</position>' % (c, b[c]) for c in ("azimuth", "elevation", "distance") if c in b)
            if "labels" in b:
                inner = "".join("<speakerLabel>%s</speakerLabel>" % l for l in b["labels"]) + inner
            if "gain" in b:
                inner += "<gain>%s</gain>" % b["gain"]
            if "jump" in b:
                il = b["jump"]
                inner += '<jumpPosition%s>1</jumpPosition>' % ("" if il is None else ' interpolationLength="%s"' % il)
            for kk in ("width", "height", "depth", "diffuse"):
                if kk in b:
                    inner += "<%s>%s</%s>" % (kk, b[kk], kk)
            bl.append('<audioBlockFormat audioBlockFormatID="AB_%s%04x_%08x"%s>%s</audioBlockFormat>' % (tl, k, i + 1, attrs, inner))
        self.chans.append('<audioChannelFormat audioChannelFormatID="%s" audioChannelFormatName="%s" typeLabel="%s" '
                          'typeDefinition="%s">%s</audioChannelFormat>' % (ac, name, tl, typ, "".join(bl)))
        self.packs.append('<audioPackFormat audioPackFormatID="%s" audioPackFormatName="%s" typeLabel="%s" typeDefinition="%s">'
                          '<audioChannelFormatIDRef>%s</audioChannelFormatIDRef></audioPackFormat>' % (ap, name, tl, typ, ac))
        self.streams.append('<audioStreamFormat audioStreamFormatID="%s" audioStreamFormatName="%s" formatLabel="0001" '
                            'formatDefinition="PCM"><audioChannelFormatIDRef>%s</audioChannelFormatIDRef>'
                            '<audioTrackFormatIDRef>%s</audioTrackFormatIDRef></audioStreamFormat>' % (as_, name, ac, at))
        self.tracks.append('<audioTrackFormat audioTrackFormatID="%s" audioTrackFormatName="%s" formatLabel="0001" '
                           'formatDefinition="PCM"><audioStreamFormatIDRef>%s</audioStreamFormatIDRef></audioTrackFormat>' % (at, name, as_))
        self.uids.append('<audioTrackUID UID="%s"><audioTrackFormatIDRef>%s</audioTrackFormatIDRef>'
                         '<audioPackFormatIDRef>%s</audioPackFormatIDRef></audioTrackUID>' % (atu, at, ap))
        self.chna.append((self.track, atu, at, ap))
        ao = "AO_%04x" % (0x1000 + self.n)
        attrs = ""
        if start is not None:
            attrs += ' start="%s" duration="%s"' % (t(start), t(duration))
        inner = "<audioPackFormatIDRef>%s</audioPackFormatIDRef><audioTrackUIDRef>%s</audioTrackUIDRef>" % (ap, atu)
        if gain_db is not None:
            inner += '<gain gainUnit="dB">%s</gain>' % gain_db
        if mute:
            inner += "<mute>1</mute>"
        inner += extra_obj
        self.objs.append('<audioObject audioObjectID="%s" audioObjectName="%s"%s>%s</audioObject>' % (ao, name, attrs, inner))
        if add_to_content:
            self.content_refs.append(ao)
        return ao

    def bed(self, pack, channel_ids, name="bed"):
        self.n += 1
        ao = "AO_%04x" % (0x1000 + self.n)
        refs = "<audioPackFormatIDRef>%s</audioPackFormatIDRef>" % pack
        for cid in channel_ids:
            self.track += 1
            atu = "ATU_%08x" % self.track
            at = "AT_%s_01" % cid[3:]
            refs += "<audioTrackUIDRef>%s</audioTrackUIDRef>" % atu
            self.uids.append('<audioTrackUID UID="%s"><audioTrackFormatIDRef>%s</audioTrackFormatIDRef>'
                             '<audioPackFormatIDRef>%s</audioPackFormatIDRef></audioTrackUID>' % (atu, at, pack))
            self.chna.append((self.track, atu, at, pack))
        self.objs.append('<audioObject audioObjectID="%s" audioObjectName="%s">%s</audioObject>' % (ao, name, refs))
        self.content_refs.append(ao)
        return ao

    def parent(self, name, children, gain_db=None, mute=False):
        self.n += 1
        ao = "AO_%04x" % (0x1000 + self.n)
        inner = "".join("<audioObjectIDRef>%s</audioObjectIDRef>" % c for c in children)
        if gain_db is not None:
            inner += '<gain gainUnit="dB">%s</gain>' % gain_db
        if mute:
            inner += "<mute>1</mute>"
        self.objs.append('<audioObject audioObjectID="%s" audioObjectName="%s">%s</audioObject>' % (ao, name, inner))
        self.content_refs.append(ao)
        return ao

    def xml(self):
        body = ('<audioProgramme audioProgrammeID="APR_1001" audioProgrammeName="validation">'
                '<audioContentIDRef>ACO_1001</audioContentIDRef></audioProgramme>'
                '<audioContent audioContentID="ACO_1001" audioContentName="content">%s</audioContent>' %
                "".join("<audioObjectIDRef>%s</audioObjectIDRef>" % o for o in self.content_refs))
        body += "".join(self.objs + self.packs + self.chans + self.streams + self.tracks + self.uids)
        return ('<?xml version="1.0" encoding="UTF-8"?>\n<ebuCoreMain xmlns="urn:ebu:metadata-schema:ebuCore_2015" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/"><coreMetadata><format>'
                '<audioFormatExtended version="ITU-R_BS.2076-2">%s</audioFormatExtended></format></coreMetadata>'
                '</ebuCoreMain>' % body).encode()


def signals(n_tracks, frames, seed):
    rng = np.random.default_rng(seed)
    tt = np.arange(frames) / SR
    x = np.zeros((frames, n_tracks))
    for k in range(n_tracks):
        x[:, k] = 0.04 * np.sin(2 * np.pi * (110 * (k + 1)) * tt) + 0.01 * rng.standard_normal(frames)
    return np.round(x * (1 << 23)) / (1 << 23)   # exactly representable in 24-bit PCM


def make_cases(d):
    cases = {}
    dur = 3.0
    frames = int(dur * SR)
    # A static objects incl. height/below/behind, block gain
    doc = Doc()
    for i, (az, el, g) in enumerate([(0, 0, 1), (30, 0, 0.8), (-110, 0, 1), (45, 30, 0.7), (-135, 45, 1), (180, 0, 1),
                                     (90, -30, 0.5), (12.5, 80, 1), (-60, 15, 1)]):
        doc.obj_channel("s%d" % i, [{"azimuth": az, "elevation": el, "distance": 1, "gain": g}])
    cases["A_static_objects"] = doc
    # B moving objects: default interpolation, jumpPosition with/without length, unaligned block edges, object start
    doc = Doc()
    blocks = [{"rtime": i * 0.375, "duration": 0.375, "azimuth": -180 + i * 45, "elevation": (i % 3) * 20, "distance": 1}
              for i in range(8)]
    doc.obj_channel("circle", blocks)
    blocks = [{"rtime": i / 3.0, "duration": 1 / 3.0, "azimuth": 90 - i * 30, "elevation": 0, "distance": 1,
               "jump": "0.05"} for i in range(9)]
    doc.obj_channel("jump_interp", blocks)
    blocks = [{"rtime": i * 0.5, "duration": 0.5, "azimuth": (-1) ** i * 60, "elevation": 30 * (i % 2), "distance": 1,
               "jump": None} for i in range(6)]
    doc.obj_channel("jump_hard", blocks)
    blocks = [{"rtime": 0.0, "duration": 0.7, "azimuth": 20, "elevation": 0, "distance": 1},
              {"rtime": 0.7, "duration": 0.8, "azimuth": -70, "elevation": 10, "distance": 1}]
    doc.obj_channel("late_start", blocks, start=0.5, duration=1.5)
    cases["B_moving_objects"] = doc
    # C nested objects, dB gains, mute
    doc = Doc()
    a = doc.obj_channel("child_a", [{"azimuth": 30, "elevation": 0, "distance": 1}], gain_db=-6, add_to_content=False)
    b = doc.obj_channel("child_b", [{"azimuth": -30, "elevation": 30, "distance": 1}], add_to_content=False)
    c = doc.obj_channel("child_muted", [{"azimuth": 110, "elevation": 0, "distance": 1}], mute=True, add_to_content=False)
    doc.parent("group", [a, b, c], gain_db=-3)
    doc.obj_channel("top_level", [{"azimuth": 0, "elevation": 0, "distance": 1}], gain_db=2.5)
    cases["C_nested_gain_mute"] = doc
    # C0 the same nesting without audioObject gain/mute (the reference renderer's ADM model has neither)
    doc = Doc()
    a = doc.obj_channel("child_a", [{"azimuth": 30, "elevation": 0, "distance": 1}], add_to_content=False)
    b = doc.obj_channel("child_b", [{"azimuth": -30, "elevation": 30, "distance": 1}], add_to_content=False)
    c = doc.obj_channel("child_c", [{"azimuth": 110, "elevation": 0, "distance": 1}], add_to_content=False)
    doc.parent("group", [a, b, c])
    doc.obj_channel("top_level", [{"azimuth": 0, "elevation": 0, "distance": 1}])
    cases["C0_nested_plain"] = doc
    # D beds from BS.2094 common definitions + an object
    doc = Doc()
    doc.bed("AP_00010003", ["AC_000100%02x" % i for i in (1, 2, 3, 4, 5, 6)], "bed_5_1")
    doc.obj_channel("obj_over_bed", [{"azimuth": 60, "elevation": 20, "distance": 1}])
    cases["D_common_bed_5_1"] = doc
    # D2 a 7.1.4 bed through the common pack
    doc = Doc()
    pack714 = A.common()["packs"]["AP_00010017"]["channels"]
    doc.bed("AP_00010017", pack714, "bed_7_1_4")
    cases["D2_common_bed_7_1_4"] = doc
    # E DirectSpeakers channels defined in the file: label match, bounds match, LFE, point-source fallback
    doc = Doc()
    doc.obj_channel("ds_label", [{"labels": ["M+030"], "azimuth": 30, "elevation": 0, "distance": 1}], typ="DirectSpeakers")
    doc.obj_channel("ds_urn", [{"labels": ["urn:itu:bs:2051:0:speaker:M-110"], "azimuth": -110, "elevation": 0,
                                "distance": 1}], typ="DirectSpeakers")
    doc.obj_channel("ds_unlabelled", [{"azimuth": 70, "elevation": 0, "distance": 1}], typ="DirectSpeakers")
    doc.obj_channel("ds_lfe", [{"labels": ["LFE"], "azimuth": 0, "elevation": -30, "distance": 1}], typ="DirectSpeakers")
    cases["E_direct_speakers"] = doc
    # F extent + diffuse: the native renderer must refuse, the reference renders
    doc = Doc()
    doc.obj_channel("wide", [{"azimuth": 20, "elevation": 0, "distance": 1, "width": 40, "height": 10}])
    doc.obj_channel("diffuse", [{"azimuth": -40, "elevation": 0, "distance": 1, "diffuse": 0.5}])
    cases["F_extent_diffuse"] = doc
    out = {}
    for name, doc in cases.items():
        p = os.path.join(d, name + ".wav")
        if os.path.exists(p):
            os.remove(p)
        x = signals(doc.track, frames, seed=len(name))
        A.write_bw64(p, x, SR, chna_raw=chna_bytes(doc.chna, doc.track), axml=doc.xml(), float32=False, bits=24)
        out[name] = p
    # G chna-only (no axml): 5.1 from common definitions
    p = os.path.join(d, "G_chna_only_5_1.wav")
    if os.path.exists(p):
        os.remove(p)
    ents = [(i, "ATU_%08x" % i, "AT_000100%02x_01" % i, "AP_00010003") for i in range(1, 7)]
    A.write_bw64(p, signals(6, frames, seed=7), SR, chna_raw=chna_bytes(ents, 6), axml=None, float32=False, bits=24)
    out["G_chna_only_5_1"] = p
    return out


def psp_check(ear_dir):
    res = {}
    pv_dir = os.path.join(ear_dir, "core", "test", "data", "psp_pvs")
    az, el = np.meshgrid(np.linspace(-180, 180, 31), np.linspace(-90, 90, 15))
    for f in sorted(os.listdir(pv_dir)):
        name = f[:-4]
        ref = np.load(os.path.join(pv_dir, f))["pv"]
        lay = name.split("_")[0]
        chans = [dict(c) for c in A.layout_channels(lay)]
        if name == "4+9+0_45":
            for c in chans:
                if c["name"] in ("M+SC", "M-SC"):
                    c["az"] = 45.0 if c["az"] > 0 else -45.0
        psp = A.PointSourcePanner(lay, chans)
        got = np.zeros_like(ref)
        for i in range(az.shape[0]):
            for j in range(az.shape[1]):
                got[i, j] = psp.gains(A.cart(az[i, j], el[i, j]))
        res[name] = {"max_abs_err": float(np.max(np.abs(got - ref))), "points": int(az.size), "channels": int(ref.shape[-1])}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--ear-dir", default=None)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    report = {"generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    py = A.ear_python()
    report["reference"] = py
    ear_dir = a.ear_dir
    if ear_dir is None and py:
        import subprocess
        ear_dir = subprocess.run([py, "-c", "import ear, os; print(os.path.dirname(ear.__file__))"], capture_output=True,
                                 text=True).stdout.strip()
    report["psp_vs_reference_vectors"] = psp_check(ear_dir) if ear_dir else "UNVERIFIED: ear not installed"
    os.makedirs(os.path.join(a.out, "inputs"), exist_ok=True)
    files = make_cases(os.path.join(a.out, "inputs"))
    rows = []
    for name, p in files.items():
        for lay in LAYOUTS:
            row = {"case": name, "layout": lay}
            try:
                y, rep = A.render(p, lay)
                row["native"] = "OK"
            except A.NativeUnsupported as e:
                y, rep = None, None
                row["native"] = "REFUSED: %s" % e
            rp = os.path.join(a.out, "ref", "%s_%s.wav" % (name, lay))
            os.makedirs(os.path.dirname(rp), exist_ok=True)
            if os.path.exists(rp):
                os.remove(rp)
            r, rrep = A.render_reference(p, lay, rp)
            row["reference"] = rrep["status"] if r is not None else rrep
            if y is not None and r is not None and name == "C_nested_gain_mute":
                # the reference ignores audioObject gain/mute (BS.2076-2): render the reference again on a copy of the
                # input whose tracks carry those gains, which must then equal the native render
                cx = A.read_container(p)
                xx = A.read_samples(p, cx)
                g = np.array([10 ** (-9 / 20.0), 10 ** (-3 / 20.0), 0.0, 10 ** (2.5 / 20.0)])
                p2 = os.path.join(a.out, "ref", "C_gain_applied_%s_in.wav" % lay)
                for q in (p2, p2 + ".out.wav"):
                    if os.path.exists(q):
                        os.remove(q)
                A.write_bw64(p2, xx * g[None, :], SR, chna_raw=cx["chna_raw"], axml=cx["axml"], float32=False, bits=32)
                r2, _ = A.render_reference(p2, lay, p2 + ".out.wav")
                row["note"] = ("reference ear 2.1.0 has no audioObject gain/mute; compared against the reference rendering of "
                               "the tracks with those gains applied")
                row["max_abs_diff_without_gain_mute_semantics"] = float(np.max(np.abs(y - r)))
                r = r2
            if y is not None and r is not None:
                n = min(len(y), len(r))
                row["max_abs_diff"] = float(np.max(np.abs(y[:n] - r[:n])))
                row["ref_peak"] = float(np.max(np.abs(r)))
                row["frames"] = [len(y), len(r)]
            rows.append(row)
            print(json.dumps(row), flush=True)
    report["renders"] = rows
    ok = [r for r in rows if "max_abs_diff" in r]
    report["summary"] = {"compared": len(ok), "max_abs_diff": max((r["max_abs_diff"] for r in ok), default=None),
                         "native_refused": sum(1 for r in rows if str(r["native"]).startswith("REFUSED")),
                         "reference_failed": sum(1 for r in rows if r["reference"] != "OK")}
    with open(os.path.join(a.out, "adm_validation.json"), "w") as fh:
        json.dump(report, fh, indent=1, default=str)
    print(json.dumps(report["summary"]))
    print(json.dumps(report["psp_vs_reference_vectors"]))


if __name__ == "__main__":
    main()
