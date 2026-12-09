"""Window: drop files -> broom button -> progress -> result bar -> Export. Light matte glass style."""
from __future__ import annotations

import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QThread, Signal, QStandardPaths, QUrl, QRectF
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from . import engine, __version__

ASSETS = Path(__file__).resolve().parent.parent / "assets"
INK, MUTED = "#111111", "#555555"
GREEN, AMBER, RED = "#2e7d4f", "#d9a21b", "#c9524f"
BTN = 72

STYLE = f"""
QWidget {{ font-size: 13px; color: {INK}; }}
QLabel {{ background: transparent; }}
QFrame#drop {{ border: 1.5px dashed rgba(0,0,0,0.30); border-radius: 12px; background: rgba(255,255,255,0.35); }}
QFrame#drop[hover="true"] {{ border-color: {INK}; background: rgba(255,255,255,0.65); }}
QLabel#dropText {{ color: #444444; }}
QLabel#cap {{ font-size: 11px; font-weight: 600; letter-spacing: 2px; }}
QLabel#mono {{ font-family: Menlo, Consolas, monospace; font-size: 12px; }}
QFrame#hair {{ background: rgba(0,0,0,0.18); max-height: 1px; min-height: 1px; border: none; }}
QFrame#pill {{ background: rgba(0,0,0,0.065); border-radius: 10px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ width: 6px; background: transparent; }}
QScrollBar::handle:vertical {{ background: rgba(0,0,0,0.25); border-radius: 3px; min-height: 24px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QPushButton#link {{ border: none; background: transparent; color: {INK}; padding: 2px 6px; text-decoration: underline; }}
QPushButton#clean {{ background: {INK}; border: none; border-radius: 20px; }}
QPushButton#clean:hover {{ background: #2b2b2b; }}
QPushButton#clean:disabled {{ background: rgba(0,0,0,0.28); }}
QPushButton#export {{ background: rgba(0,0,0,0.09); color: {INK}; border: none; border-radius: 8px; font-weight: 600; }}
QPushButton#export:hover {{ background: rgba(0,0,0,0.15); }}
QProgressBar {{ border: none; border-radius: 2px; background: rgba(0,0,0,0.12); max-height: 4px; min-height: 4px; }}
QProgressBar::chunk {{ border-radius: 2px; background: {INK}; }}
"""


def make_label(text="", obj="", wrap=False):
    lab = QLabel(text)
    if obj:
        lab.setObjectName(obj)
    lab.setWordWrap(wrap)
    return lab


def hair():
    f = QFrame()
    f.setObjectName("hair")
    return f


