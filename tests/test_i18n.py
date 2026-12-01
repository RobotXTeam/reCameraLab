"""Translation coverage and placeholder-integrity tests."""
from __future__ import annotations

import json
import re
import string
import unittest
from pathlib import Path

from recameralab.i18n import LANGUAGE_NAMES, list_sep, normalize, set_language, tr
from recameralab.translations import TRANSLATIONS

ROOT = Path(__file__).resolve().parent.parent
INVENTORY = ROOT / "translations" / "inventory.json"
CJK = re.compile(r"[一-鿿]")
HANGUL = re.compile(r"[가-힯]")


def _fields(text: str) -> list[str]:
    return [field for _, field, _, _ in string.Formatter().parse(text) if field is not None]


class TranslationTests(unittest.TestCase):
    def tearDown(self) -> None:
        set_language("en")

    def test_source_language_returns_source(self) -> None:
        set_language("zh")
        self.assertEqual(tr("设备库"), "设备库")
        self.assertEqual(tr("已选 {0} 台").format(3), "已选 3 台")

    def test_language_normalisation(self) -> None:
        self.assertEqual(normalize("zh-CN"), "zh")
        self.assertEqual(normalize("ko_KR"), "ko")
        self.assertEqual(normalize("en-US"), "en")
        self.assertEqual(normalize("fr"), "en")
        self.assertEqual(set(LANGUAGE_NAMES), {"en", "zh", "ko"})

    def test_list_separator(self) -> None:
        set_language("zh")
        self.assertEqual(list_sep(), "、")
        set_language("en")
        self.assertEqual(list_sep(), ", ")

    def test_tables_cover_every_ui_string(self) -> None:
        keys = json.loads(INVENTORY.read_text("utf-8"))
        for lang in ("en", "ko"):
            table = TRANSLATIONS[lang]
            missing = [k for k in keys if k not in table]
            self.assertFalse(missing, f"{lang} missing {len(missing)}: {missing[:5]}")
            for key, value in table.items():
                self.assertTrue(value.strip(), f"{lang} empty translation for {key!r}")

    def test_placeholders_survive_translation(self) -> None:
        keys = json.loads(INVENTORY.read_text("utf-8"))
        for lang in ("en", "ko"):
            for key in keys:
                value = TRANSLATIONS[lang][key]
                self.assertEqual(
                    sorted(_fields(key)), sorted(_fields(value)),
                    f"{lang} placeholder mismatch:\n  {key!r}\n  {value!r}")
                self.assertEqual(
                    key.count("\n"), value.count("\n"),
                    f"{lang} newline mismatch for {key!r}")
                self.assertEqual(
                    key.count("\r"), value.count("\r"),
                    f"{lang} carriage-return mismatch for {key!r}")
                if key[:1].isspace():
                    self.assertTrue(value[:1].isspace(), f"{lang} lost leading space: {key!r}")
                if key[-1:].isspace():
                    self.assertTrue(value[-1:].isspace(), f"{lang} lost trailing space: {key!r}")

    def test_english_has_no_chinese(self) -> None:
        for key, value in TRANSLATIONS["en"].items():
            self.assertFalse(CJK.search(value), f"Chinese leaked into en: {key!r} -> {value!r}")

    def test_korean_has_hangul_and_no_chinese(self) -> None:
        for key, value in TRANSLATIONS["ko"].items():
            self.assertFalse(CJK.search(value), f"Chinese leaked into ko: {key!r} -> {value!r}")
            # Acronym-only labels such as "LAN" are valid Korean UI text too.
            if re.fullmatch(r"[A-Z0-9 /·._()+\-]+", value):
                continue
            self.assertTrue(HANGUL.search(value), f"no Hangul in ko: {key!r} -> {value!r}")

    def test_file_dialog_filter_patterns(self) -> None:
        key = "固件包 (*.zip);;所有文件 (*)"
        for lang in ("en", "ko"):
            value = TRANSLATIONS[lang][key]
            self.assertIn("*.zip", value)
            self.assertIn("(*)", value)

    def test_english_rendering(self) -> None:
        set_language("en")
        self.assertEqual(tr("设备库"), TRANSLATIONS["en"]["设备库"])
        self.assertIn("3", tr("已选 {0} 台").format(3))

    def test_korean_rendering(self) -> None:
        set_language("ko")
        self.assertEqual(tr("设置"), TRANSLATIONS["ko"]["设置"])

    def test_auth_error_detection_in_every_language(self) -> None:
        from ui.dialogs import is_auth_error

        for lang in ("en", "ko"):
            message = "SSH: " + TRANSLATIONS[lang]["用户名或密码错误"]
            self.assertTrue(is_auth_error(message), f"{lang}: {message}")


if __name__ == "__main__":
    unittest.main()
