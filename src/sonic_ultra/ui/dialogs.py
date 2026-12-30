"""Export, batch, blind test, AI models and settings."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QStackedLayout,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.job import Progress
from ..engine.abx import AbxTest, PreferenceTest
from ..engine.batch import BatchItem, BatchOptions, collect, run_batch
from ..i18n import LANGUAGES, language, tr
from ..io import INPUT_EXTENSIONS, ExportSpec
from ..io.encoder import BIT_DEPTHS, BITRATES, SAMPLE_RATES
from ..playback.player import output_devices
from . import theme as T
from .session import Session, Worker
from .visuals import gpu_wanted
from .widgets import Segments, button, label, row

SUFFIX = " (SONIC ULTRA)"


def audio_filter() -> str:
    return f"{tr('ui.audio_files')} ({' '.join('*' + e for e in sorted(INPUT_EXTENSIONS))})"


def reveal(path: str | Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))


class Dialog(QDialog):
    def __init__(self, parent: QWidget | None, title: str, width: int = 460) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(24, 22, 24, 20)
        self.box.setSpacing(14)
        self.box.addWidget(label(title, "head"))

    def fit(self) -> None:
        """Wrapped texts only get their full height when it is asked for."""
        self.box.activate()
        need = self.box.heightForWidth(self.width())
        if need > self.height():
            self.resize(self.width(), need)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.fit()


class FormatForm(QFormLayout):
    """Output format choices, shared by single and batch export."""

    def __init__(self, sr: int | None) -> None:
        super().__init__()
        self.setHorizontalSpacing(24)
        self.setVerticalSpacing(10)
        self.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.sr = sr
        saved = QSettings()
        self.fmt = Segments([(k, k.upper()) for k in ("wav", "flac", "mp3", "aac")], str(saved.value("export/format", "flac")))
        self.fmt.picked.connect(self._adapt)
        self.addRow(label(tr("export.format"), "dim"), self.fmt)
        self.quality = QComboBox()
        self.quality_name = label("", "dim")
        self.addRow(self.quality_name, self.quality)
        self.rate = QComboBox()
        self.rate.addItem(tr("export.keep_rate", sr=sr / 1000) if sr else tr("ab.original"), None)
        for r in SAMPLE_RATES:
            if r != sr:
                self.rate.addItem(f"{r / 1000:g} kHz", r)
        self.rate.currentIndexChanged.connect(self._note)
        self.addRow(label(tr("export.rate"), "dim"), self.rate)
        self.addRow(label(tr("export.dither"), "dim"), label(tr("export.dither_auto")))
        self.tags = QCheckBox(tr("export.tags"))
        self.tags.setChecked(True)
        self.addRow("", self.tags)
        self.note = label("", "faint", wrap=True)
        self.addRow("", self.note)
        self._adapt()

    def _adapt(self) -> None:
        f = self.fmt.value
        self.quality.clear()
        if f in BIT_DEPTHS:
            self.quality_name.setText(tr("export.depth"))
            for n in BIT_DEPTHS[f]:
                self.quality.addItem(tr("export.float") if n == 32 else tr("export.bits", n=n), n)
            self.quality.setCurrentIndex(self.quality.findData(24))
        else:
            self.quality_name.setText(tr("export.bitrate"))
            for n in sorted(BITRATES[f], reverse=True):
                self.quality.addItem(f"{n} kbps", n)
        self._note()

    def _note(self) -> None:
        lines = []
        if self.fmt.value in ("mp3", "aac"):
            lines.append(tr("export.lossy_note"))
        if self.sr and (self.rate.currentData() or 0) > self.sr:
            lines.append(tr("export.upsample_note"))
        self.note.setText("\n".join(lines))
        self.note.setVisible(bool(lines))

    def spec(self, ceiling: float) -> ExportSpec:
        f = self.fmt.value
        QSettings().setValue("export/format", f)
        s = ExportSpec(format=f, sample_rate=self.rate.currentData(), ceiling_dbtp=ceiling, copy_tags=self.tags.isChecked())
        if f in BIT_DEPTHS:
            s.bit_depth = self.quality.currentData()
        else:
            s.bitrate_kbps = self.quality.currentData()
        return s


class ExportDialog(Dialog):
    def __init__(self, session: Session, parent: QWidget | None) -> None:
        super().__init__(parent, tr("export.title"))
        self.session = session
        self.form = FormatForm(session.source.sr)
        self.box.addLayout(self.form)
        r = session.result
        self.stems = QCheckBox(tr("export.stems"))
        self.stems.setVisible(session.stems is not None)
        self.report = QCheckBox(tr("export.report"))
        self.report.setVisible(r is not None)
        self.form.addRow("", self.stems)
        self.form.addRow("", self.report)
        if r is None or r.no_action:
            self.box.addWidget(label(tr("export.same_as_source"), "warn", wrap=True))
        self.save = button(tr("ui.export"), self._save, primary=True)
        self.save.setDefault(True)
        self.box.addSpacing(6)
        self.box.addLayout(row(None, button(tr("ui.cancel"), self.reject), self.save))
        self.save.setFocus()

    def _save(self) -> None:
        info = self.session.info
        ext = {"aac": ".m4a"}.get(self.form.fmt.value, "." + self.form.fmt.value)
        last = str(QSettings().value("export/folder", "") or "")
        folder = Path(last) if last and Path(last).is_dir() else Path(info.path).parent
        start = folder / f"{Path(info.name).stem}{SUFFIX}{ext}"
        path = self.ask(str(start), f"{self.form.fmt.value.upper()} (*{ext})")
        if not path:
            return
        QSettings().setValue("export/folder", str(Path(path).parent))
        asked = Path(path).suffix.lower() == ext  # the system dialog confirmed replacing exactly this file
        self.session.export(path, self.form.spec(self.session.options.ceiling_dbtp), self.stems.isChecked(),
                            self.report.isChecked(), overwrite=asked)  # fmt: skip
        self.accept()

    def ask(self, start: str, kinds: str) -> str:
        """Where to save, from the system's own dialog; empty when cancelled."""
        return QFileDialog.getSaveFileName(self, tr("export.title"), start, kinds)[0]


