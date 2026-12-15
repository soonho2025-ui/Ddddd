"""Input/output for the 213 universal engine.

* native WAV/RF64 parser (PCM 8/16/24/32, IEEE float 32/64, WAVE_FORMAT_EXTENSIBLE) - no third-party code
* AIFF/AIFC (big-endian PCM) native parser
* every other container/codec (FLAC, MP3, AAC/M4A, ALAC, Ogg Vorbis, Opus, ...) through the ffmpeg
  executable when present; when absent the format is reported UNSUPPORTED, never silently guessed
* information-loss log (lossy codec, decoder resampling, channel changes)
* original preservation: byte copy + SHA-256 into a vault, output files opened with O_EXCL
* streaming block reader with bounded memory
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess

import numpy as np

LOSSLESS = {"pcm_s8", "pcm_u8", "pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_s24be", "pcm_s32le", "pcm_s32be",
            "pcm_f32le", "pcm_f32be", "pcm_f64le", "pcm_f64be", "flac", "alac", "wavpack", "tta", "ape"}
LOSSY = {"mp3", "aac", "vorbis", "opus", "ac3", "eac3", "wmav2", "mp2"}


def ffmpeg_path():
    return shutil.which("ffmpeg"), shutil.which("ffprobe")


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ WAV

_EXT_PCM = b"\x01\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
_EXT_FLT = b"\x03\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"


def _wav_header(f):
    riff = f.read(12)
    if len(riff) < 12 or riff[:4] not in (b"RIFF", b"RF64", b"BW64") or riff[8:12] != b"WAVE":
        raise ValueError("not a RIFF/RF64/BW64 WAVE file")
    rf64 = riff[:4] in (b"RF64", b"BW64")   # BW64 (ITU-R BS.2088) uses the RF64 ds64 size scheme
    fmt = None; data_off = data_len = None; ds64_data = None
    while True:
        h = f.read(8)
        if len(h) < 8:
            break
        cid, size = h[:4], struct.unpack("<I", h[4:])[0]
        if cid == b"ds64":
            body = f.read(size)
            ds64_data = struct.unpack("<Q", body[8:16])[0]
        elif cid == b"fmt ":
            body = f.read(size)
            tag, ch, sr, _br, align, bits = struct.unpack("<HHIIHH", body[:16])
            valid = bits; mask = None
            if tag == 0xFFFE and size >= 40:
                valid, mask = struct.unpack("<HI", body[18:24])
                sub = body[24:40]
                tag = 1 if sub == _EXT_PCM else 3 if sub == _EXT_FLT else -1
            fmt = {"tag": tag, "channels": ch, "sr": sr, "block_align": align, "bits": bits,
                   "valid_bits": valid, "channel_mask": mask}
        elif cid == b"data":
            data_off = f.tell()
            data_len = ds64_data if (rf64 and size == 0xFFFFFFFF and ds64_data is not None) else size
            break
        else:
            f.seek(size + (size & 1), 1)
            continue
        if size & 1:
            f.seek(1, 1)
    if fmt is None or data_off is None:
        raise ValueError("WAVE without fmt or data chunk")
    if fmt["tag"] not in (1, 3):
        raise ValueError("unsupported WAVE format tag %r" % fmt["tag"])
    fsize = os.fstat(f.fileno()).st_size
    data_len = min(data_len, fsize - data_off)
    fmt.update(data_offset=data_off, data_bytes=data_len, frames=data_len // fmt["block_align"], rf64=rf64)
    return fmt


def _decode_pcm(raw, fmt):
    ch, bits, tag = fmt["channels"], fmt["bits"], fmt["tag"]
    if tag == 3:
        dt = {32: "<f4", 64: "<f8"}[bits]
        x = np.frombuffer(raw, dt).astype(np.float64)
    elif bits == 8:
        x = (np.frombuffer(raw, np.uint8).astype(np.float64) - 128.0) / 128.0
    elif bits == 16:
        x = np.frombuffer(raw, "<i2").astype(np.float64) / 32768.0
    elif bits == 24:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        x = v.astype(np.float64) / float(1 << 23)
    elif bits == 32:
        x = np.frombuffer(raw, "<i4").astype(np.float64) / float(1 << 31)
    else:
        raise ValueError("unsupported PCM bit depth %d" % bits)
    return x.reshape(-1, ch)


def read_wav(path, start=0, frames=None):
    with open(path, "rb") as f:
        fmt = _wav_header(f)
        n = fmt["frames"] - start if frames is None else min(frames, fmt["frames"] - start)
        f.seek(fmt["data_offset"] + start * fmt["block_align"])
        raw = f.read(max(0, n) * fmt["block_align"])
    return _decode_pcm(raw, fmt), fmt


# ------------------------------------------------------------------ AIFF

def _ext80(b):
    exp = ((b[0] & 0x7F) << 8) | b[1]
    mant = int.from_bytes(b[2:10], "big")
    if exp == 0 and mant == 0:
        return 0.0
    return mant * 2.0 ** (exp - 16383 - 63) * (-1 if b[0] & 0x80 else 1)


def read_aiff(path):
    with open(path, "rb") as f:
        h = f.read(12)
        if h[:4] != b"FORM" or h[8:12] not in (b"AIFF", b"AIFC"):
            raise ValueError("not AIFF")
        aifc = h[8:12] == b"AIFC"
        comm = None; data = None
        while True:
            c = f.read(8)
            if len(c) < 8:
                break
            cid, size = c[:4], struct.unpack(">I", c[4:])[0]
            body = f.read(size + (size & 1))
            if cid == b"COMM":
                ch, frames, bits = struct.unpack(">hIh", body[:8])
                sr = _ext80(body[8:18])
                comp = body[18:22] if aifc else b"NONE"
                comm = (ch, frames, bits, sr, comp)
            elif cid == b"SSND":
                off = struct.unpack(">I", body[:4])[0]
                data = body[8 + off:8 + size]
    if comm is None or data is None:
        raise ValueError("AIFF without COMM/SSND")
    ch, frames, bits, sr, comp = comm
    if comp not in (b"NONE", b"twos", b"in24", b"in32", b"fl32", b"fl64"):
        raise ValueError("AIFC compression %r not supported natively" % comp)
    if comp == b"fl32":
        x = np.frombuffer(data[: frames * ch * 4], ">f4").astype(np.float64)
    elif comp == b"fl64":
        x = np.frombuffer(data[: frames * ch * 8], ">f8").astype(np.float64)
    else:
        nb = (bits + 7) // 8
        raw = np.frombuffer(data[: frames * ch * nb], np.uint8).reshape(-1, nb).astype(np.int64)
        v = np.zeros(len(raw), np.int64)
        for i in range(nb):
            v = (v << 8) | raw[:, i]
        v = np.where(v >= 1 << (8 * nb - 1), v - (1 << (8 * nb)), v)
        x = v.astype(np.float64) / float(1 << (8 * nb - 1))
    return x.reshape(-1, ch), {"sr": int(round(sr)), "channels": ch, "bits": bits, "frames": frames,
                               "codec": "pcm_aiff_" + comp.decode()}


# ------------------------------------------------------------------ probe / decode

def probe(path):
    """Container/codec facts. Native for WAV/AIFF; ffprobe otherwise; UNSUPPORTED if neither works."""
    info = {"path": os.path.abspath(path), "bytes": os.path.getsize(path), "sha256": sha256_file(path)}
    with open(path, "rb") as f:
        head = f.read(12)
    try:
        if head[:4] in (b"RIFF", b"RF64", b"BW64") and head[8:12] == b"WAVE":
            with open(path, "rb") as f:
                fmt = _wav_header(f)
            info.update(container="wav", codec=("pcm_f%d" % fmt["bits"]) if fmt["tag"] == 3 else "pcm_s%d" % fmt["bits"],
                        sr=fmt["sr"], channels=fmt["channels"], bits=fmt["bits"], frames=fmt["frames"],
                        lossless=True, reader="native", channel_mask=fmt["channel_mask"])
            info["duration_s"] = fmt["frames"] / fmt["sr"]
            info["status"] = "OK"
            try:
                from . import adm214
                c = adm214.read_container(path)
                if c.get("chna") and c["chna"]["entries"]:
                    info["adm"] = adm214.summary(path)
                    info["container"] = "adm_bwf"
            except Exception as e:  # an unreadable chna/axml is reported, never guessed around
                info["adm_error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
            return info
        if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
            x, m = read_aiff(path)
            info.update(container="aiff", codec=m["codec"], sr=m["sr"], channels=m["channels"], bits=m["bits"],
                        frames=m["frames"], lossless=True, reader="native", duration_s=m["frames"] / m["sr"], status="OK")
            return info
    except ValueError as e:
        info["native_error"] = str(e)
    if path.lower().endswith((".atmos", ".atmos.metadata", ".atmos.audio")):
        info.update(status="UNSUPPORTED", reason="Dolby Atmos master file set (DAMF) is a proprietary format with no "
                    "available reader; export an ADM BWF (ITU-R BS.2076) master instead, which this engine renders")
        return info
    _, ffprobe = ffmpeg_path()
    if not ffprobe:
        info.update(status="UNSUPPORTED", reason="no native reader for this container and ffprobe not installed")
        return info
    r = subprocess.run([ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        info.update(status="FAILED", reason=r.stderr.strip()[:300])
        return info
    j = json.loads(r.stdout)
    a = [s for s in j.get("streams", []) if s.get("codec_type") == "audio"]
    if not a:
        info.update(status="FAILED", reason="no audio stream")
        return info
    s = a[0]
    codec = s.get("codec_name")
    bits = int(s.get("bits_per_raw_sample") or s.get("bits_per_sample") or 0) or None
    dur = float(s.get("duration") or j.get("format", {}).get("duration") or 0)
    prof = (s.get("profile") or "") + " " + json.dumps(s.get("side_data_list") or [])
    if codec in ("eac3", "truehd", "ac4") and ("atmos" in prof.lower() or "joc" in prof.lower()):
        info["object_audio"] = ("Dolby Atmos object metadata in this %s stream is UNSUPPORTED (proprietary; no decoder "
                                "available): only the channel bed decoded by ffmpeg is processed" % codec)
    info.update(container=j.get("format", {}).get("format_name"), codec=codec, sr=int(s["sample_rate"]),
                channels=int(s["channels"]), channel_layout=s.get("channel_layout"), bits=bits,
                duration_s=dur, lossless=codec in LOSSLESS or (codec or "").startswith("pcm_"),
                lossy=codec in LOSSY, reader="ffmpeg", audio_streams=len(a), status="OK")
    return info


def decode(path, info=None):
    """Return (x float64 [frames, ch], sr, info_with_loss_log)."""
    info = dict(info or probe(path))
    loss = []
    if info.get("status") in ("UNSUPPORTED", "FAILED"):
        raise RuntimeError("%s: %s" % (info["status"], info.get("reason")))
    if info.get("reader") == "native" and info["container"] in ("wav", "adm_bwf"):
        x, _ = read_wav(path)
    elif info.get("reader") == "native":
        x, _ = read_aiff(path)
    else:
        ffmpeg, _ = ffmpeg_path()
        r = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0", "-f", "f64le",
                            "-acodec", "pcm_f64le", "-ac", str(info["channels"]), "-ar", str(info["sr"]), "-"],
                           capture_output=True, timeout=3600)
        if r.returncode != 0:
            raise RuntimeError("FAILED: ffmpeg decode: " + r.stderr.decode(errors="replace")[:300])
        x = np.frombuffer(r.stdout, "<f8").reshape(-1, info["channels"]).copy()
        if info.get("lossy"):
            loss.append("source codec %s is lossy: content above the codec's bandwidth and below its "
                        "masking threshold is already gone; analysis reflects the decoded signal" % info["codec"])
        if info.get("audio_streams", 1) > 1:
            loss.append("only the first of %d audio streams decoded" % info["audio_streams"])
        if info.get("object_audio"):
            loss.append(info["object_audio"])
    info["decoded_frames"] = int(len(x))
    info["information_loss"] = loss
    return x, int(info["sr"]), info


def blocks(path, block_frames=65536, info=None):
    """Yield float64 blocks [n, ch] with bounded memory (WAV: seek; other formats: ffmpeg pipe)."""
    info = info or probe(path)
    if info.get("reader") == "native" and info["container"] in ("wav", "adm_bwf"):
        with open(path, "rb") as f:
            fmt = _wav_header(f)
            f.seek(fmt["data_offset"])
            left = fmt["frames"]
            while left > 0:
                n = min(block_frames, left)
                raw = f.read(n * fmt["block_align"])
                if not raw:
                    break
                yield _decode_pcm(raw, fmt)
                left -= n
        return
    if info.get("reader") == "native":
        x, _ = read_aiff(path)
        for i in range(0, len(x), block_frames):
            yield x[i:i + block_frames]
        return
    ffmpeg, _ = ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("UNSUPPORTED: ffmpeg not installed")
    ch = info["channels"]
    p = subprocess.Popen([ffmpeg, "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0", "-f", "f64le", "-acodec",
                          "pcm_f64le", "-ac", str(ch), "-"], stdout=subprocess.PIPE)
    try:
        need = block_frames * ch * 8
        while True:
            raw = p.stdout.read(need)
            if not raw:
                break
            raw = raw[: len(raw) - len(raw) % (8 * ch)]
            yield np.frombuffer(raw, "<f8").reshape(-1, ch)
    finally:
        p.stdout.close(); p.wait()


# ------------------------------------------------------------------ write / preserve

def _open_new(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    return os.fdopen(fd, "wb")


def encode_samples(x, bits=24, float_format=False):
    """Interleaved little-endian sample bytes of a float block (integer formats clip at full scale)."""
    x = np.asarray(x, np.float64)
    if x.ndim == 1:
        x = x[:, None]
    if float_format:
        if bits not in (32, 64):
            raise ValueError("float WAV must be 32 or 64 bits, got %r" % bits)
        return x.astype("<f4" if bits == 32 else "<f8").tobytes()
    y = np.clip(x, -1.0, 1.0 - 2.0 ** (1 - bits))
    if bits == 16:
        return np.round(y * 32768).astype("<i2").tobytes()
    if bits == 24:
        v = np.round(y * (1 << 23)).astype(np.int32).ravel()
        b = np.empty((v.size, 3), np.uint8)
        b[:, 0] = v & 255; b[:, 1] = (v >> 8) & 255; b[:, 2] = (v >> 16) & 255
        return b.tobytes()
    if bits == 32:
        return np.round(y * float(1 << 31)).astype("<i4").tobytes()
    if bits == 8:
        return (np.round(y * 128) + 128).astype(np.uint8).tobytes()
    raise ValueError("bits")


def fmt_chunk(ch, sr, bits=24, float_format=False, channel_mask=None):
    tag = 3 if float_format else 1
    align = ch * bits // 8
    extensible = ch > 2 or bits > 16
    if extensible:
        mask = channel_mask if channel_mask is not None else {1: 4, 2: 3, 6: 0x3F, 8: 0x63F, 12: 0x2D63F}.get(ch, 0)
        return struct.pack("<HHIIHHHHI", 0xFFFE, ch, sr, sr * align, align, bits, 22, bits, mask) + \
            (_EXT_FLT if tag == 3 else _EXT_PCM)
    return struct.pack("<HHIIHH", tag, ch, sr, sr * align, align, bits)


def wav_header(frames, ch, sr, bits=24, float_format=False, channel_mask=None, rf64=None):
    """Header bytes up to the start of the sample data; RF64 (EBU Tech 3306, ds64) when the data passes 4 GiB.
    Returns (header, pad): `pad` is the byte that follows odd-sized data."""
    fmt = fmt_chunk(ch, sr, bits, float_format, channel_mask)
    dlen = frames * ch * bits // 8
    pad = b"\x00" if dlen & 1 else b""
    riff_len = 4 + 8 + len(fmt) + 8 + dlen + len(pad)
    if not rf64 and riff_len <= 0xFFFFFFFF and dlen <= 0xFFFFFFFF:
        return (b"RIFF" + struct.pack("<I", riff_len) + b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt +
                b"data" + struct.pack("<I", dlen)), pad
    ds64 = struct.pack("<QQQI", riff_len + 36, dlen, frames, 0)
    return (b"RF64" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE" + b"ds64" + struct.pack("<I", len(ds64)) + ds64 +
            b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", 0xFFFFFFFF)), pad


def write_wav(path, x, sr, bits=24, float_format=False, dither_seed=None, channel_mask=None):
    """Write a new WAV; never overwrites. Integer formats clip at full scale and are reported."""
    x = np.asarray(x, np.float64)
    if x.ndim == 1:
        x = x[:, None]
    n, ch = x.shape
    report = {"clipped_samples": int(np.sum(np.abs(x) > 1.0)) if not float_format else 0}
    if float_format:
        if bits not in (32, 64):
            raise ValueError("float WAV must be 32 or 64 bits, got %r" % bits)
    elif dither_seed is not None and bits < 24:
        from . import k_loud
        x = k_loud.quantize(x, bits, "tpdf", dither_seed)
    data = encode_samples(x, bits, float_format)
    head, pad = wav_header(n, ch, sr, bits, float_format, channel_mask)
    with _open_new(path) as f:
        f.write(head); f.write(data); f.write(pad)
    report.update(path=os.path.abspath(path), sha256=sha256_file(path), frames=n, channels=ch, sr=sr, bits=bits,
                  float=float_format)
    return report


class WavStreamWriter:
    """Writes a WAV of known length block by block (bounded memory); bytes equal write_wav of the whole signal."""

    def __init__(self, path, frames, ch, sr, bits=24, float_format=False, channel_mask=None, rf64=None):
        self.head, self.pad = wav_header(frames, ch, sr, bits, float_format, channel_mask, rf64)
        self.f = _open_new(path)
        self.f.write(self.head)
        self.path, self.frames, self.ch, self.bits, self.float = path, frames, ch, bits, float_format
        self.n = 0
        self.clipped = 0

    def write(self, x):
        x = np.asarray(x, np.float64)
        if x.ndim == 1:
            x = x[:, None]
        if self.n + len(x) > self.frames:
            raise ValueError("more frames than declared in the header")
        if not self.float:
            self.clipped += int(np.sum(np.abs(x) > 1.0))
        self.f.write(encode_samples(x, self.bits, self.float))
        self.n += len(x)

    def close(self):
        if self.n != self.frames:
            self.f.close()
            raise ValueError("declared %d frames, wrote %d" % (self.frames, self.n))
        self.f.write(self.pad)
        self.f.close()
        return {"path": os.path.abspath(self.path), "sha256": sha256_file(self.path), "frames": self.n,
                "channels": self.ch, "bits": self.bits, "float": self.float, "clipped_samples": self.clipped,
                "container": "RF64" if self.head[:4] == b"RF64" else "RIFF"}


def backup_original(path, vault_dir):
    """Byte-exact copy into the vault; verified by SHA-256 before anything else runs."""
    os.makedirs(vault_dir, exist_ok=True)
    src_hash = sha256_file(path)
    dst = os.path.join(vault_dir, src_hash[:16] + "_" + os.path.basename(path))
    if not os.path.exists(dst):
        with open(path, "rb") as s, _open_new(dst) as d:
            shutil.copyfileobj(s, d, 1 << 20)
    ok = sha256_file(dst) == src_hash
    if not ok:
        raise RuntimeError("FAILED: vault copy hash mismatch")
    return {"original": os.path.abspath(path), "vault_copy": dst, "sha256": src_hash, "verified": ok}


def verify_unchanged(record):
    return sha256_file(record["original"]) == record["sha256"]


def encode_with_ffmpeg(x, sr, path, codec_args, bits=24):
    """Encode a float signal through ffmpeg (used by the synthetic corpus). Returns the command used."""
    ffmpeg, _ = ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("UNSUPPORTED: ffmpeg not installed")
    x = np.asarray(x, np.float64)
    if x.ndim == 1:
        x = x[:, None]
    if os.path.exists(path):
        raise FileExistsError(path)
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-f", "f64le", "-ar", str(sr), "-ac", str(x.shape[1]), "-i", "-"] + \
        list(codec_args) + [path]
    r = subprocess.run(cmd, input=x.astype("<f8").tobytes(), capture_output=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg encode failed: " + r.stderr.decode(errors="replace")[:300])
    return cmd
