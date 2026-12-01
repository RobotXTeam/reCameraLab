#!/usr/bin/env python3
"""Capture UI screenshots offscreen (used for docs and visual checks)."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
# --demo injects fake devices/logs; isolate it from the real config so a
# screenshot run can never overwrite devices.json.
_DEMO_HOME = None
if "--demo" in sys.argv and "RECAMERALAB_HOME" not in os.environ:
    _DEMO_HOME = tempfile.mkdtemp(prefix="recameralab-demo-")
    os.environ["RECAMERALAB_HOME"] = _DEMO_HOME
sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from recameralab.i18n import set_language  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.pages import GitHubDialog  # noqa: E402
from ui.theme import build_qss  # noqa: E402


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
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="en", choices=["en", "zh", "ko"])
    ap.add_argument("--out", default=str(ROOT / "docs" / "screenshots"))
    ap.add_argument("--github", action="store_true", help="also render the GitHub dialog")
    ap.add_argument("--demo", action="store_true",
                    help="replace saved devices/logs with anonymized demo data")
    args = ap.parse_args()

    if args.demo:
        from recameralab.config import CONFIG_DIR
        for name in ("library.json", "settings.json"):
            source = ROOT / "config" / name
            if source.is_file():
                shutil.copy2(source, CONFIG_DIR / name)

    out = Path(args.out) / args.lang
    out.mkdir(parents=True, exist_ok=True)
    set_language(args.lang)
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(build_qss(args.lang))
    window = MainWindow()
    window.resize(1380, 880)
    window.show()

    page = window.pages["discovery"]
    # Let the startup scan finish (or give up after 25 s when the LAN is empty).
    wait(app, lambda: page._scanning, 3000)
    wait(app, lambda: not page._scanning, 25000)
    app.processEvents()

    if args.demo:
        from recameralab.devices import Device

        window.state.devices = {
            "192.168.42.1": Device(
                ip="192.168.42.1", model="reCamera Basic 8G", version="0.4.13",
                sn="DEMO000000000001", online=True, source="usb",
                extra={"detect": "supervisor-api"}),
            "192.168.2.112": Device(
                ip="192.168.2.112", model="reCamera Basic 64G", version="0.4.20",
                sn="DEMO000000000002", online=False, source="lan",
                extra={"detect": "version-api"}),
        }
        window.state.selected = set()
        page.scan_status.setText("")
        window.state.devices_changed.emit()
        window.state.selection_changed.emit()
        window.pages["logs"].text.setPlainText(
            "[09:41:02] reCameraLab v1.0.2 started\n"
            "[09:41:03] Scanning LAN devices (USB Ethernet, Wi-Fi)\n"
            "[09:41:08] Scan complete: 1 device found\n"
            "[09:41:20] [192.168.42.1] Reading device details over SSH\n"
            "[09:41:21] [192.168.42.1] Root partition /dev/mmcblk0p3, boot slot A\n")
        app.processEvents()

    for name in ("discovery", "firmware", "flash", "export", "logs", "settings"):
        window.go_to(name)
        app.processEvents()
        QTimer.singleShot(150, lambda: None)
        app.processEvents()
        pix = window.grab()
        path = out / f"{name}.png"
        pix.save(str(path))
        print("saved", path)

    if args.github:
        dlg = GitHubDialog(window.state, window)
        dlg.resize(980, 600)
        dlg.show()
        wait(app, lambda: dlg.table.rowCount() > 0, 25000)
        app.processEvents()
        dlg.grab().save(str(out / "github.png"))
        print("saved", out / "github.png")
        dlg.close()
    window.close()
    if _DEMO_HOME:
        shutil.rmtree(_DEMO_HOME, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())