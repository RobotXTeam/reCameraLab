#!/usr/bin/env python3
"""Offscreen UI smoke test: drive a real flash through the Qt page code.

Usage:
    python3 scripts/ui_smoke.py --ip 192.168.42.1 --version 0.2.6 [--no-wipe]

This builds the actual MainWindow, waits for the automatic LAN scan, then
programmatically checks the device, picks the firmware by version and starts
the FlashPage workflow, asserting the manager reports success.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt5.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox  # noqa: E402

from ui.main_window import MainWindow  # noqa: E402
from ui.theme import build_qss  # noqa: E402


def wait_until(app: QApplication, predicate, timeout_ms: int) -> bool:
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(200)

    def check() -> None:
        if predicate():
            loop.quit()

    timer.timeout.connect(check)
    timer.start()
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec_()
    timer.stop()
    return bool(predicate())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", default="192.168.42.1")
    ap.add_argument("--version", required=True, help="firmware version to select")
    ap.add_argument("--wipe", action="store_true",
                    help="factory reset (wipe /userdata) before flashing")
    ap.add_argument("--lang", default="en", choices=["en", "zh", "ko"])
    ap.add_argument("--timeout", type=int, default=1500)
    args = ap.parse_args()

    from recameralab.i18n import set_language

    set_language(args.lang)
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(build_qss(args.lang))

    window = MainWindow()
    window.resize(1380, 880)
    window.show()

    # Keep dialogs from blocking an unattended run.
    import ui.pages as pages

    class FakeBox:
        Yes, No, Ok = 1, 0, 1

        @staticmethod
        def question(*a, **k):
            return FakeBox.Yes

        @staticmethod
        def information(*a, **k):
            return FakeBox.Ok

        @staticmethod
        def warning(*a, **k):
            return FakeBox.Ok

    pages.QMessageBox = FakeBox
    from PyQt5.QtWidgets import QMessageBox as _unused  # noqa: F401

    if not wait_until(app, lambda: window.state.get(args.ip) is not None, 40000):
        print("FAIL: discovery did not find", args.ip)
        return 2
    if not wait_until(app, lambda: window.state.get(args.ip).online, 30000):
        print("WARN: device not marked online; continuing")
    print("discovered:", args.ip, "version", window.state.get(args.ip).version)

    flash_page = window.pages["flash"]
    window.go_to("flash")

    # Select the target device via the page's own list.
    flash_page.rebuild()
    target_item = None
    for row in range(flash_page.dev_list.count()):
        item = flash_page.dev_list.item(row)
        if item.data(0x0100) == args.ip:  # Qt.UserRole
            target_item = item
            break
    if target_item is None:
        print("FAIL: device missing from flash page")
        return 2
    target_item.setCheckState(0x00000002)  # Qt.Checked

    # Select the requested firmware in the combo.
    combo = flash_page.pkg_combo
    idx = -1
    for i in range(combo.count()):
        if args.version in combo.itemText(i):
            idx = i
            break
    if idx < 0:
        print("FAIL: firmware version not in library:", args.version)
        return 2
    combo.setCurrentIndex(idx)
    flash_page.wipe_check.setChecked(args.wipe)
    flash_page.quiesce_check.setChecked(True)
    print("firmware:", combo.itemText(idx))
    print("wipe:", args.wipe, "apply_config:", flash_page.config_check.isChecked())

    flash_page.start()
    if not flash_page.manager.active:
        print("FAIL: flash manager did not start")
        return 2

    finished = wait_until(app, lambda: not flash_page.manager.active, args.timeout * 1000)
    results = flash_page.manager._results
    for res in results:
        print(f"result {res.ip}: {'OK' if res.ok else 'FAIL'} "
              f"version={res.version} elapsed={res.elapsed:.0f}s msg={res.message}")
    if not finished:
        print("FAIL: timeout waiting for flash")
        return 1
    ok = bool(results) and all(r.ok for r in results)
    print("UI SMOKE:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())