class DropZone(QFrame):
    dropped = Signal(list)
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        self.setFixedHeight(76)
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        t = make_label("Drop files or folders here\nor click to choose", "dropText")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)

    def _hover(self, on):
        self.setProperty("hover", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        self.dropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def mousePressEvent(self, e):
        self.clicked.emit()


class FileRow(QFrame):
    """Grey pill: file name, status mark on the right, notes underneath."""
    MARK = {engine.OK: ("✓", GREEN), engine.WARN: ("⚠", "#8a5a00"),
            engine.SKIP: ("✕", RED), engine.ERROR: ("✕", RED)}

    def __init__(self, rel: str):
        super().__init__()
        self.setObjectName("pill")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(2)
        top = QHBoxLayout()
        self.name = make_label(rel, wrap=True)
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.mark = make_label("")
        top.addWidget(self.name, 1)
        top.addWidget(self.mark)
        lay.addLayout(top)
        self.note = make_label("", wrap=True)
        self.note.setStyleSheet(f"font-size: 11px; color: {MUTED};")
        self.note.hide()
        lay.addWidget(self.note)

    def reset(self):
        self.mark.setText("")
        self.note.hide()
        self.setToolTip("")

    def show_result(self, res: engine.Result):
        glyph, color = self.MARK[res.status]
        self.mark.setText(glyph)
        self.mark.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {color};")
        lines = ([res.message] + [f"· {n}" for n in res.notes]) if res.status != engine.OK else []
        if lines:
            self.note.setText("\n".join(lines))
            self.note.show()
        self.setToolTip("\n".join([res.message] + res.notes))


class ResultBar(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(8)
        self.counts = (0, 0, 0)

    def set_counts(self, ok, warn, bad):
        self.counts = (ok, warn, bad)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        total = sum(self.counts)
        w, h = self.width(), self.height()
        p.setPen(Qt.NoPen)
        if total == 0:
            p.setBrush(QColor(0, 0, 0, 30))
            p.drawRoundedRect(QRectF(0, 0, w, h), 4, 4)
            return
        parts = [(c, QColor(col)) for c, col in zip(self.counts, (GREEN, AMBER, RED)) if c]
        gap = 2
        usable = w - gap * (len(parts) - 1)
        x = 0.0
        for c, col in parts:
            sw = usable * c / total
            p.setBrush(col)
            p.drawRoundedRect(QRectF(x, 0, sw, h), 3, 3)
            x += sw + gap


class Worker(QThread):
    progress = Signal(int)
    item_done = Signal(int, object)

    def __init__(self, items, out_root):
        super().__init__()
        self.items, self.out_root = items, out_root

    def run(self):
        total = len(self.items)
        for i, (src, rel) in enumerate(self.items):
            self.item_done.emit(i, engine.clean_one(src, rel, self.out_root))
            self.progress.emit(int((i + 1) * 100 / total))


class Main(QWidget):
    def __init__(self, glass: bool = False):
        super().__init__()
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("QWidget#root { background: %s; }" % ("rgba(247,248,250,0.55)" if glass else "#f4f5f7"))
        self.setWindowTitle(f"SergeoCleanFiles {__version__}")
        self.resize(420, 760)
        self.setMinimumSize(380, 640)
        self.items: list[tuple[Path, str]] = []
        self.rows: list[FileRow] = []
        self.results: list[engine.Result | None] = []
        self.stage: Path | None = None
        self.worker: Worker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(0)

        head = QHBoxLayout()
        head.addWidget(make_label("SERGEOCLEANFILES", "cap"))
        head.addStretch()
        head.addWidget(make_label(f"v{__version__}", "mono"))
        root.addLayout(head)
        root.addSpacing(12)

        self.drop = DropZone()
        self.drop.dropped.connect(self.add_paths)
        self.drop.clicked.connect(self.pick_files)
        root.addWidget(self.drop)
        root.addSpacing(14)

        fh = QHBoxLayout()
        fh.addWidget(make_label("FILES", "cap"))
        fh.addStretch()
        self.count = make_label("0 items", "mono")
        fh.addWidget(self.count)
        root.addLayout(fh)
        root.addSpacing(8)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        self.rows_lay = QVBoxLayout(holder)
        self.rows_lay.setContentsMargins(0, 0, 0, 0)
        self.rows_lay.setSpacing(6)
        self.rows_lay.addStretch()
        self.scroll.setWidget(holder)
        root.addWidget(self.scroll, 1)

        bar = QHBoxLayout()
        for text, fn in (("Add files", self.pick_files), ("Add folder", self.pick_folder), ("Clear", self.clear)):
            b = QPushButton(text)
            b.setObjectName("link")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch()
        root.addLayout(bar)
        root.addSpacing(6)
        root.addWidget(hair())
        root.addSpacing(14)

        mid = QHBoxLayout()
        mid.setSpacing(16)
        self.clean_btn = QPushButton()
        self.clean_btn.setObjectName("clean")
        self.clean_btn.setIcon(QIcon(str(ASSETS / "broom.png")))
        self.clean_btn.setIconSize(QSize(40, 40))
        self.clean_btn.setFixedSize(BTN, BTN)
        self.clean_btn.setCursor(Qt.PointingHandCursor)
        self.clean_btn.setToolTip("Clean personal data")
        self.clean_btn.clicked.connect(self.start)
        mid.addWidget(self.clean_btn)
        pcol = QVBoxLayout()
        ph = QHBoxLayout()
        ph.addWidget(make_label("PROGRESS", "cap"))
        ph.addStretch()
        self.pct = make_label("0%", "mono")
        ph.addWidget(self.pct)
        pcol.addLayout(ph)
        pcol.addSpacing(10)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        pcol.addWidget(self.progress)
        mid.addLayout(pcol, 1)
        root.addLayout(mid)
        root.addSpacing(14)
        root.addWidget(hair())
        root.addSpacing(14)

        rh = QHBoxLayout()
        rh.addWidget(make_label("RESULT", "cap"))
        rh.addStretch()
        self.total = make_label("", "mono")
        rh.addWidget(self.total)
        root.addLayout(rh)
        root.addSpacing(10)
        self.seg = ResultBar()
        root.addWidget(self.seg)
        root.addSpacing(8)
        self.legend = make_label("")
        self.legend.setStyleSheet("font-size: 11px; color: #444444;")
        root.addWidget(self.legend)
        root.addSpacing(14)

        self.export_btn = QPushButton("Export")
        self.export_btn.setObjectName("export")
        self.export_btn.setFixedSize(BTN, 32)
        self.export_btn.setCursor(Qt.PointingHandCursor)
        self.export_btn.clicked.connect(self.export)
        root.addWidget(self.export_btn, 0, Qt.AlignHCenter)
        self.export_btn.hide()

        self._legend(0, 0, 0)
        self.refresh()

    def _legend(self, ok, warn, bad):
        def item(col, label, n):
            return f"<span style='color:{col}'>■</span>&nbsp;{label} {n}"
        self.legend.setText("&nbsp;&nbsp;&nbsp;".join(
            [item(GREEN, "Cleaned", ok), item(AMBER, "Notes", warn), item(RED, "Skipped", bad)]))

    # ---- list management
    def add_paths(self, paths):
        if self.worker and self.worker.isRunning():
            return
        self._reset_run()
        known = {s for s, _ in self.items}
        used = {r.lower() for _, r in self.items}
        for src, rel in engine.collect(paths):
            if src in known:
                continue
            base, n = rel, 2
            while rel.lower() in used:
                q = Path(base)
                rel = str(q.with_name(f"{q.stem} ({n}){q.suffix}"))
                n += 1
            used.add(rel.lower())
            self.items.append((src, rel))
            row = FileRow(rel)
            self.rows.append(row)
            self.rows_lay.insertWidget(self.rows_lay.count() - 1, row)
        self.refresh()

    def pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Choose files")
        if files:
            self.add_paths(files)

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Choose folder")
        if d:
            self.add_paths([d])

    def clear(self):
        if self.worker and self.worker.isRunning():
            return
        self._reset_run()
        for r in self.rows:
            r.setParent(None)
            r.deleteLater()
        self.rows.clear()
        self.items.clear()
        self.refresh()

    def _reset_run(self):
        if self.stage:
            shutil.rmtree(self.stage, ignore_errors=True)
            self.stage = None
        self.results = []
        self.progress.setValue(0)
        self.pct.setText("0%")
        self.total.setText("")
        self.seg.set_counts(0, 0, 0)
        self._legend(0, 0, 0)
        self.export_btn.hide()
        for r in self.rows:
            r.reset()

    def refresh(self):
        n = len(self.items)
        self.count.setText(f"{n} item{'s' if n != 1 else ''}")
        self.clean_btn.setEnabled(bool(self.items) and not (self.worker and self.worker.isRunning()))

    # ---- cleaning
    def start(self):
        self._reset_run()
        self.stage = Path(tempfile.mkdtemp(prefix="cleandata_"))
        self.results = [None] * len(self.items)
        self.clean_btn.setEnabled(False)
        self.worker = Worker(list(self.items), self.stage)
        self.worker.progress.connect(self.on_progress)
        self.worker.item_done.connect(self.on_item)
        self.worker.finished.connect(self.on_finished)
        self.worker.start()

    def on_progress(self, v):
        self.progress.setValue(v)
        self.pct.setText(f"{v}%")

    def on_item(self, i, res):
        self.results[i] = res
        self.rows[i].show_result(res)

    def on_finished(self):
        rs = [r for r in self.results if r]
        ok = sum(r.status == engine.OK for r in rs)
        warn = sum(r.status == engine.WARN for r in rs)
        bad = sum(r.status in (engine.SKIP, engine.ERROR) for r in rs)
        self.seg.set_counts(ok, warn, bad)
        self._legend(ok, warn, bad)
        self.total.setText(f"{len(rs)} files")
        self.on_progress(100)
        self.export_btn.setVisible(ok + warn > 0)
        self.refresh()

    # ---- export
    def export(self):
        if not self.stage:
            return
        start = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        d = QFileDialog.getExistingDirectory(self, "Export cleaned files to…", start)
        if not d:
            return
        dest = Path(d) / f"Cleaned {datetime.now():%Y-%m-%d %H-%M-%S}"
        n = 0
        for r in self.results:
            if r and r.out and r.out.exists():
                t = dest / r.rel
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(r.out, t)
                n += 1
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(dest)))
        QMessageBox.information(self, "Done", f"{n} cleaned file(s) exported to:\n{dest}\n\nOriginals were not changed.")

    def closeEvent(self, e):
        if self.stage:
            shutil.rmtree(self.stage, ignore_errors=True)
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SergeoCleanFiles")
    app.setWindowIcon(QIcon(str(ASSETS / "icon.png")))
    app.setStyleSheet(STYLE)
    glass = sys.platform == "darwin"
    w = Main(glass=glass)
    if glass:
        w.setAttribute(Qt.WA_TranslucentBackground, True)
    w.show()
    if glass:
        from .mac_effects import apply_vibrancy
        if not apply_vibrancy(w):  # fall back to a plain light window
            w.setAttribute(Qt.WA_TranslucentBackground, False)
            w.setStyleSheet("QWidget#root { background: #f4f5f7; }")
    sys.exit(app.exec())
