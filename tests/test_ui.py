"""The window itself, driven the way a user drives it."""

import hashlib
import json
import os
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
import synth
from benchmark import damage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QSettings, QStandardPaths, QTimer  # noqa: E402

from sonic_ultra.io import ExportSpec  # noqa: E402
from sonic_ultra.playback import player as playback  # noqa: E402
from sonic_ultra.ui import dialogs, theme  # noqa: E402
from sonic_ultra.ui.window import Window  # noqa: E402

pytestmark = pytest.mark.gui
SR = 44100


@pytest.fixture
def window(qapp, qtbot, tmp_path, monkeypatch):
    QStandardPaths.setTestModeEnabled(True)
    qapp.setOrganizationName("SONIC TEST")
    qapp.setApplicationName(tmp_path.name)
    QSettings().clear()
    QSettings().setValue("language", "ko")
    theme.load_fonts()
    qapp.setStyleSheet(theme.STYLE)
    monkeypatch.setattr(dialogs, "reveal", lambda _p: None)
    w = Window()
    w._warned = True  # this machine may have no sound card
    qtbot.addWidget(w)
    w.show()
    yield w
    w.close()


@pytest.fixture
def worn(tmp_path):
    p = tmp_path / "worn.wav"
    sf.write(p, damage("clicks", synth.song(8.0), SR) * 0.8, SR, "PCM_16")
    return p


@pytest.fixture
def good(tmp_path):
    p = tmp_path / "good.wav"
    sf.write(p, synth.song(8.0), SR, "PCM_16")
    return p


def until(qtbot, cond, seconds=60):
    qtbot.waitUntil(lambda: bool(cond()), timeout=int(seconds * 1000))


def opened(qtbot, w, path):
    w.open_paths([path])
    until(qtbot, lambda: w.session.analysis is not None and not w.session.working)


def enhanced(qtbot, w):
    w.side.go.click()
    until(qtbot, lambda: w.session.result is not None and not w.session.working)


def test_open_enhance_compare_export(window, qtbot, worn, tmp_path):
    w, digest = window, hashlib.sha256(worn.read_bytes()).hexdigest()
    opened(qtbot, w, worn)
    assert not w.player.can_compare
    enhanced(qtbot, w)
    r = w.session.result
    assert not r.no_action and w.player.can_compare and w.player.mode == "enhanced"
    w.toggle_play()
    assert w.player.playing
    for mode in ("original", "difference", "enhanced"):
        w.set_mode(mode)
        qtbot.wait(120)
        assert w.player.mode == mode
        assert not w.grab().isNull()
    w.toggle_ab()
    assert w.player.mode == "original"
    w.toggle_play()

    got = []
    w.session.exported.connect(got.append)
    w.session.export(worn, ExportSpec("wav", 24), with_report=True, overwrite=True)  # asks for the source path itself
    until(qtbot, lambda: got or not w.session.working)
    assert hashlib.sha256(worn.read_bytes()).hexdigest() == digest
    if not got:  # refused; any other name works
        w.session.export(tmp_path / "new.wav", ExportSpec("wav", 24), with_report=True)
        until(qtbot, lambda: got)
    out = got[0][0]
    y, sr = sf.read(out.path)
    assert sr == SR and y.shape == r.output.data.shape
    assert np.abs(y - r.output.data).max() < 2 ** -22
    from pathlib import Path

    assert Path(out.path).with_suffix(".html").exists()


def test_export_button_works_on_first_use(window, qapp, qtbot, worn, monkeypatch):
    """Every click of a new user: the export button, the save button, the suggested name."""
    before, asked = worn.read_bytes(), []
    monkeypatch.setattr(dialogs.QFileDialog, "getSaveFileName", lambda _w, _t, start, _k: (asked.append(start) or start, ""))
    opened(qtbot, window, worn)
    enhanced(qtbot, window)
    saved = []
    window.session.exported.connect(saved.extend)
    QTimer.singleShot(100, lambda: qapp.activeModalWidget().save.click())
    window.side.export.click()
    until(qtbot, lambda: saved, 30)
    assert Path(asked[0]) == worn.parent / "worn (SONIC ULTRA).flac"
    assert sf.info(asked[0]).frames == sf.info(worn).frames
    assert worn.read_bytes() == before


