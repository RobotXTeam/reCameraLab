#!/usr/bin/env python3
"""reCameraLab — desktop console for batch deployment of reCamera firmware."""
from __future__ import annotations

import argparse
import sys

from PyQt5.QtCore import QLibraryInfo, QTranslator, Qt, QTimer
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QApplication

from recameralab.config import Settings
from recameralab.i18n import set_language
from ui.main_window import MainWindow
from ui.theme import ASSETS, build_qss

_FONT_FAMILY = {
    "zh": "Noto Sans CJK SC",
    "en": "Noto Sans",
    "ko": "Noto Sans CJK KR",
}


def install_qt_translator(app: QApplication, language: str) -> None:
    """Localise Qt's own standard buttons/dialog labels (Yes/No/OK/Cancel)."""
    if language == "en":
        return
    names = (["qtbase_ko", "qtbase_ko_KR"] if language == "ko"
             else ["qtbase_zh_CN", "qtbase_zh"])
    path = QLibraryInfo.location(QLibraryInfo.TranslationsPath)
    translator = QTranslator(app)
    # Some PyQt5 wheels (notably Windows) omit qtbase_zh_CN.qm; the two files
    # we need are shipped in assets/ so every platform localises consistently.
    for directory in (ASSETS, path):
        for name in names:
            if translator.load(name, directory):
                app.installTranslator(translator)
                return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--screenshot", help="render a page to a PNG and exit")
    parser.add_argument("--page", default="discovery",
                        choices=["discovery", "firmware", "flash", "export",
                                 "logs", "settings"])
    parser.add_argument("--size", default="1380x880", help="WxH")
    parser.add_argument("--lang", choices=["en", "zh", "ko"],
                        help="override the language from settings (for tests)")
    args, qt_args = parser.parse_known_args(argv)

    language = set_language(args.lang or Settings.load().language)

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv[:1] + qt_args)
    app.setApplicationName("reCameraLab")
    app.setStyle("Fusion")
    app.setFont(QFont(_FONT_FAMILY.get(language, "Noto Sans"), 10))
    app.setStyleSheet(build_qss(language))
    install_qt_translator(app, language)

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