class BatchDialog(Dialog):
    touched = Signal(int)

    def __init__(self, session: Session, parent: QWidget | None, paths: list[Path] | None = None) -> None:
        super().__init__(parent, tr("ui.batch"), 1020)
        self.setMinimumHeight(600)
        self.setAcceptDrops(True)
        self.session = session
        self.items: list[BatchItem] = []
        self.worker: Worker | None = None
        o = session.options
        info = f"{tr('ui.preset')}: {tr('preset.' + o.preset)} · {tr('ui.intensity')} {o.intensity * 100:.0f}%"
        self.box.addWidget(label(info, "dim"))

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("batch.file"), tr("batch.state"), tr("batch.result")])
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        head.setFixedHeight(36)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setColumnWidth(1, 150)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.empty = label(tr("batch.empty"), "dim")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        host = QWidget()
        self.stack = QStackedLayout(host)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.table)
        left = QVBoxLayout()
        left.setSpacing(12)
        left.addWidget(host, 1)
        self.add_file = button(tr("batch.add"), self._pick_files)
        self.add_dir = button(tr("batch.add_folder"), self._pick_folder)
        self.wipe = button(tr("batch.clear"), self._clear, flat=True)
        self.summary = label("", "dim")
        left.addLayout(row(self.add_file, self.add_dir, self.wipe, None, self.summary))

        self.form = FormatForm(None)
        self.folder = QLineEdit(str(QSettings().value("batch/folder", "") or Path.home() / "Music" / "SONIC ULTRA"))
        self.choose = button(tr("batch.choose"), self._pick_output)
        self.form.insertRow(0, label(tr("batch.folder"), "dim"), row(self.folder, self.choose))
        self.reports = QCheckBox(tr("batch.reports"))
        self.copy = QCheckBox(tr("batch.copy"))
        self.form.addRow("", self.reports)
        self.form.addRow("", self.copy)
        side = QWidget()
        side.setFixedWidth(400)
        side.setLayout(self.form)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.box.addLayout(row(left, side, spacing=28), 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFixedHeight(6)
        self.bar.setTextVisible(False)
        self.bar.hide()
        self.box.addWidget(self.bar)
        self.start = button(tr("ui.start"), self._start, primary=True)
        self.stop = button(tr("ui.cancel"), self._cancel)
        self.box.addLayout(row(None, self.stop, self.start))
        self.touched.connect(self._progress)
        self.add(paths or [])

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls() and self.worker is None:
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        self.add([Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()])

    def add(self, paths: list[Path]) -> None:
        known = {i.path for i in self.items}
        for p in collect(paths):
            if p not in known:
                self.items.append(BatchItem(p))
                n = self.table.rowCount()
                self.table.insertRow(n)
                for c in range(3):
                    self.table.setItem(n, c, QTableWidgetItem())
                self._show(n)
        self._refresh()

    def _pick_files(self) -> None:
        got, _ = QFileDialog.getOpenFileNames(self, tr("batch.add"), "", audio_filter())
        self.add([Path(p) for p in got])

    def _pick_folder(self) -> None:
        got = QFileDialog.getExistingDirectory(self, tr("batch.add_folder"))
        if got:
            self.add([Path(got)])

    def _pick_output(self) -> None:
        got = QFileDialog.getExistingDirectory(self, tr("batch.folder"), self.folder.text())
        if got:
            self.folder.setText(got)

    def _clear(self) -> None:
        self.items = []
        self.table.setRowCount(0)
        self._refresh()

    def _refresh(self) -> None:
        busy = self.worker is not None
        self.stack.setCurrentIndex(1 if self.items else 0)
        for w in (self.add_file, self.add_dir, self.choose, self.folder, self.reports, self.copy):
            w.setEnabled(not busy)
        self.wipe.setEnabled(bool(self.items) and not busy)
        self.start.setEnabled(any(i.state == "waiting" for i in self.items) and not busy)
        self.stop.setVisible(busy)
        self.bar.setVisible(busy)
        done = {k: sum(i.state == k for i in self.items) for k in ("done", "kept", "failed")}
        self.summary.setText(tr("batch.summary", **done) if any(done.values()) else "")

    def _show(self, n: int) -> None:
        i = self.items[n]
        name, state, result = (self.table.item(n, c) for c in range(3))
        name.setText(i.path.name)
        name.setToolTip(str(i.path))
        running = i.state == "running"
        state.setText(f"{i.progress * 100:.0f}%" if running else tr(f"batch.{i.state}"))
        state.setForeground(T.color({"failed": T.WARN, "running": T.TEXT, "done": T.TEXT}.get(i.state, T.DIM)))
        text = ""
        if running and i.stage:
            text = tr(i.stage)
        elif i.state == "failed":
            text = tr(i.error)
            result.setToolTip(i.detail)
        elif i.state == "done" and i.loudness:
            text = tr("batch.modules", n=len(i.modules), before=i.loudness[0], after=i.loudness[1])
        result.setText(text)
        result.setForeground(T.color(T.DIM))

    def _start(self) -> None:
        folder = Path(self.folder.text()).expanduser()
        QSettings().setValue("batch/folder", str(folder))
        o = self.session.options
        opt = BatchOptions(folder, o, self.form.spec(o.ceiling_dbtp), SUFFIX, self.reports.isChecked(), self.copy.isChecked())
        items = self.items

        def job(p: Progress) -> None:
            last = [0.0, ""]

            def tell(item: BatchItem) -> None:
                now = time.monotonic()
                if item.state != last[1] or now - last[0] > 0.05:
                    last[:] = now, item.state
                    self.touched.emit(items.index(item))

            run_batch(items, opt, tell, p.cancel)

        w = Worker(job, [], self)
        w.finished.connect(self._finished)
        self.worker = w
        self._refresh()
        w.start()

    def _progress(self, n: int) -> None:
        if n < len(self.items):
            self.bar.setValue(round((n + self.items[n].progress) / len(self.items) * 1000))
            self._show(n)

    def _cancel(self) -> None:
        if self.worker is not None:
            self.worker.token.cancel()

    def _finished(self) -> None:
        self.worker = None
        for n in range(len(self.items)):
            self._show(n)
        self._refresh()

    def reject(self) -> None:
        if self.worker is not None:
            self.worker.token.cancel()
            self.worker.wait(15000)
        super().reject()


class BlindDialog(Dialog):
    """ABX and preference test at matched loudness."""

    ROUNDS = 12

    def __init__(self, session: Session, parent: QWidget | None) -> None:
        super().__init__(parent, tr("abx.title"), 560)
        self.player = session.player
        self._before = (self.player.mode, self.player.matched, self.player.loop, self.player.difference_boost_db)
        self.player.matched = True
        if self.player.loop is None:
            span = session.best_passage(12.0)
            sr = session.source.sr
            self.player.loop = (int(span[0] * sr), int(span[1] * sr))
        self.kind = Segments([("abx", tr("abx.kind_abx")), ("pref", tr("abx.kind_pref"))], "abx")
        self.kind.picked.connect(lambda _: self._restart())
        self.box.addWidget(self.kind)
        self.intro = label("", wrap=True)
        self.box.addWidget(self.intro)
        self.round = label("", "title")
        self.box.addWidget(self.round)
        self.listen = Segments([("a", "A"), ("b", "B"), ("x", "X")], "a", height=48)
        self.listen.picked.connect(self._listen)
        self.box.addWidget(self.listen)
        self.answers = [button("", lambda i=i: self._answer(i)) for i in range(3)]
        for b in self.answers:
            b.setMinimumHeight(42)
        self.box.addLayout(row(*self.answers))
        self.result = label("", wrap=True)
        self.result.setMinimumHeight(64)
        self.box.addWidget(self.result)
        self.again = button(tr("abx.again"), self._restart)
        self.box.addLayout(row(label(tr("abx.hidden"), "faint"), None, self.again, button(tr("ui.close"), self.accept)))
        self._restart()
        self.listen.setFocus()

    def _restart(self) -> None:
        self.abx = self.kind.value == "abx"
        self.test = AbxTest(self.ROUNDS) if self.abx else PreferenceTest(self.ROUNDS)
        self.intro.setText(tr("abx.intro_abx" if self.abx else "abx.intro_pref"))
        items = [("a", "A"), ("b", "B"), ("x", "X")] if self.abx else [("a", tr("abx.first")), ("b", tr("abx.second"))]
        self.listen.items = items
        self.listen.value = "a"
        self.listen.thumb = 0.0
        self.listen.updateGeometry()
        names = ("abx.x_is_a", "abx.x_is_b", "") if self.abx else ("abx.prefer_first", "abx.prefer_second", "abx.no_pref")
        for b, n in zip(self.answers, names, strict=True):
            b.setText(tr(n) if n else "")
            b.setVisible(bool(n))
        self.result.setText("")
        self._next()

    def _next(self) -> None:
        done = self.test.finished
        for b in self.answers:
            b.setEnabled(not done)
        self.again.setVisible(done)
        if done:
            self._conclude()
            return
        self._hidden = self.test.next_trial().x_is_enhanced if self.abx else self.test.next_round()
        self.round.setText(tr("abx.round", n=self.test.done + 1, total=self.ROUNDS))
        self.listen.value = ""
        self.listen.set_value("a")
        self._listen("a")
        self.player.play()

    def _listen(self, key: str) -> None:
        if self.abx:
            enhanced = {"a": False, "b": True, "x": self._hidden}[key]
        else:
            enhanced = self._hidden if key == "a" else not self._hidden
        self.player.mode = "enhanced" if enhanced else "original"
        self.player.play()

    def _answer(self, i: int) -> None:
        if self.abx:
            self.test.answer(i == 1)
        else:
            self.test.vote((True, False, None)[i])
        self._next()

    def _conclude(self) -> None:
        t = self.test
        p = t.p_value * 100
        if self.abx:
            text = tr("abx.result_abx", total=t.done, correct=t.correct, p=p)
            verdict = "abx.heard" if t.p_value < 0.05 else "abx.not_heard"
        else:
            none = t.done - t.enhanced_wins - t.original_wins
            text = tr("abx.result_pref", enhanced=t.enhanced_wins, original=t.original_wins, none=none, p=p)
            sure = t.p_value < 0.05
            verdict = "abx.pref_none" if not sure else "abx.pref_enhanced" if t.enhanced_wins > t.original_wins else "abx.pref_original"
        self.result.setText(f"{text}\n{tr(verdict)}")

    def done(self, code: int) -> None:
        self.player.pause()
        mode, matched, loop, boost = self._before
        self.player.mode, self.player.matched, self.player.loop, self.player.difference_boost_db = mode, matched, loop, boost
        super().done(code)


class ModelsDialog(Dialog):
    changed = Signal()

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent, tr("ui.models"), 600)
        self.worker: Worker | None = None
        self.box.addWidget(label(tr("models.intro"), "dim", wrap=True))
        self.list = QVBoxLayout()
        self.list.setSpacing(18)
        self.box.addLayout(self.list)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFixedHeight(6)
        self.bar.hide()
        self.message = label("", "warn", wrap=True)
        self.message.hide()
        self.box.addWidget(self.bar)
        self.box.addWidget(self.message)
        self.box.addLayout(row(None, button(tr("ui.close"), self.accept)))
        self._fill()

    def _fill(self) -> None:
        from ..ai import runtime
        from .widgets import clear

        clear(self.list)
        for m in runtime.MODELS.values():
            st = runtime.status(m)
            col = QVBoxLayout()
            col.setSpacing(5)
            state = label(tr(f"model.status.{st}"), "dim")
            col.addLayout(row(label(m.key, "title"), None, state))
            col.addWidget(label(tr(m.notes), wrap=True))
            col.addWidget(label(tr("models.license", license=m.license), "faint", wrap=True))
            link = button(m.source, lambda u=m.source: QDesktopServices.openUrl(QUrl(u)), flat=True)
            link.setStyleSheet("padding: 4px 0;")
            link.setMinimumHeight(28)
            if st == "install":
                hint = label(runtime.install_hint(m), "dim", wrap=True)
                hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                col.addWidget(hint)
                col.addLayout(row(link, None))
            else:
                devs = ", ".join(d.name for d in runtime.devices(m.backend))
                col.addWidget(label(tr("models.device", name=devs), "dim", wrap=True))
                get = button(tr("models.download"), lambda c=m: self._download(c))
                get.setVisible(st == "download")
                get.setEnabled(self.worker is None)
                col.addLayout(row(link, None, get))
            self.list.addLayout(col)
        self.fit()

    def _download(self, card) -> None:
        from ..ai import runtime

        w = Worker(lambda p: runtime.download(card, p), [], self)
        w.progressed.connect(lambda f, _: self.bar.setValue(round(f * 1000)))
        w.failed.connect(self._failed)
        w.finished.connect(self._finished)
        self.worker = w
        self.message.hide()
        self.bar.setValue(0)
        self.bar.show()
        self._fill()
        w.start()

    def _failed(self, key: str, detail: str) -> None:
        self.message.setText(f"{tr(key)}\n{detail}")
        self.message.show()

    def _finished(self) -> None:
        self.worker = None
        self.bar.hide()
        self._fill()
        self.changed.emit()

    def done(self, code: int) -> None:
        if self.worker is not None:
            self.worker.token.cancel()
            self.worker.wait(20000)
        super().done(code)


