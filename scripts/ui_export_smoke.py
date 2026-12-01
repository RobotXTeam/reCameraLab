#!/usr/bin/env python3
"""Offscreen UI smoke test for the export page worker."""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt5.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from recameralab.config import FIRMWARE_DIR  # noqa: E402
from recameralab.devices import Device  # noqa: E402
from ui.theme import QSS  # noqa: E402
from ui.workers import ExportWorker  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv[:1])
    app.setStyleSheet(QSS)
    result = {}
    last = {"pct": -10}

    worker = ExportWorker(Device(ip="192.168.42.1", password="recamera"), FIRMWARE_DIR)

    def on_progress(pct: float, text: str) -> None:
        if pct - last["pct"] >= 5:
            last["pct"] = pct
            print(f"[{pct:5.1f}%] {text}", flush=True)

    worker.progress.connect(on_progress)
    worker.log.connect(lambda m: print(m, flush=True))

    loop = QEventLoop()
    worker.done.connect(lambda r: (result.update(r=r), loop.quit()))
    worker.finished.connect(loop.quit)
    worker.start()
    QTimer.singleShot(30 * 60 * 1000, loop.quit)
    loop.exec_()

    r = result.get("r")
    if r is None:
        print("FAIL: no result")
        return 2
    print(f"result ok={r.ok} version={r.version} elapsed={r.elapsed:.0f}s msg={r.message}")
    if r.ok and r.package:
        print(f"package={r.package.path} size={r.package.size}")
    print("UI EXPORT SMOKE:", "PASS" if r.ok else "FAIL")
    return 0 if r.ok else 1


if __name__ == "__main__":
    sys.exit(main())