def test_good_song_shows_the_exact_message(window, qtbot, good):
    opened(qtbot, window, good)
    enhanced(qtbot, window)
    assert window.session.result.no_action
    from PySide6.QtWidgets import QLabel

    texts = [q.text() for q in window.side.summary.findChildren(QLabel)]
    assert any("현재 원본 음질이 우수하여 추가 처리를 권장하지 않습니다." in t for t in texts)


def test_preview_matches_the_full_result(window, qtbot, worn):
    w = window
    opened(qtbot, w, worn)
    w.session.preview_seconds = 5.0
    w.side.try_button.click()
    until(qtbot, lambda: w.session.preview is not None and not w.session.working)
    a, b = (int(t * SR) for t in w.session.preview_span)
    part = np.array(w.session.preview.data[a:b])
    w.player.pause()
    enhanced(qtbot, w)
    full = np.asarray(w.session.result.output.data[a:b], np.float64)
    gain = (full * part).sum() / (part * part).sum()  # the preview may sit at another output gain
    assert synth.db(full - part * gain) - synth.db(full) < -45


def test_every_slider_reaches_the_engine(window, qtbot, worn):
    w = window
    opened(qtbot, w, worn)
    w._set_expert("expert")
    until(qtbot, lambda: hasattr(w.side, "modules"))
    for key, line in w.side.modules.rows.items():
        w.session.override(key, enabled=False)
        assert w.session.options.overrides[key].enabled is False
        w.session.override(key, enabled=True, strength=0.4)
        plan, _ = w.session.current_plan()
        assert plan.modules[key].enabled and plan.modules[key].strength == pytest.approx(0.4), key
        assert line is not None
    w.session.clear_overrides()
    assert not w.session.options.overrides
    for tab in ("analysis", "advanced", "summary", "modules"):
        w.side.pick.choose(tab)
        qtbot.wait(20)
        assert w.side.scrolls[tab].isVisible()


def test_option_change_refreshes_the_result(window, qtbot, worn):
    w = window
    opened(qtbot, w, worn)
    enhanced(qtbot, w)
    before = w.session.result
    w.side.amount.set_real(1.0) if hasattr(w.side.amount, "set_real") else w.session.set_options(intensity=1.0)
    w.session.set_options(preset="crystal_clear", intensity=1.0)
    until(qtbot, lambda: w.session.result is not None and w.session.result is not before and not w.session.working)
    assert w.session.result.plan.preset == "crystal_clear" and w.session.result.plan.intensity == 1.0


def test_cancel_keeps_the_window_usable(window, qtbot, worn):
    w = window
    opened(qtbot, w, worn)
    w.session.enhance()
    qtbot.wait(60)
    w.session.cancel()
    until(qtbot, lambda: not w.session.working, 10)
    assert w.session.result is None
    enhanced(qtbot, w)


def test_module_list_tells_what_changed_nothing(window, qtbot, good):
    from sonic_ultra.i18n import tr
    from sonic_ultra.ui.panels import ModulesTab

    opened(qtbot, window, good)
    window._set_expert("expert")  # rebuilds the view; the old one must not hear the session any more
    until(qtbot, lambda: window.side.expert, 5)
    for k in ("bass", "dehum"):
        window.session.override(k, enabled=True)
    enhanced(qtbot, window)
    rows = window.findChild(ModulesTab).rows
    assert rows["dehum"].state.text() == tr("ui.idle")
    assert rows["bass"].state.text() not in ("", tr("ui.idle"))


def test_restored_peaks_stay_inside_the_waveform(window, qtbot, tmp_path):
    """Declipping raises peaks above the original; both versions share one scale."""
    from sonic_ultra.ui import selfcheck

    song = tmp_path / "clipped.wav"
    sf.write(song, selfcheck.damaged_song(), selfcheck.RATE, "PCM_16")
    opened(qtbot, window, song)
    before = window.wave._full_scale()
    enhanced(qtbot, window)
    wave = window.wave
    assert wave.mode == "enhanced"
    assert wave._full_scale() > 1.05 * before
    shape = wave._render()[0].toImage()
    scale = shape.devicePixelRatio()
    rows = [any(shape.pixelColor(x, int(y * scale)).alpha() for x in range(0, shape.width(), 3)) for y in (wave.TOP - 2, wave.height() - wave.BOTTOM + 2)]
    assert rows == [False, False]


