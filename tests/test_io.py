import hashlib
import subprocess

import numpy as np
import pytest
import soundfile as sf
import synth

from sonic_ultra.core import AudioFormatError, AudioStore, EncodeError
from sonic_ultra.io import ExportSpec, export, ffmpeg, load, probe, resample_store

needs_ffmpeg = pytest.mark.skipif(ffmpeg.find_ffmpeg() is None, reason="ffmpeg missing")


def _encode(src, dst, *args):
    subprocess.run([ffmpeg.find_ffmpeg(), "-v", "error", "-y", "-i", str(src), *args, str(dst)], check=True)


@needs_ffmpeg
@pytest.mark.parametrize(
    "ext,args,codec,lossy",
    [
        (".mp3", ["-c:a", "libmp3lame", "-b:a", "192k"], "mp3", True),
        (".m4a", ["-c:a", "aac", "-b:a", "192k"], "aac", True),
        (".aac", ["-c:a", "aac", "-b:a", "192k"], "aac", True),
        (".m4a", ["-c:a", "alac"], "alac", False),
        (".ogg", ["-c:a", "libvorbis"], "vorbis", True),
        (".opus", ["-c:a", "libopus"], "opus", True),
        (".flac", ["-c:a", "flac"], "flac", False),
        (".aiff", [], "pcm 16", False),
        (".wav", [], "pcm 16", False),
    ],
)
def test_every_input_format_decodes(tmp_path, ext, args, codec, lossy):
    x = synth.song(3.0)
    src = tmp_path / "src.wav"
    sf.write(src, x, 44100, "PCM_16")
    if ext == ".wav":
        f = src
    else:
        f = tmp_path / f"한글 이름{ext}"
        _encode(src, f, *args)
    store, info = load(f)
    assert (info.codec, info.lossy_codec, store.channels) == (codec, lossy, 2)
    assert info.bitrate_bps > 0
    assert store.sr == (48000 if ext == ".opus" else 44100)
    assert store.duration == pytest.approx(3.0, abs=0.06)
    if not lossy:
        assert np.array_equal(store.data, sf.read(src, dtype="float32")[0])


@pytest.mark.parametrize("fmt,depth,subtype", [("wav", 16, "PCM_16"), ("wav", 24, "PCM_24"), ("wav", 32, "FLOAT"),
                                               ("flac", 16, "PCM_16"), ("flac", 24, "PCM_24")])  # fmt: skip
@pytest.mark.parametrize("sr", [44100, 192000])
def test_unmodified_export_is_bit_identical(tmp_path, fmt, depth, subtype, sr):
    src = tmp_path / f"in.{fmt}"
    sf.write(src, np.clip(synth.song(1.0, sr, level=0.5), -1, 1), sr, subtype)
    store, _ = load(src)
    rep = export(store, tmp_path / "out", ExportSpec(fmt, depth), src, modified=False)
    dtype = "float32" if depth == 32 else "int32"
    a, b = sf.read(src, dtype=dtype), sf.read(rep.path, dtype=dtype)
    assert np.array_equal(a[0], b[0]) and b[1] == sr
    assert not rep.dithered and rep.trim_db == 0


def test_32bit_integer_source_keeps_every_bit(tmp_path):
    x = synth.rng().integers(-(2**31), 2**31 - 1, (5000, 2), dtype=np.int32)
    sf.write(tmp_path / "a.wav", x, 48000, "PCM_32")
    store, _ = load(tmp_path / "a.wav")
    assert np.array_equal(np.rint(store.data * 2**31).astype(np.int64), x)


def test_dither_only_when_word_length_is_reduced(tmp_path, song44):
    store = AudioStore((song44 * 0.5).astype(np.float32), 44100)
    r16 = export(store, tmp_path / "a", ExportSpec("wav", 16))
    r24 = export(store, tmp_path / "b", ExportSpec("wav", 24))
    assert r16.dithered and not r24.dithered


def test_dither_removes_quantisation_distortion(tmp_path):
    # A -92 dBFS sine is under 1 LSB of 16 bit. Rounded without dither it becomes
    # a three-level staircase with strong odd harmonics; TPDF dither turns that
    # signal-dependent distortion into signal-independent noise.
    x = synth.sine(1000, 8, 10 ** (-92 / 20), 48000)
    store = AudioStore(np.stack([x, x], 1).astype(np.float32), 48000)

    def thd_db(dither):
        r = export(store, tmp_path / dither, ExportSpec("wav", 16, dither=dither))
        y = sf.read(r.path)[0][:, 0]
        p = np.abs(np.fft.rfft(y * np.hanning(y.size))) ** 2
        tone = lambda f: p[f * 8 - 2 : f * 8 + 3].sum()  # noqa: E731
        return 10 * np.log10(sum(tone(1000 * k) for k in (3, 5, 7, 9, 11)) / tone(1000))

    assert thd_db("off") > -20
    assert thd_db("auto") < thd_db("off") - 10


