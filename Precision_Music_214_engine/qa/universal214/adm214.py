"""Object-based audio: ADM BWF (ITU-R BS.2076 metadata in a BW64/RF64/RIFF file, ITU-R BS.2088).

What this module does natively (no third-party renderer):
  * reads the BW64 container: ``fmt``/``ds64``/``data``/``chna``/``axml`` chunks (RIFF, RF64 and BW64 headers);
  * parses the ADM XML (audioProgramme -> audioContent -> audioObject -> audioPackFormat / audioTrackUID ->
    audioChannelFormat with its audioBlockFormats), resolving ITU-R BS.2094 common definitions for chna-only files;
  * renders to ITU-R BS.2051 loudspeaker layouts following the ITU-R BS.2127 rendering rules for
      - Objects with polar positions as point sources (gain, audioObject gain/mute, block timing, jumpPosition /
        interpolationLength gain interpolation),
      - DirectSpeakers (BS.2127 label mapping rules for ITU packs, label match, bounds match, LFE routing,
        point-source fallback);
  * writes BW64 files whose ``chna`` and ``axml`` chunks are copied byte for byte (metadata-preserving output).

What it does not do natively, and says so (``NativeUnsupported``) instead of approximating:
  extent (width/height/depth), objectDivergence, diffuse, channelLock, zoneExclusion, screenRef/screenEdgeLock,
  Cartesian (allocentric) Objects/DirectSpeakers, HOA, Binaural and Matrix types.  For those the engine uses the
  EBU ADM Renderer (``ear``, the BS.2127 reference implementation) when it is installed, and otherwise reports
  the item UNSUPPORTED.  Proprietary Dolby Atmos formats (.atmos/DAMF, TrueHD/E-AC-3 JOC, AC-4) are not ADM BWF and
  stay UNSUPPORTED: no decoder for them is available here.
"""
import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
from fractions import Fraction

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "adm_data")


class NativeUnsupported(Exception):
    """A metadata feature the native renderer does not implement."""


# ----------------------------------------------------------------------------------------------- BW64 container

_EXT_PCM = b"\x01\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
_EXT_FLT = b"\x03\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"


def read_container(path):
    """Chunk facts of a RIFF/RF64/BW64 WAVE file: fmt, data location, chna entries, raw axml bytes."""
    with open(path, "rb") as f:
        head = f.read(12)
        if len(head) < 12 or head[:4] not in (b"RIFF", b"RF64", b"BW64") or head[8:12] != b"WAVE":
            raise ValueError("not a RIFF/RF64/BW64 WAVE file")
        big = head[:4] != b"RIFF"
        ds64 = {}
        out = {"header": head[:4].decode(), "chunks": [], "fmt": None, "chna": None, "axml": None, "chna_raw": None}
        fsize = os.fstat(f.fileno()).st_size
        while True:
            h = f.read(8)
            if len(h) < 8:
                break
            cid, size = h[:4], struct.unpack("<I", h[4:])[0]
            pos = f.tell()
            if cid == b"ds64":
                body = f.read(size)
                riff_size, data_size, _frames, table_n = struct.unpack("<QQQI", body[:28])
                ds64["data"] = data_size
                for i in range(table_n):
                    tid, tsize = struct.unpack("<4sQ", body[28 + 12 * i: 40 + 12 * i])
                    ds64[tid] = tsize
            real = ds64.get("data") if (cid == b"data" and big and size == 0xFFFFFFFF) else \
                ds64.get(cid) if (big and size == 0xFFFFFFFF) else size
            out["chunks"].append({"id": cid.decode("latin-1"), "offset": pos, "size": real})
            if cid == b"fmt ":
                body = f.read(real)
                tag, ch, sr, _br, align, bits = struct.unpack("<HHIIHH", body[:16])
                mask = None
                if tag == 0xFFFE and real >= 40:
                    _valid, mask = struct.unpack("<HI", body[18:24])
                    sub = body[24:40]
                    tag = 1 if sub == _EXT_PCM else 3 if sub == _EXT_FLT else -1
                out["fmt"] = {"tag": tag, "channels": ch, "sr": sr, "block_align": align, "bits": bits, "channel_mask": mask}
            elif cid == b"data":
                out["data_offset"] = pos
                out["data_bytes"] = min(real, fsize - pos)
            elif cid == b"chna":
                body = f.read(real)
                out["chna_raw"] = body
                out["chna"] = parse_chna(body)
            elif cid == b"axml":
                out["axml"] = f.read(real)
            f.seek(pos + real + (real & 1))
            if f.tell() >= fsize:
                break
    if out["fmt"] is None or "data_offset" not in out:
        raise ValueError("WAVE without fmt or data chunk")
    out["frames"] = out["data_bytes"] // out["fmt"]["block_align"]
    return out


def parse_chna(body):
    n_tracks, n_uids = struct.unpack("<HH", body[:4])
    ents = []
    for i in range(n_uids):
        e = body[4 + 40 * i: 44 + 40 * i]
        if len(e) < 40:
            break
        idx = struct.unpack("<H", e[:2])[0]
        uid = e[2:14].decode("ascii", "replace").rstrip("\x00 ")
        tref = e[14:28].decode("ascii", "replace").rstrip("\x00 ")
        pref = e[28:39].decode("ascii", "replace").rstrip("\x00 ")
        if idx == 0 and not uid:
            continue
        ents.append({"track_index": idx, "uid": uid, "track_ref": tref, "pack_ref": pref})
    return {"tracks": n_tracks, "uids": n_uids, "entries": ents}


def is_adm(info_or_path):
    c = read_container(info_or_path) if isinstance(info_or_path, str) else info_or_path
    return bool(c.get("chna") and c["chna"]["entries"])


class BW64StreamWriter:
    """Block writer with the byte layout of write_bw64 (frames known in advance; RIFF below 4 GiB, BW64 + ds64 above)."""

    def __init__(self, path, frames, ch, sr, chna_raw=None, axml=None, float32=True, bits=24, channel_mask=None):
        self.float32, self.bits = float32, (32 if float32 else bits)
        tag, bps = (3, 32) if float32 else (1, bits)
        align = ch * bps // 8
        if channel_mask:
            sub = _EXT_FLT if tag == 3 else _EXT_PCM
            fmt = struct.pack("<HHIIHHHHI", 0xFFFE, ch, sr, sr * align, align, bps, 22, bps, channel_mask) + sub
        else:
            fmt = struct.pack("<HHIIHH", tag, ch, sr, sr * align, align, bps)
        extra = []
        if chna_raw:
            extra.append((b"chna", chna_raw))
        if axml:
            extra.append((b"axml", axml))

        def chunk(cid, body):
            return cid + struct.pack("<I", len(body)) + body + (b"\x00" if len(body) & 1 else b"")
        meta = b"".join(chunk(c, b) for c, b in extra)
        body_wo_data = chunk(b"fmt ", fmt) + meta
        dlen = frames * align
        self.pad = b"\x00" if dlen & 1 else b""
        total = 4 + len(body_wo_data) + 8 + dlen + (dlen & 1)
        self.fh = open(path, "xb")
        if total + 8 < 0xFFFFFFFF and dlen < 0xFFFFFFFF:
            self.fh.write(b"RIFF" + struct.pack("<I", total) + b"WAVE" + body_wo_data + b"data" + struct.pack("<I", dlen))
        else:
            ds64 = struct.pack("<QQQI", total + 36, dlen, frames, 0)
            self.fh.write(b"BW64" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE" + chunk(b"ds64", ds64) + body_wo_data +
                          b"data" + struct.pack("<I", 0xFFFFFFFF))
        self.frames, self.ch, self.n, self.path = frames, ch, 0, path

    def write(self, x):
        x = np.asarray(x, dtype=np.float64)
        if x.ndim == 1:
            x = x[:, None]
        if self.float32:
            data = x.astype("<f4").tobytes()
        else:
            b = self.bits
            q = np.clip(np.round(x * (1 << (b - 1))), -(1 << (b - 1)), (1 << (b - 1)) - 1).astype(np.int64)
            if b == 16:
                data = q.astype("<i2").tobytes()
            elif b == 24:
                v = (q & 0xFFFFFF).astype(np.uint32)
                data = np.stack([(v & 0xFF), (v >> 8) & 0xFF, (v >> 16) & 0xFF], -1).astype(np.uint8).tobytes()
            else:
                data = q.astype("<i4").tobytes()
        self.fh.write(data)
        self.n += len(x)

    def close(self):
        self.fh.write(self.pad)
        self.fh.close()
        if self.n != self.frames:
            raise ValueError("declared %d frames, wrote %d" % (self.frames, self.n))
        return self.path


