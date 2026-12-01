#!/usr/bin/env python3
"""reCameraLab — desktop console for batch deployment of reCamera firmware."""
from __future__ import annotations

import argparse
import sys

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QApplication

from ui.main_window import MainWindow
from ui.theme import QSS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--screenshot", help="render a page to a PNG and exit")
    parser.add_argument("--page", default="discovery",
                        choices=["discovery", "firmware", "flash", "export",
                                 "logs", "settings"])
    parser.add_argument("--size", default="1380x880", help="WxH")
    args, qt_args = parser.parse_known_args(argv)

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv[:1] + qt_args)
    app.setApplicationName("reCameraLab")
    app.setStyle("Fusion")
    app.setFont(QFont("Noto Sans CJK SC", 10))
    app.setStyleSheet(QSS)

    window = MainWindow()
    window.go_to(args.page)
    try:
        w, h = args.size.lower().split("x")
        window.resize(int(w), int(h))
    except ValueError:
        pass
    window.show()

    if args.screenshot:
        def grab() -> None:
            window.go_to(args.page)
            pix = window.grab()
            pix.save(args.screenshot)
            print(f"saved {args.screenshot} ({pix.width()}x{pix.height()})")
            app.quit()

        QTimer.singleShot(700, grab)

    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())