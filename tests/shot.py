import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from cleandata.app import Main, STYLE
a = QApplication(sys.argv); a.setStyleSheet(STYLE); w = Main(); w.show()
w.add_paths([str(p) for p in sorted(Path(__file__).parent.joinpath("samples").iterdir())]); w.start()
QTimer.singleShot(2500, lambda: (w.grab().save(str(Path(__file__).parent / "shot.png")), a.quit()))
a.exec()