class SettingsDialog(Dialog):
    language_changed = Signal(str)

    def __init__(self, session: Session, parent: QWidget | None) -> None:
        super().__init__(parent, tr("ui.settings"))
        form = QFormLayout()
        form.setHorizontalSpacing(24)
        form.setVerticalSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.lang = QComboBox()
        for k, n in LANGUAGES.items():
            self.lang.addItem(n, k)
        self.lang.setCurrentIndex(self.lang.findData(language()))
        self.lang.currentIndexChanged.connect(lambda _: self._language())
        form.addRow(label(tr("settings.language"), "dim"), self.lang)
        self.out = QComboBox()
        self.out.addItem(tr("settings.output_default"), None)
        for i, n in output_devices():
            self.out.addItem(n, i)
        self.out.setCurrentIndex(max(0, self.out.findData(session.player.device)))
        self.out.currentIndexChanged.connect(lambda _: self._device(session))
        form.addRow(label(tr("settings.output"), "dim"), self.out)
        self.gpu = QCheckBox(tr("settings.gpu"))
        self.gpu.setChecked(gpu_wanted())
        self.gpu.toggled.connect(lambda on: QSettings().setValue("gpu", on))
        form.addRow("", self.gpu)
        form.addRow("", label(tr("settings.gpu_note"), "faint", wrap=True))
        self.box.addLayout(form)
        self.box.addWidget(label(tr("settings.privacy"), "dim", wrap=True))
        self.box.addLayout(row(button(tr("settings.licenses"), self._licenses, flat=True), None, button(tr("ui.close"), self.accept, primary=True)))

    def _language(self) -> None:
        code = self.lang.currentData()
        self.accept()
        self.language_changed.emit(code)

    def _device(self, session: Session) -> None:
        playing = session.player.playing
        session.player.stop()
        session.player.device = self.out.currentData()
        QSettings().setValue("output", self.out.currentText() if self.out.currentIndex() else "")
        if playing:
            session.player.play()

    def _licenses(self) -> None:
        d = Dialog(self, tr("settings.licenses"), 680)
        d.setMinimumHeight(520)
        text = QPlainTextEdit(Path(T.ASSETS, "THIRD_PARTY.txt").read_text("utf-8"))
        text.setReadOnly(True)
        text.setStyleSheet(f"background: {T.BG}; border: 1px solid {T.LINE}; border-radius: 10px; padding: 10px;")
        d.box.addWidget(text, 1)
        d.exec()