def sample_blocks(path, c=None, block_frames=1 << 18, start=0):
    c = c or read_container(path)
    for s in range(start, c["frames"], block_frames):
        yield s, read_samples(path, c, s, block_frames)


def read_samples(path, c=None, start=0, frames=None):
    c = c or read_container(path)
    fmt = c["fmt"]
    n = c["frames"] - start if frames is None else min(frames, c["frames"] - start)
    with open(path, "rb") as f:
        f.seek(c["data_offset"] + start * fmt["block_align"])
        raw = f.read(max(0, n) * fmt["block_align"])
    ch, bits, tag = fmt["channels"], fmt["bits"], fmt["tag"]
    if tag == 3:
        x = np.frombuffer(raw, {32: "<f4", 64: "<f8"}[bits]).astype(np.float64)
    elif bits == 16:
        x = np.frombuffer(raw, "<i2").astype(np.float64) / 32768.0
    elif bits == 24:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = np.where(v >= 1 << 23, v - (1 << 24), v).astype(np.float64) / float(1 << 23)
    elif bits == 32:
        x = np.frombuffer(raw, "<i4").astype(np.float64) / float(1 << 31)
    else:
        raise ValueError("unsupported PCM bit depth %d" % bits)
    return x.reshape(-1, ch)


def write_bw64(path, x, sr, chna_raw=None, axml=None, float32=True, bits=24, channel_mask=None):
    """Write a BW64-compatible WAVE: RIFF when it fits in 4 GiB, BW64 with ds64 otherwise.  ``chna_raw``/``axml``
    are written exactly as given (metadata preservation is byte-level).  Refuses to overwrite an existing file."""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    ch = x.shape[1]
    if float32:
        data = x.astype("<f4").tobytes(); tag, bps = 3, 32
    else:
        q = np.clip(np.round(x * (1 << (bits - 1))), -(1 << (bits - 1)), (1 << (bits - 1)) - 1).astype(np.int64)
        if bits == 16:
            data = q.astype("<i2").tobytes()
        elif bits == 24:
            v = (q & 0xFFFFFF).astype(np.uint32)
            data = np.stack([(v & 0xFF), (v >> 8) & 0xFF, (v >> 16) & 0xFF], -1).astype(np.uint8).tobytes()
        else:
            data = q.astype("<i4").tobytes()
        tag, bps = 1, bits
    align = ch * bps // 8
    if channel_mask:
        sub = _EXT_FLT if tag == 3 else _EXT_PCM
        fmt = struct.pack("<HHIIHHHHI", 0xFFFE, ch, sr, sr * align, align, bps, 22, bps, channel_mask) + sub
    else:
        fmt = struct.pack("<HHIIHH", tag, ch, sr, sr * align, align, bps)
    extra = []
    if chna_raw:
        extra.append((b"chna", chna_raw))
    if axml:
        extra.append((b"axml", axml))

    def chunk(cid, body, size_field=None):
        s = len(body) if size_field is None else size_field
        return cid + struct.pack("<I", s) + body + (b"\x00" if len(body) & 1 else b"")

    meta = b"".join(chunk(c, b) for c, b in extra)
    body_wo_data = chunk(b"fmt ", fmt) + meta
    total = 4 + len(body_wo_data) + 8 + len(data) + (len(data) & 1)
    with open(path, "xb") as fh:
        if total + 8 < 0xFFFFFFFF and len(data) < 0xFFFFFFFF:
            fh.write(b"RIFF" + struct.pack("<I", total) + b"WAVE")
            fh.write(body_wo_data)
            fh.write(chunk(b"data", data))
        else:
            ds64 = struct.pack("<QQQI", total + 36, len(data), len(x), 0)
            fh.write(b"BW64" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE")
            fh.write(chunk(b"ds64", ds64))
            fh.write(body_wo_data)
            fh.write(b"data" + struct.pack("<I", 0xFFFFFFFF) + data + (b"\x00" if len(data) & 1 else b""))
    return path


# ----------------------------------------------------------------------------------------------- ADM model

_TIME_RE = re.compile(r"^(\d+):(\d+):(\d+)(?:\.(\d+))?(?:S(\d+))?$")


def parse_time(s):
    """BS.2076 time: ``hh:mm:ss.zzzzz`` (decimal fraction) or ``hh:mm:ss.zzzzzSfffff`` (zzzzz/fffff seconds)."""
    if s is None:
        return None
    m = _TIME_RE.match(s.strip())
    if not m:
        raise ValueError("bad ADM time %r" % s)
    h, mi, se, frac, den = m.groups()
    t = Fraction(int(h) * 3600 + int(mi) * 60 + int(se))
    if frac:
        t += Fraction(int(frac), int(den)) if den else Fraction(int(frac), 10 ** len(frac))
    return t


def _tag(el):
    return el.tag.split("}")[-1]


def _kids(el, name):
    return [c for c in el if _tag(c) == name]


def _text(el, name, default=None):
    k = _kids(el, name)
    return k[0].text if k and k[0].text is not None else default


def _load(name):
    with open(os.path.join(DATA, name)) as fh:
        return json.load(fh)


_COMMON = None
_LAYOUTS = None


def common():
    global _COMMON
    if _COMMON is None:
        _COMMON = _load("bs2094_common.json")
    return _COMMON


def layouts():
    global _LAYOUTS
    if _LAYOUTS is None:
        _LAYOUTS = _load("bs2051_layouts.json")["layouts"]
    return _LAYOUTS


def _gain_of(el, default=1.0):
    g = _kids(el, "gain")
    if not g:
        return default
    v = float(g[0].text)
    return 10 ** (v / 20.0) if (g[0].get("gainUnit") or "linear") == "dB" else v


def _block(el, typ):
    b = {"id": el.get("audioBlockFormatID"), "rtime": parse_time(el.get("rtime")),
         "duration": parse_time(el.get("duration")), "gain": _gain_of(el)}
    pos = {}
    for p in _kids(el, "position"):
        key = p.get("coordinate") + (":" + p.get("bound") if p.get("bound") else "")
        pos[key] = float(p.text)
        if p.get("screenEdgeLock"):
            b.setdefault("screenEdgeLock", {})[p.get("coordinate")] = p.get("screenEdgeLock")
    b["position"] = pos
    b["cartesian"] = (_text(el, "cartesian", "0").strip() == "1") or ("X" in pos and "azimuth" not in pos)
    if typ == "DirectSpeakers":
        b["labels"] = [s.text for s in _kids(el, "speakerLabel")]
    if typ == "Objects":
        jp = _kids(el, "jumpPosition")
        b["jump"] = bool(jp) and (jp[0].text or "0").strip() == "1"
        il = jp[0].get("interpolationLength") if jp else None
        b["interpolationLength"] = Fraction(il).limit_denominator(10 ** 9) if il is not None else None
        for k in ("width", "height", "depth", "diffuse"):
            b[k] = float(_text(el, k, "0"))
        b["screenRef"] = (_text(el, "screenRef", "0").strip() == "1")
        b["channelLock"] = bool(_kids(el, "channelLock")) and (_kids(el, "channelLock")[0].text or "0").strip() == "1"
        b["divergence"] = float(_text(el, "objectDivergence", "0"))
        b["zoneExclusion"] = bool(_kids(el, "zoneExclusion")) and bool(list(_kids(el, "zoneExclusion")[0]))
    if typ == "HOA":
        b["order"] = _text(el, "order"); b["degree"] = _text(el, "degree")
    return b


def parse_adm(axml, chna):
    """ADM document -> plain model.  Elements missing from the file are taken from the BS.2094 common definitions."""
    cm = common()
    model = {"programmes": {}, "contents": {}, "objects": {}, "packs": {}, "channels": {}, "streams": {}, "tracks": {},
             "uids": {}, "common_used": []}
    if axml:
        root = ET.fromstring(axml)
        for el in root.iter():
            t = _tag(el)
            if t == "audioProgramme":
                model["programmes"][el.get("audioProgrammeID")] = {
                    "name": el.get("audioProgrammeName"), "contents": [c.text for c in _kids(el, "audioContentIDRef")]}
            elif t == "audioContent":
                model["contents"][el.get("audioContentID")] = {
                    "name": el.get("audioContentName"), "objects": [c.text for c in _kids(el, "audioObjectIDRef")]}
            elif t == "audioObject":
                model["objects"][el.get("audioObjectID")] = {
                    "name": el.get("audioObjectName"), "start": parse_time(el.get("start")) or Fraction(0),
                    "duration": parse_time(el.get("duration")),
                    "packs": [c.text for c in _kids(el, "audioPackFormatIDRef")],
                    "uids": [c.text for c in _kids(el, "audioTrackUIDRef")],
                    "objects": [c.text for c in _kids(el, "audioObjectIDRef")],
                    "complementary": [c.text for c in _kids(el, "audioComplementaryObjectIDRef")],
                    "gain": _gain_of(el), "mute": (_text(el, "mute", "0").strip() == "1"),
                    "interact": el.get("interact")}
            elif t == "audioPackFormat":
                model["packs"][el.get("audioPackFormatID")] = {
                    "name": el.get("audioPackFormatName"), "type": el.get("typeDefinition"),
                    "channels": [c.text for c in _kids(el, "audioChannelFormatIDRef")],
                    "packs": [c.text for c in _kids(el, "audioPackFormatIDRef")], "common": False}
            elif t == "audioChannelFormat":
                typ = el.get("typeDefinition")
                freq = {f.get("typeDefinition"): float(f.text) for f in _kids(el, "frequency")}
                model["channels"][el.get("audioChannelFormatID")] = {
                    "name": el.get("audioChannelFormatName"), "type": typ, "frequency": freq,
                    "blocks": [_block(b, typ) for b in _kids(el, "audioBlockFormat")], "common": False}
            elif t == "audioStreamFormat":
                model["streams"][el.get("audioStreamFormatID")] = {
                    "channel": _text(el, "audioChannelFormatIDRef"), "pack": _text(el, "audioPackFormatIDRef")}
            elif t == "audioTrackFormat":
                model["tracks"][el.get("audioTrackFormatID")] = {"stream": _text(el, "audioStreamFormatIDRef")}
            elif t == "audioTrackUID":
                model["uids"][el.get("UID")] = {
                    "track": _text(el, "audioTrackFormatIDRef"), "channel": _text(el, "audioChannelFormatIDRef"),
                    "pack": _text(el, "audioPackFormatIDRef")}
    for e in (chna or {}).get("entries", []):
        u = model["uids"].setdefault(e["uid"], {})
        u["track_index"] = e["track_index"]
        if e["track_ref"].startswith("AT_"):
            u.setdefault("track", e["track_ref"])
        elif e["track_ref"].startswith("AC_"):
            u.setdefault("channel", e["track_ref"])
        u.setdefault("pack", e["pack_ref"] or None)
    return model


def _channel(model, cid):
    ch = model["channels"].get(cid)
    if ch is not None:
        return ch
    c = common()["channels"].get(cid)
    if c is None:
        raise ValueError("audioChannelFormat %s neither in the file nor in the BS.2094 common definitions" % cid)
    pos = dict(c.get("position") or {})
    blk = {"id": cid.replace("AC_", "AB_") + "_00000001", "rtime": None, "duration": None, "gain": 1.0,
           "position": pos, "cartesian": "X" in pos and "azimuth" not in pos, "labels": c.get("labels", [])}
    freq = {k.split("_", 1)[1]: v for k, v in c.items() if k.startswith("frequency_")}
    ent = {"name": c["name"], "type": c["type"], "frequency": freq, "blocks": [blk], "common": True}
    model["channels"][cid] = ent
    model["common_used"].append(cid)
    return ent


def _pack(model, pid):
    p = model["packs"].get(pid)
    if p is not None:
        return p
    c = common()["packs"].get(pid)
    if c is None:
        raise ValueError("audioPackFormat %s neither in the file nor in the BS.2094 common definitions" % pid)
    p = dict(c, common=True)
    model["packs"][pid] = p
    return p


def _uid_channel(model, uid):
    u = model["uids"].get(uid) or {}
    if u.get("channel"):
        return u["channel"]
    tr = u.get("track")
    if not tr:
        return None
    t = model["tracks"].get(tr)
    st = t["stream"] if t else (common()["tracks"].get(tr) or [None])[0]
    if st is None:
        # common-definition naming: AT_yyyyxxxx_zz -> AS_yyyyxxxx -> AC_yyyyxxxx
        st = "AS_" + tr[3:11]
    s = model["streams"].get(st)
    if s:
        return s["channel"]
    cs = common()["streams"].get(st)
    return cs[0] if cs else "AC_" + st[3:11]


def _pack_channels(model, pid, chain=()):
    """(channel id, pack chain) for every channel of a pack, nested packs included."""
    p = _pack(model, pid)
    out = [(c, list(chain) + [pid]) for c in p.get("channels", [])]
    for sub in p.get("packs", []):
        out.extend(_pack_channels(model, sub, list(chain) + [pid]))
    return out


def rendering_items(model, programme=None):
    """BS.2127 section 5.2 item selection, reduced to what this renderer needs: one item per audioTrackUID that
    carries audio, with its channel format, pack chain, object timing and accumulated object gain/mute."""
    items, notes = [], []
    if model["programmes"]:
        pid = programme or sorted(model["programmes"])[0]
        if pid not in model["programmes"]:
            raise ValueError("audioProgramme %s not found" % pid)
        if not programme and len(model["programmes"]) > 1:
            notes.append("file has %d audioProgrammes; rendered %s (lowest ID), as the BS.2127 default selection"
                         % (len(model["programmes"]), pid))
        roots = [o for c in model["programmes"][pid]["contents"] for o in model["contents"].get(c, {}).get("objects", [])]
        comp_skip = set()
        for oid in model["objects"]:
            for c in model["objects"][oid].get("complementary", []):
                comp_skip.add(c)  # BS.2127: the first object of a complementary group is the default
        if comp_skip:
            notes.append("complementary audioObjects not selected by default: %s" % sorted(comp_skip))

        def walk(oid, gain, mute, start_off, chain):
            o = model["objects"][oid]
            if oid in comp_skip:
                return
            g = gain * o["gain"]
            m = mute or o["mute"]
            if o["objects"]:
                for sub in o["objects"]:
                    walk(sub, g, m, start_off + o["start"], chain + [oid])
            if not o["uids"]:
                return
            pairs = []
            for pk in o["packs"]:
                pairs.extend(_pack_channels(model, pk))
            used = set()
            for uid in o["uids"]:
                if uid in ("ATU_00000000",):
                    continue
                u = model["uids"].get(uid, {})
                if not u.get("track_index"):
                    continue
                cid = _uid_channel(model, uid)
                chain_p = next((pc for (c, pc) in pairs if c == cid and (c, tuple(pc)) not in used), None)
                if chain_p is None and u.get("pack"):
                    chain_p = [u["pack"]]
                used.add((cid, tuple(chain_p or [])))
                items.append({"track": u["track_index"] - 1, "uid": uid, "channel_id": cid,
                              "channel": _channel(model, cid), "packs": chain_p or [], "object": oid,
                              "object_start": start_off + o["start"], "object_duration": o["duration"],
                              "gain": g, "mute": m, "objects_chain": chain + [oid]})

        for oid in roots:
            walk(oid, 1.0, False, Fraction(0), [])
    else:
        notes.append("no audioProgramme: every chna track rendered with its pack (chna-only / common definitions)")
        for uid, u in sorted(model["uids"].items(), key=lambda kv: kv[1].get("track_index", 0)):
            if not u.get("track_index"):
                continue
            cid = _uid_channel(model, uid)
            items.append({"track": u["track_index"] - 1, "uid": uid, "channel_id": cid, "channel": _channel(model, cid),
                          "packs": [u["pack"]] if u.get("pack") else [], "object": None, "object_start": Fraction(0),
                          "object_duration": None, "gain": 1.0, "mute": False, "objects_chain": []})
    return items, notes


def summary(path):
    c = read_container(path)
    model = parse_adm(c["axml"], c["chna"])
    items, notes = rendering_items(model)
    types = {}
    for it in items:
        types[it["channel"]["type"]] = types.get(it["channel"]["type"], 0) + 1
    return {"adm": True, "header": c["header"], "tracks": c["fmt"]["channels"], "sr": c["fmt"]["sr"], "frames": c["frames"],
            "programmes": {k: v["name"] for k, v in model["programmes"].items()},
            "objects": len(model["objects"]), "items": len(items), "item_types": types,
            "common_definitions_used": len(model["common_used"]), "notes": notes,
            "axml_bytes": len(c["axml"] or b""), "chna_entries": len(c["chna"]["entries"]) if c["chna"] else 0}


# ----------------------------------------------------------------------------------------------- geometry

def cart(az, el, d=1.0):
    """ADM polar -> Cartesian (x right, y front, z up); azimuth is anticlockwise (left positive)."""
    a, e = np.radians(az), np.radians(el)
    return np.array([np.sin(-a) * np.cos(e) * d, np.cos(-a) * np.cos(e) * d, np.sin(e) * d])


def layout_channels(name):
    if name not in layouts():
        raise ValueError("unknown BS.2051 layout %s (known: %s)" % (name, ", ".join(layouts())))
    return layouts()[name]


def _ngon_order(v):
    """Order the corners of a convex, roughly planar polygon around its centroid."""
    c = v.mean(0)
    n = c / (np.linalg.norm(c) or 1.0)
    u = v[0] - c
    u = u - n * np.dot(u, n)
    u /= np.linalg.norm(u)
    w = np.cross(n, u)
    ang = np.arctan2((v - c) @ w, (v - c) @ u)
    return np.argsort(ang)


class _Tri:
    def __init__(self, idx, pos):
        self.idx = np.asarray(idx)
        self.inv = np.linalg.inv(np.asarray(pos, float))

    def gains(self, p):
        g = p @ self.inv
        if np.all(g >= -1e-11):
            g = g / np.linalg.norm(g)
            return np.clip(g, 0, 1)
        return None


class _Quad:
    """Bilinear panning over four coplanar loudspeakers (BS.2127 quadrilateral region)."""

    def __init__(self, idx, pos):
        pos = np.asarray(pos, float)
        o = _ngon_order(pos)
        self.idx = np.asarray(idx)[o]
        self.pos = pos[o]
        self.px = self._axis(self.pos)
        self.py = self._axis(self.pos[[1, 2, 3, 0]])

    @staticmethod
    def _axis(q):
        a, b, c, d = q
        # p . ((a + x(b-a)) x (d + x(c-d))) = 0, a quadratic in x
        k2 = np.cross(b - a, c - d)
        k1 = np.cross(a, c - d) + np.cross(b - a, d)
        k0 = np.cross(a, d)
        return np.array([k2, k1, k0])

    @staticmethod
    def _solve(coef, p):
        r = np.roots(coef @ p)
        for x in r:
            if abs(x.imag) < 1e-10 and -1e-10 < x.real < 1 + 1e-10:
                return float(np.clip(x.real, 0, 1))
        return None

    def gains(self, p):
        x, y = self._solve(self.px, p), self._solve(self.py, p)
        if x is None or y is None:
            return None
        g = np.array([(1 - x) * (1 - y), x * (1 - y), x * y, (1 - x) * y])
        if (g @ self.pos) @ p <= 0:
            return None
        return g / np.linalg.norm(g)


class _VirtualNgon:
    """Triangles fanned from a virtual loudspeaker (above or below) whose gain is shared equally (power) by the
    real loudspeakers around it."""

    def __init__(self, idx, pos, centre):
        pos = np.asarray(pos, float)
        o = _ngon_order(pos)
        n = len(idx)
        self.idx = np.asarray(idx)
        self.tris = []
        for i in range(n):
            j = (i + 1) % n
            self.tris.append(([o[i], o[j], n], np.array([pos[o[i]], pos[o[j]], centre])))
        self.down = np.full(n, 1.0 / np.sqrt(n))

    def gains(self, p):
        n = len(self.idx)
        for loc, tp in self.tris:
            g = _Tri(loc, tp).gains(p)
            if g is not None:
                full = np.zeros(n + 1)
                full[loc] = g
                out = full[:n] + full[n] * self.down
                return out / np.linalg.norm(out)
        return None


class PointSourcePanner:
    """BS.2127 point source panner for one BS.2051 layout (LFE excluded); gains are in layout order without LFE."""

    def __init__(self, layout_name, channels=None):
        chans = [c for c in (channels or layout_channels(layout_name)) if not c["lfe"]]
        self.names = [c["name"] for c in chans]
        self.n = len(chans)
        self.stereo = layout_name == "0+2+0"
        if self.stereo:
            self.inner = PointSourcePanner("0+5+0")
            assert self.inner.names == ["M+030", "M-030", "M+000", "M+110", "M-110"]
            self.li, self.ri = self.names.index("M+030"), self.names.index("M-030")
            return
        az = np.array([c["az"] for c in chans]); el = np.array([c["el"] for c in chans])
        nominal = [(a, e) for a, e in zip(az, el)]
        # screen loudspeakers get nominal azimuths that keep the triangulation stable
        for i, c in enumerate(chans):
            if c["name"] in ("M+SC", "M-SC"):
                nominal[i] = (np.sign(c["az"]) * (45 if abs(c["az"]) > 30 else 15), 0.0)
        extra_nom, extra_real, down = [], [], [np.eye(self.n)[i] for i in range(self.n)]
        nom_el = np.array([e for _, e in nominal]); nom_az = np.array([a for a, _ in nominal])
        mid = (nom_el >= -10) & (nom_el <= 10)
        for layer_el, lo, hi in ((-30, -70, -10), (30, 10, 70)):
            layer = (nom_el >= lo) & (nom_el <= hi)
            if layer.any():
                limit = np.max(np.abs(nom_az[layer])) + 40
                real_el = float(np.mean(el[layer]))
            else:
                limit, real_el = 0.0, float(layer_el)
            for i in np.where(mid)[0]:
                if abs(nom_az[i]) >= limit - 1e-5:
                    extra_nom.append(cart(nom_az[i], layer_el))
                    extra_real.append(cart(az[i], real_el))
                    down.append(np.eye(self.n)[i])
        self.down = np.array(down).T            # (n real, n real + n extra)
        virt = [np.array([0.0, 0.0, -1.0])]
        if not ("T+000" in self.names or "UH+180" in self.names):
            virt.append(np.array([0.0, 0.0, 1.0]))
        p_nom = np.array([cart(a, e) for a, e in nominal] + extra_nom + virt)
        p_real = np.array([cart(a, e) for a, e in zip(az, el)] + extra_real + virt)
        nv = len(p_nom) - len(virt)
        vidx = list(range(nv, len(p_nom)))
        facets = self._facets(p_nom)
        self.regions = []
        for v in vidx:
            adj = sorted(set().union(*[f for f in facets if v in f]) - {v})
            assert not set(adj) & set(vidx)
            self.regions.append(_VirtualNgon(adj, p_real[adj], p_real[v]))
        for f in facets:
            if f & set(vidx):
                continue
            ix = sorted(f)
            if len(ix) == 3:
                self.regions.append(_Tri(ix, p_real[ix]))
            elif len(ix) == 4:
                self.regions.append(_Quad(ix, p_real[ix]))
            else:
                raise NativeUnsupported("hull facet with %d corners" % len(ix))
        self.nv = nv

    @staticmethod
    def _facets(p):
        from scipy.spatial import ConvexHull
        hull = ConvexHull(p)
        facets = []
        for tri, eq in zip(hull.simplices, hull.equations):
            for feq, fv in facets:
                if np.linalg.norm(feq - eq) < 1e-5:
                    fv.update(int(t) for t in tri)
                    break
            else:
                facets.append((eq, set(int(t) for t in tri)))
        return [fv for _, fv in facets]

    def gains(self, p):
        p = np.asarray(p, float)
        if self.stereo:
            g5 = self.inner.gains(p)
            dm = np.array([[1.0, 0.0, np.sqrt(3) / 3, np.sqrt(0.5), 0.0],
                           [0.0, 1.0, np.sqrt(3) / 3, 0.0, np.sqrt(0.5)]]) @ g5
            dm = dm / np.linalg.norm(dm)
            front, back = np.max(g5[[0, 1, 2]]), np.max(g5[[3, 4]])
            dm = dm * 0.5 ** (0.5 * back / (front + back))
            out = np.zeros(self.n)
            out[self.li], out[self.ri] = dm
            return out
        for r in self.regions:
            g = r.gains(p)
            if g is not None:
                full = np.zeros(self.nv)
                full[r.idx] = g
                out = self.down @ full
                return out / np.linalg.norm(out)
        raise NativeUnsupported("no panning region found for position %s" % (p,))


# ------------------------------------------------------------------------------------- DirectSpeakers (BS.2127 6.3)

_S = math.sqrt
_RULES_BASE = [
    ("M+000", [("M+000", 1.0)]), ("M+000", [("M+030", _S(1 / 2)), ("M-030", _S(1 / 2))]),
    ("M+060", [("M+060", 1.0)]), ("M+060", [("M+030", _S(2 / 3)), ("M+110", _S(1 / 3))]),
    ("M+060", [("M+030", _S(1 / 2)), ("M+090", _S(1 / 2))]), ("M+060", [("M+030", 1.0)]),
    ("M+090", [("M+090", 1.0)]), ("M+090", [("M+030", _S(1 / 3)), ("M+110", _S(2 / 3))], ["9+10+3"]),
    ("M+090", [("M+030", _S(1 / 2)), ("M+110", _S(1 / 2))]), ("M+090", [("M+030", _S(1 / 2))]),
    ("M+110", [("M+110", 1.0)]), ("M+110", [("M+135", 1.0)]), ("M+110", [("M+030", _S(1 / 2))]),
    ("M+135", [("M+135", 1.0)]), ("M+135", [("M+110", 1.0)]), ("M+135", [("M+030", _S(1 / 2))]),
    ("M+180", [("M+180", 1.0)]), ("M+180", [("M+135", _S(1 / 2)), ("M-135", _S(1 / 2))]),
    ("M+180", [("M+110", _S(1 / 2)), ("M-110", _S(1 / 2))]), ("M+180", [("M+030", _S(1 / 4)), ("M-030", _S(1 / 4))]),
    ("U+000", [("U+000", 1.0)]), ("U+000", [("U+030", _S(1 / 2)), ("U-030", _S(1 / 2))]),
    ("U+000", [("U+045", _S(1 / 2)), ("U-045", _S(1 / 2))]), ("U+000", [("M+000", 1.0)]),
    ("U+000", [("M+030", _S(1 / 2)), ("M-030", _S(1 / 2))]),
    ("U+030", [("U+030", 1.0)]), ("U+030", [("U+045", 1.0)]), ("U+030", [("M+030", 1.0)]),
    ("U+045", [("U+045", 1.0)]), ("U+045", [("U+030", 1.0)]), ("U+045", [("M+030", 1.0)]),
    ("U+090", [("U+090", 1.0)]), ("U+090", [("U+045", _S(2 / 3)), ("UH+180", _S(1 / 3))], ["9+10+3"]),
    ("U+090", [("U+030", _S(1 / 2)), ("U+110", _S(1 / 2))]), ("U+090", [("U+045", _S(1 / 2)), ("U+135", _S(1 / 2))]),
    ("U+090", [("M+090", 1.0)]), ("U+090", [("U+030", _S(1 / 2)), ("M+110", _S(1 / 2))]),
    ("U+090", [("M+030", _S(1 / 2)), ("M+110", _S(1 / 2))]), ("U+090", [("M+030", _S(1 / 2))]),
    ("U+110", [("U+110", 1.0)]), ("U+110", [("U+135", 1.0)]), ("U+110", [("U+045", _S(1 / 2)), ("UH+180", _S(1 / 2))]),
    ("U+110", [("M+110", 1.0)]), ("U+110", [("M+135", 1.0)]), ("U+110", [("M+030", _S(1 / 2))]),
    ("U+135", [("U+135", 1.0)]), ("U+135", [("U+110", 1.0)]),
    ("U+135", [("U+045", _S(1 / 3)), ("UH+180", _S(2 / 3))], ["9+10+3"]),
    ("U+135", [("U+045", _S(1 / 2)), ("UH+180", _S(1 / 2))]), ("U+135", [("M+135", 1.0)]),
    ("U+135", [("M+110", 1.0)]), ("U+135", [("M+030", _S(1 / 2))]),
    ("U+180", [("U+180", 1.0)]), ("U+180", [("UH+180", 1.0)]), ("U+180", [("U+135", _S(1 / 2)), ("U-135", _S(1 / 2))]),
    ("U+180", [("U+110", _S(1 / 2)), ("U-110", _S(1 / 2))]), ("U+180", [("M+135", _S(1 / 2)), ("M-135", _S(1 / 2))]),
    ("U+180", [("M+110", _S(1 / 2)), ("M-110", _S(1 / 2))]), ("U+180", [("M+030", _S(1 / 4)), ("M-030", _S(1 / 4))]),
    ("UH+180", [("UH+180", 1.0)]), ("UH+180", [("U+180", 1.0)]), ("UH+180", [("U+135", _S(1 / 2)), ("U-135", _S(1 / 2))]),
    ("UH+180", [("U+110", _S(1 / 2)), ("U-110", _S(1 / 2))]), ("UH+180", [("M+135", _S(1 / 2)), ("M-135", _S(1 / 2))]),
    ("UH+180", [("M+110", _S(1 / 2)), ("M-110", _S(1 / 2))]), ("UH+180", [("M+030", _S(1 / 4)), ("M-030", _S(1 / 4))]),
    ("T+000", [("T+000", 1.0)]),
    ("T+000", [("U+045", _S(1 / 4)), ("U-045", _S(1 / 4)), ("U+135", _S(1 / 4)), ("U-135", _S(1 / 4))]),
    ("T+000", [("U+030", _S(1 / 4)), ("U-030", _S(1 / 4)), ("U+110", _S(1 / 4)), ("U-110", _S(1 / 4))]),
    ("T+000", [("U+045", _S(1 / 3)), ("U-045", _S(1 / 3)), ("UH+180", _S(1 / 3))]),
    ("T+000", [("U+045", _S(1 / 4)), ("U-045", _S(1 / 4)), ("M+135", _S(1 / 4)), ("M-135", _S(1 / 4))]),
    ("T+000", [("U+030", _S(1 / 4)), ("U-030", _S(1 / 4)), ("M+110", _S(1 / 4)), ("M-110", _S(1 / 4))]),
    ("T+000", [("M+030", _S(1 / 4)), ("M-030", _S(1 / 4)), ("M+135", _S(1 / 4)), ("M-135", _S(1 / 4))]),
    ("T+000", [("M+030", _S(1 / 4)), ("M-030", _S(1 / 4)), ("M+110", _S(1 / 4)), ("M-110", _S(1 / 4))]),
    ("T+000", [("M+030", _S(1 / 4)), ("M-030", _S(1 / 4))]),
    ("B+000", [("B+000", 1.0)]), ("B+000", [("M+000", 1.0)]), ("B+000", [("M+030", _S(1 / 2)), ("M-030", _S(1 / 2))]),
    ("B+045", [("B+045", 1.0)]), ("B+045", [("M+030", 1.0)]),
    ("LFE1", [("LFE1", 1.0)], ["9+10+3", "3+7+0"], ["9+10+3", "3+7+0"]),
    ("LFE2", [("LFE2", 1.0)], ["9+10+3", "3+7+0"], ["9+10+3", "3+7+0"]),
    ("LFE1", [("LFE1", _S(1 / 2))], ["9+10+3", "3+7+0"]), ("LFE2", [("LFE1", _S(1 / 2))], ["9+10+3", "3+7+0"]),
    ("LFE1", [("LFE1", 1.0)]),
]


def _mirror(lbl):
    """Left/right mirror of a BS.2051 label; labels on the median plane (000, 180) mirror onto themselves."""
    if lbl.endswith(("000", "180")):
        return lbl
    return lbl.replace("+", "-") if "+" in lbl else lbl.replace("-", "+")


def _rules():
    out = []
    for r in _RULES_BASE:
        lbl, gains = r[0], r[1]
        inl = r[2] if len(r) > 2 else None
        outl = r[3] if len(r) > 3 else None
        out.append((lbl, gains, inl, outl))
        m = (_mirror(lbl), [(_mirror(a), g) for a, g in gains], inl, outl)
        if m[0] != lbl or sorted(m[1]) != sorted(gains):
            out.append(m)
    return out


RULES = _rules()
ITU_PACKS = {"AP_00010001": "0+1+0", "AP_00010002": "0+2+0", "AP_0001000c": "0+5+0", "AP_00010003": "0+5+0",
             "AP_00010004": "2+5+0", "AP_00010005": "4+5+0", "AP_00010010": "4+5+1", "AP_00010007": "3+7+0",
             "AP_00010008": "4+9+0", "AP_00010009": "9+10+3", "AP_0001000f": "0+7+0", "AP_00010017": "4+7+0"}
_URN = re.compile(r"^urn:itu:bs:2051:[0-9]+:speaker:(.*)$")
_SUBST = {"LFE": "LFE1", "LFEL": "LFE1", "LFER": "LFE2"}


def nominal_label(lbl):
    m = _URN.match(lbl or "")
    if m:
        lbl = m.group(1)
    return _SUBST.get(lbl, lbl)


def _inside_az(az, lo, hi, tol):
    """az inside the anticlockwise range lo..hi (degrees), with tolerance."""
    def rel(a):
        return (a - lo) % 360.0
    span = (hi - lo) % 360.0
    if abs(hi - lo) >= 360.0 - 1e-9:
        return np.ones_like(az, bool)
    r = rel(az)
    return (r <= span + tol) | (r >= 360.0 - tol)


class DirectSpeakersPanner:
    def __init__(self, layout_name):
        self.layout = layout_name
        self.ch = layout_channels(layout_name)
        self.names = [c["name"] for c in self.ch]
        self.is_lfe = np.array([c["lfe"] for c in self.ch])
        self.az = np.array([c["az"] for c in self.ch]); self.el = np.array([c["el"] for c in self.ch])
        self.pos = np.array([cart(c["az"], c["el"]) for c in self.ch])
        self.psp = PointSourcePanner(layout_name)
        self.n = len(self.ch)

    def gains(self, item, block):
        if block.get("cartesian"):
            raise NativeUnsupported("Cartesian DirectSpeakers position (allocentric panning)")
        if block.get("screenEdgeLock"):
            raise NativeUnsupported("screenEdgeLock on DirectSpeakers")
        freq = item["channel"].get("frequency") or {}
        lfe_freq = freq.get("lowPass") is not None and freq["lowPass"] <= 200 and freq.get("highPass") is None
        labels = [nominal_label(l) for l in block.get("labels") or []]
        is_lfe = lfe_freq or any(l in ("LFE1", "LFE2") for l in labels)
        packs = item.get("packs") or []
        if packs and packs[-1] in ITU_PACKS and labels:
            inl = ITU_PACKS[packs[-1]]
            for lbl, gains, il, ol in RULES:
                if lbl != labels[0] or (il and inl not in il) or (ol and self.layout not in ol):
                    continue
                if all(a in self.names for a, _ in gains):
                    pv = np.zeros(self.n)
                    for a, g in gains:
                        pv[self.names.index(a)] = g
                    return pv, "BS.2127 mapping rule %s -> %s" % (lbl, "+".join(a for a, _ in gains))
        for l in labels:
            if l in self.names:
                i = self.names.index(l)
                if is_lfe == bool(self.is_lfe[i]):
                    pv = np.zeros(self.n); pv[i] = 1.0
                    return pv, "label %s" % l
        P = block["position"]
        tol = 1e-5

        def mm(k):
            v = P.get(k, 1.0 if k == "distance" else 0.0)
            return P.get(k + ":min", v), P.get(k + ":max", v)
        a0, a1 = mm("azimuth"); e0, e1 = mm("elevation"); d0, d1 = mm("distance")
        within = ((_inside_az(self.az, a0, a1, tol) | (np.abs(self.el) >= 90 - tol)) &
                  (self.el > e0 - tol) & (self.el < e1 + tol) & (1.0 > d0 - tol) & (1.0 < d1 + tol))
        within &= self.is_lfe if is_lfe else ~self.is_lfe
        target = cart(P.get("azimuth", 0.0), P.get("elevation", 0.0), P.get("distance", 1.0))
        if within.any():
            cand = np.flatnonzero(within)
            d = np.linalg.norm(self.pos[cand] - target, axis=1)
            k = int(np.argmin(d))
            if np.count_nonzero(np.abs(d[k] - d) < tol) == 1:
                pv = np.zeros(self.n); pv[cand[k]] = 1.0
                return pv, "closest loudspeaker within bounds (%s)" % self.names[cand[k]]
        if is_lfe:
            pv = np.zeros(self.n)
            if "LFE1" in self.names:
                pv[self.names.index("LFE1")] = 1.0
                return pv, "LFE"
            return pv, "LFE discarded (layout has no LFE)"
        pv = np.zeros(self.n)
        pv[~self.is_lfe] = self.psp.gains(target)
        return pv, "point source at az %.1f el %.1f" % (P.get("azimuth", 0.0), P.get("elevation", 0.0))


# ------------------------------------------------------------------------------------- Objects (BS.2127 7.3)

class ObjectGains:
    def __init__(self, layout_name):
        self.ch = layout_channels(layout_name)
        self.is_lfe = np.array([c["lfe"] for c in self.ch])
        self.psp = PointSourcePanner(layout_name)

    def gains(self, block):
        unsupported = []
        if block.get("cartesian"):
            unsupported.append("Cartesian position (allocentric panner)")
        for k in ("width", "height", "depth"):
            if block.get(k):
                unsupported.append("extent %s=%g" % (k, block[k]))
        if block.get("diffuse"):
            unsupported.append("diffuse=%g (decorrelated path)" % block["diffuse"])
        if block.get("divergence"):
            unsupported.append("objectDivergence")
        for k in ("channelLock", "zoneExclusion", "screenRef"):
            if block.get(k):
                unsupported.append(k)
        if block.get("screenEdgeLock"):
            unsupported.append("screenEdgeLock")
        if unsupported:
            raise NativeUnsupported(", ".join(unsupported))
        P = block["position"]
        p = cart(P.get("azimuth", 0.0), P.get("elevation", 0.0), P.get("distance", 1.0))
        g = np.zeros(len(self.ch))
        g[~self.is_lfe] = np.nan_to_num(self.psp.gains(p))
        return g * block["gain"]


def _ceil(fr):
    return int(math.ceil(fr))


def plan(path, layout_name="4+7+0", programme=None, c=None, model=None):
    """Gain segments for every rendering item: (track, a0, a1, g_from, g_to, s, t) meaning samples a0..a1-1 of the
    track are mixed with gains interpolated from g_from (at time s) to g_to (at time t); g_from None means fixed
    g_to.  Raises NativeUnsupported for features the native renderer does not implement."""
    c = c or read_container(path)
    model = model or parse_adm(c["axml"], c["chna"])
    items, notes = rendering_items(model, programme)
    sr = c["fmt"]["sr"]
    N = c["frames"]
    chans = layout_channels(layout_name)
    og = ObjectGains(layout_name)
    dsp = DirectSpeakersPanner(layout_name)
    rep = {"layout": layout_name, "channels": [ch["name"] for ch in chans], "items": [], "notes": notes,
           "renderer": "adm214 native (ITU-R BS.2127 rules: point source + DirectSpeakers)", "frames": N, "sr": sr}
    segs = []
    for it in items:
        typ = it["channel"]["type"]
        if it["mute"]:
            rep["items"].append({"uid": it["uid"], "type": typ, "how": "muted (audioObject mute)"})
            continue
        if it["track"] >= c["fmt"]["channels"]:
            raise ValueError("chna track index %d beyond the %d tracks in the file" % (it["track"] + 1, c["fmt"]["channels"]))
        tr, og_ = it["track"], it["gain"]
        o_start = it["object_start"]
        o_end = o_start + it["object_duration"] if it["object_duration"] is not None else None
        if typ == "DirectSpeakers":
            how = []
            for b in it["channel"]["blocks"]:
                pv, h = dsp.gains(it, b)
                pv = pv * b.get("gain", 1.0) * og_
                s = o_start + (b["rtime"] or 0)
                e = (s + b["duration"]) if b.get("duration") is not None else o_end
                a0 = _ceil(s * sr)
                a1 = N if e is None else min(N, _ceil(e * sr))
                if a1 > a0:
                    segs.append((tr, a0, a1, None, pv, None, None))
                how.append(h)
            rep["items"].append({"uid": it["uid"], "type": typ, "how": sorted(set(how))})
        elif typ == "Objects":
            last_end, last_g = None, None
            for b in it["channel"]["blocks"]:
                if b["rtime"] is None:
                    s, e = o_start, o_end
                else:
                    s = o_start + b["rtime"]
                    e = s + b["duration"] if b.get("duration") is not None else o_end
                if e is not None and o_end is not None:
                    e = min(e, o_end)
                g = og.gains(b) * og_
                dur = (e - s) if e is not None else None
                interp = (b["interpolationLength"] or Fraction(0)) if b.get("jump") else dur
                tgt = s + interp if interp is not None else s
                if e is not None and tgt > e:
                    raise ValueError("interpolationLength longer than block %s" % b["id"])
                g_from = last_g if (last_end is not None and s == last_end) else None
                if g_from is None:
                    tgt = s
                s_smp, t_smp = s * sr, tgt * sr
                e_smp = e * sr if e is not None else Fraction(N)
                a0, a1, a2 = _ceil(s_smp), _ceil(t_smp), min(N, _ceil(e_smp))
                if a1 > a0:
                    segs.append((tr, a0, min(a1, N), g_from, g, s_smp, t_smp))
                if a2 > a1:
                    segs.append((tr, a1, a2, None, g, None, None))
                last_end, last_g = e, g
            rep["items"].append({"uid": it["uid"], "type": typ, "blocks": len(it["channel"]["blocks"]), "how": "point source"})
        else:
            raise NativeUnsupported("%s items (%s)" % (typ, it["uid"]))
    return segs, rep, c


def apply_block(xb, start, segs, n_out):
    """Mix one block of input tracks (samples start..start+len(xb)-1) through the gain segments."""
    out = np.zeros((len(xb), n_out))
    end = start + len(xb)
    for tr, a0, a1, g0, g1, s_smp, t_smp in segs:
        lo, hi = max(a0, start), min(a1, end)
        if hi <= lo:
            continue
        sig = xb[lo - start:hi - start, tr]
        if g0 is None:
            out[lo - start:hi - start] += sig[:, None] * g1[None, :]
        else:
            n = np.arange(lo, hi)
            p = np.array([float((k - s_smp) / (t_smp - s_smp)) for k in n]) if (hi - lo) < 64 else \
                (n - float(s_smp)) / float(t_smp - s_smp)
            out[lo - start:hi - start] += (sig * (1 - p))[:, None] * g0[None, :] + (sig * p)[:, None] * g1[None, :]
    return out


def render_blocks(path, layout_name="4+7+0", programme=None, block_frames=1 << 18):
    """Yield (start, rendered block) with bounded memory; the first item yielded is the render report."""
    segs, rep, c = plan(path, layout_name, programme)
    yield rep
    n_out = len(rep["channels"])
    for start in range(0, c["frames"], block_frames):
        xb = read_samples(path, c, start, block_frames)
        yield start, apply_block(xb, start, segs, n_out)


def render(path, layout_name="4+7+0", programme=None, block_frames=1 << 18):
    """Native BS.2127-rule render of an ADM BWF file: (signal [frames, channels] in BS.2051 order, report)."""
    gen = render_blocks(path, layout_name, programme, block_frames)
    rep = next(gen)
    out = np.zeros((rep["frames"], len(rep["channels"])))
    for start, yb in gen:
        out[start:start + len(yb)] = yb
    return out, rep


# ------------------------------------------------------------------------------------- reference renderer (ear)

def ear_python():
    """Interpreter that has the EBU ADM Renderer (``ear``) importable, or None."""
    cands = [os.environ.get("PM214_EAR_PYTHON"), os.path.join(HERE, "..", "..", "..", "venv_ear", "bin", "python")]
    for p in cands:
        if p and os.path.exists(p):
            r = subprocess.run([p, "-c", "import ear, sys; sys.stdout.write(getattr(ear, '__version__', '') or 'ok')"],
                               capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                return os.path.abspath(p)
    try:
        import ear  # noqa: F401
        import sys
        return sys.executable
    except Exception:
        return None


def render_reference(path, layout_name, out_path, programme=None):
    """Render with the EBU ADM Renderer (BS.2127 reference implementation) via its command line."""
    py = ear_python()
    if not py:
        return None, {"status": "UNSUPPORTED", "reason": "EBU ADM Renderer (ear) not installed"}
    c = read_container(path)
    notes = []
    src = path
    tmp = None
    if c["fmt"]["tag"] != 1:
        # the reference reader takes integer PCM only (it reads IEEE-float data as integers): give it a 32-bit PCM copy
        tmp = out_path + ".pcm32_input.wav"
        if os.path.exists(tmp):
            os.remove(tmp)
        x = read_samples(path, c)
        clip = int(np.count_nonzero(np.abs(x) >= 1.0))
        write_bw64(tmp, np.clip(x, -1.0, 1.0 - 2.0 ** -31), c["fmt"]["sr"], chna_raw=c["chna_raw"], axml=c["axml"],
                   float32=False, bits=32)
        src = tmp
        notes.append("float input converted to 32-bit PCM for the reference renderer (%d samples at or above full scale "
                     "clipped)" % clip)
    cmd = [py, "-m", "ear.cmdline.render_file", "-s", layout_name]
    if programme:
        cmd += ["--programme", programme]
    cmd += [src, out_path]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if tmp:
        os.remove(tmp)
    if r.returncode != 0:
        return None, {"status": "FAILED", "reason": (r.stderr or r.stdout)[-400:]}
    co = read_container(out_path)
    return read_samples(out_path, co), {"status": "OK", "renderer": "EBU ADM Renderer (ear) via %s" % py, "notes": notes,
                                         "output_format": "PCM %d-bit" % co["fmt"]["bits"],
                                         "warnings": [l for l in r.stderr.splitlines() if l.strip()][:10]}


def reference_render_file(path, layout_name, out_path, work_dir, programme=None, block_frames=1 << 18):
    """Bounded-memory reference render for long files: a float input is converted to 32-bit PCM block by block
    (the reference reader takes integer PCM only), then the EBU renderer writes ``out_path`` (it renders in blocks)."""
    py = ear_python()
    if not py:
        return {"status": "UNSUPPORTED", "reason": "EBU ADM Renderer (ear) not installed"}
    c = read_container(path)
    src, tmp, clip = path, None, 0
    if c["fmt"]["tag"] != 1:
        os.makedirs(work_dir, exist_ok=True)
        tmp = os.path.join(work_dir, "pcm32_input.wav")
        if os.path.exists(tmp):
            os.remove(tmp)
        w = BW64StreamWriter(tmp, c["frames"], c["fmt"]["channels"], c["fmt"]["sr"], c["chna_raw"], c["axml"],
                             float32=False, bits=32)
        for _s, xb in sample_blocks(path, c, block_frames):
            clip += int(np.count_nonzero(np.abs(xb) >= 1.0))
            w.write(np.clip(xb, -1.0, 1.0 - 2.0 ** -31))
        w.close()
        src = tmp
    cmd = [py, "-m", "ear.cmdline.render_file", "-s", layout_name]
    if programme:
        cmd += ["--programme", programme]
    cmd += [src, out_path]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=6 * 3600)
    if tmp:
        os.remove(tmp)
    if r.returncode != 0:
        return {"status": "FAILED", "reason": (r.stderr or r.stdout)[-400:]}
    return {"status": "OK", "renderer": "EBU ADM Renderer (ear) via %s" % py, "path": "reference", "file": out_path,
            "notes": ["float input converted to 32-bit PCM for the reference renderer (%d samples clipped)" % clip] if tmp else []}


def render_blocks_any(path, layout_name, work_dir, programme=None, block_frames=1 << 18):
    """(report, factory): factory(start) yields WAV-order blocks of the render from frame `start`; native renderer,
    or the reference renderer through a file when the native one refuses an item (bounded memory either way)."""
    order = WAV_ORDER.get(layout_name)
    try:
        gen = render_blocks(path, layout_name, programme, block_frames)
        rep = next(gen); gen.close()
        names = list(rep["channels"])
        idx = [names.index(n) for n in order[0]] if order else list(range(len(names)))

        def fac(start):
            g = render_blocks(path, layout_name, programme, block_frames)
            next(g)
            for s0, yb in g:
                if s0 + len(yb) <= start:
                    continue
                yield yb[max(0, start - s0):][:, idx]
        return dict(rep, status="OK", path="native", layout=layout_name, wav_order=order[0] if order else names,
                    channel_mask=order[1] if order else None), fac
    except NativeUnsupported as e:
        why = str(e)
    os.makedirs(work_dir, exist_ok=True)
    out = os.path.join(work_dir, "reference_%s.wav" % layout_name)
    if os.path.exists(out):
        os.remove(out)
    r = reference_render_file(path, layout_name, out, work_dir, programme, block_frames)
    if r["status"] != "OK":
        return dict(r, reason="native renderer refused (%s); %s" % (why, r["reason"]), layout=layout_name), None
    co = read_container(out)
    names = [c["name"] for c in layout_channels(layout_name)]
    idx = [names.index(n) for n in order[0]] if order else list(range(len(names)))

    def fac(start):
        for _s, yb in sample_blocks(out, co, block_frames, start):
            yield yb[:, idx]
    return dict(r, layout=layout_name, channels=names, frames=co["frames"], native_refused=why,
                wav_order=order[0] if order else names, channel_mask=order[1] if order else None,
                reason="native renderer does not implement: %s" % why), fac


# ------------------------------------------------------------------------------------- WAV channel masks

WAV_ORDER = {
    "0+2+0": (["M+030", "M-030"], 0x3),
    "0+5+0": (["M+030", "M-030", "M+000", "LFE1", "M+110", "M-110"], 0x60F),
    "2+5+0": (["M+030", "M-030", "M+000", "LFE1", "M+110", "M-110", "U+030", "U-030"], 0x560F),
    "4+5+0": (["M+030", "M-030", "M+000", "LFE1", "M+110", "M-110", "U+030", "U-030", "U+110", "U-110"], 0x2D60F),
    "0+7+0": (["M+030", "M-030", "M+000", "LFE1", "M+135", "M-135", "M+090", "M-090"], 0x63F),
    "4+7+0": (["M+030", "M-030", "M+000", "LFE1", "M+135", "M-135", "M+090", "M-090", "U+045", "U-045", "U+135", "U-135"],
              0x2D63F),
}


def to_wav_order(y, layout_name):
    """Reorder a BS.2051-order render into WAVE_FORMAT_EXTENSIBLE speaker order; returns (y, mask, names)."""
    names = [c["name"] for c in layout_channels(layout_name)]
    if layout_name not in WAV_ORDER:
        return y, None, names
    order, mask = WAV_ORDER[layout_name]
    return y[:, [names.index(n) for n in order]], mask, order


def scale_preserving(src, dst, gain_linear):
    """Write ``dst``: the ADM BWF ``src`` with every track multiplied by ``gain_linear`` (a renderer is linear in its
    input, so every render of ``dst`` is ``gain_linear`` times the render of ``src``).  chna and axml are copied
    byte for byte.  Returns a verification record."""
    c = read_container(src)
    x = read_samples(src, c)
    fmt = c["fmt"]
    y = x * gain_linear
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    write_bw64(dst, y, fmt["sr"], chna_raw=c["chna_raw"], axml=c["axml"], float32=True)
    d = read_container(dst)
    return {"path": dst, "gain_db": 20 * math.log10(gain_linear) if gain_linear > 0 else None,
            "chna_identical": d["chna_raw"] == c["chna_raw"], "axml_identical": d["axml"] == c["axml"],
            "sample_peak_after": peak, "tracks": fmt["channels"], "frames": c["frames"]}


# ------------------------------------------------------------------------------------- engine integration

DEFAULT_ANALYSIS_LAYOUT = "4+7+0"
DEFAULT_DELIVERABLES = ("0+2+0", "0+5+0", "4+7+0")


def render_any(path, layout_name, work_dir, programme=None):
    """Native render; when an item needs a feature the native renderer refuses, the EBU reference renderer.
    Returns (y in BS.2051 order, record) or (None, record with status UNSUPPORTED/FAILED)."""
    try:
        y, rep = render(path, layout_name, programme)
        return y, dict(rep, status="OK", path="native")
    except NativeUnsupported as e:
        why = str(e)
    os.makedirs(work_dir, exist_ok=True)
    out = os.path.join(work_dir, "reference_%s.wav" % layout_name)
    if os.path.exists(out):
        os.remove(out)
    y, rrep = render_reference(path, layout_name, out, programme)
    if y is None:
        return None, {"status": rrep["status"], "reason": "native renderer refused (%s); %s" % (why, rrep["reason"]),
                      "layout": layout_name}
    names = [c["name"] for c in layout_channels(layout_name)]
    return y, dict(rrep, layout=layout_name, channels=names, path="reference",
                   native_refused=why, reason="native renderer does not implement: %s" % why)


def engine_decode(path, info, goal, work_dir):
    """Rendered analysis signal for an ADM BWF input: (x in WAV speaker order, channel mask, record)."""
    lay = (goal or {}).get("adm_layout") or DEFAULT_ANALYSIS_LAYOUT
    y, rec = render_any(path, lay, work_dir, (goal or {}).get("adm_programme"))
    if y is None:
        return None, None, rec
    yw, mask, order = to_wav_order(y, lay)
    rec.update(layout=lay, wav_order=order, channel_mask=mask)
    return yw, mask, rec


def engine_outputs(path, info, goal, out_dir, kl, ksp, sr):
    """Deliverables for an ADM BWF input: renders to BS.2051 layouts (WAV with speaker masks) and, when a loudness
    target is given, a metadata-preserving gain-adjusted ADM BWF whose re-render is verified."""
    os.makedirs(out_dir, exist_ok=True)
    rec = {"renders": [], "object_based_output": None}
    work = os.path.join(out_dir, "work")
    lays = list((goal or {}).get("adm_deliverables") or DEFAULT_DELIVERABLES)
    an_lay = (goal or {}).get("adm_layout") or DEFAULT_ANALYSIS_LAYOUT
    if an_lay not in lays:
        lays.append(an_lay)
    meas = {}
    for lay in lays:
        y, r = render_any(path, lay, work, (goal or {}).get("adm_programme"))
        if y is None:
            rec["renders"].append(dict(r, layout=lay))
            continue
        yw, mask, order = to_wav_order(y, lay)
        p = os.path.join(out_dir, "render_%s.wav" % lay)
        write_bw64(p, yw, sr, float32=True, channel_mask=mask)
        names = ksp.layout(yw.shape[1], mask)["names"] if mask else order
        old = kl.LAYOUT_OVERRIDE
        kl.LAYOUT_OVERRIDE = kl.channel_weights_named(names) if mask else None
        try:
            lufs, _ = kl.integrated_lufs(yw, sr)
        finally:
            kl.LAYOUT_OVERRIDE = old
        tp_lin, _L = kl.true_peak(yw, sr)
        tp = float(20 * np.log10(max(tp_lin, 1e-12)))
        meas[lay] = (lufs, tp, y)
        rec["renders"].append({"layout": lay, "status": "OK", "path": p, "renderer": r.get("path"),
                               "channels": order, "channel_mask": mask, "integrated_lufs": lufs, "true_peak_dbtp": tp,
                               "native_refused": r.get("native_refused")})
    tgt = (goal or {}).get("target_lufs")
    ceil = (goal or {}).get("ceiling_dbtp")
    if tgt is not None and an_lay in meas and np.isfinite(meas[an_lay][0]):
        g_db = tgt - meas[an_lay][0]
        limited = None
        if ceil is not None:
            worst = max(m[1] for m in meas.values())
            if worst + g_db > ceil:
                limited = "gain limited by the %s dBTP ceiling over the rendered layouts (worst %.2f dBTP)" % (ceil, worst)
                g_db = ceil - worst
        g = 10 ** (g_db / 20.0)
        dst = os.path.join(out_dir, "adm_gain_%+.2fdB.wav" % g_db)
        v = scale_preserving(path, dst, g)
        # verification: the native render of the new file must equal gain x the render of the original
        try:
            y2, _ = render(dst, an_lay)
            y1 = meas[an_lay][2]
            v["render_check"] = {"layout": an_lay, "max_abs_diff": float(np.max(np.abs(y2 - g * y1))),
                                 "tolerance": float(2.0 ** -23 * max(1.0, np.max(np.abs(g * y1))) * 4)}
            v["render_check"]["passed"] = v["render_check"]["max_abs_diff"] <= v["render_check"]["tolerance"]
        except NativeUnsupported as e:
            v["render_check"] = {"status": "UNVERIFIED", "reason": "native renderer refused (%s); the reference renderer "
                                 "is linear, so its render scales by the same gain" % e}
        v.update(target_lufs=tgt, measured_lufs_before=meas[an_lay][0], applied_gain_db=g_db, ceiling_limit=limited,
                 measured_on=an_lay, metadata="chna and axml chunks copied byte for byte",
                 scope="only processing that commutes with rendering (a broadband gain) is applied object-based; "
                       "every other transform of this run is channel-based on the %s render" % an_lay)
        rec["object_based_output"] = v
    else:
        rec["object_based_output"] = {"status": "NOT_APPLICABLE", "reason": "no target_lufs in the goal: no object-based "
                                      "gain to apply" if tgt is None else "analysis render has no measurable loudness"}
    shutil.rmtree(work, ignore_errors=True)
    return rec