def test_source_is_never_overwritten(tmp_path, song44):
    src = tmp_path / "song.wav"
    sf.write(src, song44, 44100, "PCM_16")
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    store, _ = load(src)
    with pytest.raises(EncodeError):
        export(store, src, ExportSpec("wav", 16), src, overwrite=True)
    (tmp_path / "link.wav").symlink_to(src)
    with pytest.raises(EncodeError):
        export(store, tmp_path / "link.wav", ExportSpec("wav", 16), src, overwrite=True)
    assert hashlib.sha256(src.read_bytes()).hexdigest() == digest
    r1 = export(store, tmp_path / "o.wav", ExportSpec("wav", 16), src)
    r2 = export(store, tmp_path / "o.wav", ExportSpec("wav", 16), src)
    assert r1.path != r2.path
    assert not list(tmp_path.glob(".*part*"))


@needs_ffmpeg
@pytest.mark.parametrize("fmt", ["mp3", "aac"])
def test_lossy_export_keeps_codec_overs_below_full_scale(tmp_path, fmt):
    x = np.clip(synth.song(6.0, level=1.4), -0.97, 0.97)  # dense signal provokes codec overshoot
    r = export(AudioStore(x.astype(np.float32), 44100), tmp_path / "o", ExportSpec(fmt, bitrate_kbps=192))
    assert r.true_peak_dbtp <= 0.0
    store, info = load(r.path)
    assert info.lossy_codec and store.duration == pytest.approx(6.0, abs=0.06)


@needs_ffmpeg
def test_high_rate_source_is_converted_for_mp3(tmp_path):
    x = synth.song(2.0, 96000)
    r = export(AudioStore(x.astype(np.float32), 96000), tmp_path / "o", ExportSpec("mp3"))
    assert r.sample_rate == 48000 and "export.note.lossy_rate" in r.notes


@needs_ffmpeg
def test_tags_are_copied(tmp_path, song44):
    src = tmp_path / "s.wav"
    sf.write(src, song44, 44100, "PCM_16")
    _encode(src, tmp_path / "s.mp3", "-metadata", "title=제목", "-metadata", "artist=가수", "-b:a", "192k")
    store, _ = load(tmp_path / "s.mp3")
    r = export(store, tmp_path / "o", ExportSpec("flac", 24), tmp_path / "s.mp3")
    with sf.SoundFile(r.path) as f:
        assert (f.title, f.artist, f.subtype) == ("제목", "가수", "PCM_24")


def test_resample_is_transparent():
    x = synth.sine(15000, 2.0, 0.5, 44100)[:, None]
    up = resample_store(AudioStore(x.astype(np.float64), 44100), 96000)
    assert up.frames == round(88200 * 96000 / 44100)
    ref = synth.sine(15000, 2.0, 0.5, 96000)
    mid = slice(20000, -20000)
    assert synth.sdr(ref[mid], up.data[mid, 0]) > 100


@pytest.mark.parametrize("content", [b"", b"not audio at all" * 50])
def test_bad_files_raise_a_clear_error(tmp_path, content):
    p = tmp_path / "bad.mp3"
    p.write_bytes(content)
    with pytest.raises(AudioFormatError):
        load(p)
    with pytest.raises(AudioFormatError):
        probe(tmp_path / "missing.wav")


def test_surround_and_nan_are_rejected(tmp_path):
    sf.write(tmp_path / "six.wav", np.zeros((5000, 6)), 48000)
    with pytest.raises(AudioFormatError):
        load(tmp_path / "six.wav")
    x = np.zeros((5000, 2), np.float32)
    x[100] = np.nan
    sf.write(tmp_path / "nan.wav", x, 48000, "FLOAT")
    with pytest.raises(AudioFormatError):
        load(tmp_path / "nan.wav")


def test_large_buffers_use_a_memory_map():
    s = AudioStore.allocate(100_000, 2, 44100, threshold=1000)
    assert s.is_memmap
    path = s._path
    s.data[:] = 0.5
    assert s.read(-10, 10)[0].tolist() == [0.0] * 10 + [0.5] * 10
    s.close()
    assert not path.exists()


def test_leftovers_of_a_crash_are_removed(tmp_path, monkeypatch):
    """Decoded music must not stay on the disk when the program was killed."""
    import os
    import subprocess
    import sys
    import tempfile

    from sonic_ultra.core.audio import Workspace

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    code = "import tempfile,sys,time; tempfile.tempdir=sys.argv[1]; from sonic_ultra.core.audio import Workspace; Workspace.new_file('.dec').write_bytes(b'music'); print('up', flush=True); time.sleep(60)"  # noqa: E501
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    alive, dead = (subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], stdout=subprocess.PIPE, env=env) for _ in range(2))
    try:
        assert alive.stdout.readline() and dead.stdout.readline()
        dead.kill()
        dead.wait()
        foreign = tmp_path / "sonic-ultra-foreign"
        foreign.mkdir()
        monkeypatch.setattr(Workspace, "_root", None)
        monkeypatch.setattr(Workspace, "_held", None)
        Workspace.root()
        left = {p.name for p in tmp_path.iterdir()}
        assert len(left) == 3 and foreign.name in left and Workspace.root().name in left
        Workspace.cleanup()
    finally:
        alive.kill()
        alive.wait()
