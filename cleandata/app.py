"""Window: drop files -> [Clean personal data] -> progress 0..100% -> [Export]."""
from __future__ import annotations

import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QThread, Signal, QStandardPaths, QUrl
from PySide6.QtGui import QDesktopServices, QColor, QIcon
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from . import engine, __version__

STYLE = """
QWidget { font-size: 13px; color: #1d2433; }
QWidget#root { background: #f5f6f8; }
QFrame#drop { border: 2px dashed #9aa5b8; border-radius: 16px; background: #ffffff; }
QFrame#drop[hover="true"] { border-color: #2f6fed; background: #eef3ff; }
QLabel#dropText { color: #5b667a; font-size: 15px; }
QListWidget { border: 1px solid #dde1e9; border-radius: 10px; background: #ffffff; padding: 4px; }
QPushButton#clean { background: #111111; border: none; border-radius: 22px; }
QPushButton#clean:hover { background: #2b2b2b; }
QPushButton#clean:disabled { background: #b9b9b9; }
QPushButton#export { background: #1f9d63; color: white; border: none; border-radius: 8px;
                     font-size: 14px; font-weight: 600; }
QPushButton#export:hover { background: #198553; }
QPushButton#link { border: none; background: transparent; color: #2f6fed; padding: 2px 6px; }
QPushButton#link:hover { text-decoration: underline; }
QProgressBar { border: none; border-radius: 6px; background: #e1e5ee; height: 12px; text-align: center; font-size: 10px; }
QProgressBar::chunk { border-radius: 6px; background: #2f6fed; }
"""
BTN_W = 100
ASSETS = Path(__file__).resolve().parent.parent / "assets"


class DropZone(QFrame):
    dropped = Signal(list)
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        self.setMinimumHeight(110)
        self.setCursor(Qt.PointingHandCursor)
        lay = QVBoxLayout(self)
        t = QLabel("Drop files or folders here\nor click to choose")
        t.setObjectName("dropText")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)

    def _hover(self, on: bool):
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
    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle(f"SergeoCleanFiles {__version__}")
        self.resize(560, 760)
        self.items: list[tuple[Path, str]] = []
        self.results: list[engine.Result | None] = []
        self.stage: Path | None = None
        self.worker: Worker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(12)

        self.drop = DropZone()
        self.drop.dropped.connect(self.add_paths)
        self.drop.clicked.connect(self.pick_files)
        root.addWidget(self.drop)

        bar = QHBoxLayout()
        for text, fn in (("Add files…", self.pick_files), ("Add folder…", self.pick_folder), ("Clear list", self.clear)):
            b = QPushButton(text)
            b.setObjectName("link")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch()
        root.addLayout(bar)

        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setSpacing(2)
        root.addWidget(self.list, 1)

        self.clean_btn = QPushButton()
        self.clean_btn.setIcon(QIcon(str(ASSETS / "broom.png")))
        self.clean_btn.setIconSize(QSize(58, 58))
        self.clean_btn.setToolTip("Clean personal data")
        self.clean_btn.setObjectName("clean")
        self.clean_btn.setFixedSize(BTN_W, BTN_W)
        self.clean_btn.setCursor(Qt.PointingHandCursor)
        self.clean_btn.clicked.connect(self.start)
        root.addWidget(self.clean_btn, 0, Qt.AlignHCenter)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setFormat("%p%")
        root.addSpacing(18)
        root.addWidget(self.progress)

        self.summary = QLabel("")
        self.summary.setAlignment(Qt.AlignCenter)
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)

        self.export_btn = QPushButton("Export")
        self.export_btn.setObjectName("export")
        self.export_btn.setFixedSize(BTN_W, 40)
        self.export_btn.setCursor(Qt.PointingHandCursor)
        self.export_btn.clicked.connect(self.export)
        self.export_btn.hide()
        root.addWidget(self.export_btn, 0, Qt.AlignHCenter)

        self.refresh()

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
            self.list.addItem(QListWidgetItem(f"•  {rel}"))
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
        self.items.clear()
        self.list.clear()
        self.refresh()

    def _reset_run(self):
        if self.stage:
            shutil.rmtree(self.stage, ignore_errors=True)
            self.stage = None
        self.results = []
        self.progress.setValue(0)
        self.summary.setText("")
        self.export_btn.hide()
        for i, (_, rel) in enumerate(self.items):
            it = self.list.item(i)
            if it:
                it.setText(f"•  {rel}")
                it.setForeground(QColor("#1d2433"))
                it.setToolTip("")

    def refresh(self):
        self.clean_btn.setEnabled(bool(self.items) and not (self.worker and self.worker.isRunning()))

    # ---- cleaning
    def start(self):
        self._reset_run()
        self.stage = Path(tempfile.mkdtemp(prefix="cleandata_"))
        self.results = [None] * len(self.items)
        self.clean_btn.setEnabled(False)
        self.worker = Worker(list(self.items), self.stage)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.item_done.connect(self.on_item)
        self.worker.finished.connect(self.on_finished)
        self.worker.start()

    def on_item(self, i: int, res: engine.Result):
        self.results[i] = res
        icon, color = {engine.OK: ("✓", "#1a7f4b"), engine.WARN: ("⚠", "#b36b00"),
                       engine.SKIP: ("✕", "#c0392b"), engine.ERROR: ("✕", "#c0392b")}[res.status]
        text = f"{icon}  {res.rel} - {res.message}"
        if res.notes:
            text += "\n" + "\n".join(f"      · {n}" for n in res.notes)
        it = self.list.item(i)
        it.setText(text)
        it.setForeground(QColor(color))
        it.setToolTip(text)

    def on_finished(self):
        rs = [r for r in self.results if r]
        ok = sum(r.status == engine.OK for r in rs)
        warn = sum(r.status == engine.WARN for r in rs)
        bad = sum(r.status in (engine.SKIP, engine.ERROR) for r in rs)
        parts = [f"Cleaned: {ok}"]
        if warn:
            parts.append(f"with notes: {warn}")
        if bad:
            parts.append(f"NOT cleaned (will not be exported): {bad}")
        self.summary.setText("   ·   ".join(parts))
        self.progress.setValue(100)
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
    w = Main()
    w.show()
    sys.exit(app.exec())
