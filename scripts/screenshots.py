#!/usr/bin/env python3
"""Capture UI screenshots offscreen (used for docs and visual checks)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from ui.main_window import MainWindow  # noqa: E402
from ui.pages import GitHubDialog  # noqa: E402
from ui.theme import QSS  # noqa: E402


def wait(app, predicate, timeout_ms):
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(200)
    timer.timeout.connect(lambda: loop.quit() if predicate() else None)
    timer.start()
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec_()
    timer.stop()


def main() -> int:
    out = ROOT / "docs" / "screenshots"
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    window = MainWindow()
    window.resize(1380, 880)
    window.show()

    # Let the startup scan finish so the tables are populated.
    wait(app, lambda: sum(1 for d in window.state.devices.values() if d.online) >= 1, 30000)
    app.processEvents()

    for page in ("discovery", "firmware", "flash", "export", "logs", "settings"):
        window.go_to(page)
        app.processEvents()
        QTimer.singleShot(150, lambda: None)
        app.processEvents()
        pix = window.grab()
        path = out / f"{page}.png"
        pix.save(str(path))
        print("saved", path)

    dlg = GitHubDialog(window.state, window)
    dlg.resize(980, 600)
    dlg.show()
    wait(app, lambda: dlg.table.rowCount() > 0, 25000)
    app.processEvents()
    dlg.grab().save(str(out / "github.png"))
    print("saved", out / "github.png")
    dlg.close()
    window.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())