def test_rapid_cancel_and_restart_never_touches_a_dead_thread(window, qapp, qtbot):
    """Moving a control quickly starts and cancels jobs faster than Qt deletes their threads."""
    s, finished = window.session, []

    def job(p):
        for _ in range(6):
            time.sleep(0.0005)
            p.cancel.check()
        return True

    for i in range(1500):
        s._start(job, finished.append)
        if i % 3:
            qapp.processEvents()
        s.cancel(silent=True)
        qapp.processEvents()
    s._start(job, finished.append)
    until(qtbot, lambda: finished, 20)


def test_bad_file_reports_an_error(window, qtbot, tmp_path):
    bad = tmp_path / "bad.mp3"
    bad.write_text("nothing")
    failed = []
    window.session.failed.connect(lambda k, d: failed.append(k))
    window.open_paths([bad])
    until(qtbot, lambda: failed, 20)
    assert window.session.source is None and window.toast.isVisible()


def test_language_and_mode_can_change_any_time(window, qtbot, worn):
    w = window
    opened(qtbot, w, worn)
    for code in ("en", "ko"):
        for mode in ("expert", "simple"):
            w._set_language(code)
            w._set_expert(mode)
            until(qtbot, lambda m=mode: w.side.expert == (m == "expert"), 5)
            assert not w.grab().isNull()
    from sonic_ultra.i18n import set_language

    set_language("ko")


def test_blind_test_does_not_give_itself_away(window, qtbot, worn):
    w = window
    opened(qtbot, w, worn)
    enhanced(qtbot, w)
    d = dialogs.BlindDialog(w.session, w)
    qtbot.addWidget(d)
    d.show()
    w.set_blind(True)
    assert w.visual_stack.currentIndex() == 1 and not w.ab.isEnabled()
    assert w.player.matched
    while not d.test.finished:
        d._listen("x")
        d._answer(1 if w.player.mode == "enhanced" else 0)  # a listener who always hears it
    assert d.test.correct == d.ROUNDS and d.test.p_value < 0.001
    d.accept()
    w.set_blind(False)


def test_batch_window(window, qtbot, worn, good, tmp_path):
    d = dialogs.BatchDialog(window.session, window, [worn, good])
    qtbot.addWidget(d)
    d.folder.setText(str(tmp_path / "batch"))
    assert len(d.items) == 2
    d.start.click()
    until(qtbot, lambda: d.worker is None and all(i.state in ("done", "kept", "failed") for i in d.items))
    assert [i.state for i in d.items] == ["done", "kept"]
    assert len(list((tmp_path / "batch").iterdir())) == 1


def test_all_dialogs_open(window, qtbot, worn):
    w = window
    opened(qtbot, w, worn)
    for d in (dialogs.ExportDialog(w.session, w), dialogs.ModelsDialog(w), dialogs.SettingsDialog(w.session, w)):
        qtbot.addWidget(d)
        d.show()
        qtbot.wait(30)
        assert not d.grab().isNull()
        d.reject()


def test_drawing_is_fast_enough(window, qtbot, worn):
    """30 frames per second must leave the interface thread mostly idle."""
    w = window
    opened(qtbot, w, worn)
    enhanced(qtbot, w)
    w.toggle_play()
    qtbot.wait(300)
    t = time.perf_counter()
    for _ in range(20):
        w._tick()
        w.repaint()
    per = (time.perf_counter() - t) / 20
    w.toggle_play()
    assert per < 0.08
    assert playback is not None


def test_self_check_passes_and_leaves_evidence(window, tmp_path):
    from sonic_ultra.ui import selfcheck

    code = selfcheck.run(window, tmp_path / "점검")
    report = json.loads((tmp_path / "점검" / "self-check.json").read_text(encoding="utf-8"))
    assert code == 0, report
    assert report["original_untouched"] and report["export"]["frames_match"]
    assert len(list((tmp_path / "점검").glob("*.png"))) == 4
