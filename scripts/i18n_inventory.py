#!/usr/bin/env python3
"""Extract the translation inventory used by ``recameralab.i18n.tr``.

The source language is Simplified Chinese; English and Korean tables are
generated from this list.  Run after changing any UI string:

    python3 scripts/i18n_inventory.py --write
    python3 scripts/i18n_inventory.py --check
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
CJK = re.compile(r"[一-鿿]")
FILES = sorted(
    [p for p in (ROOT / "ui").glob("*.py")]
    + [p for p in (ROOT / "recameralab").glob("*.py")]
)
EXCLUDE = {"translations.py", "i18n.py"}

# Strings that are translated at the use site or are sentinels displayed via
# tr() but are defined outside a tr() call.
EXTRA_KEYS = {
    "未知",
    "Supervisor API（/api/deviceMgr/queryDeviceInfo）",
    "版本 API（/api/version）",
    "Web 首页关键字（reCamera）",
    "局域网",
    "USB 直连",
    "手动添加",
    "—（历史记录）",
}


def collect() -> dict[str, list[str]]:
    keys: dict[str, list[str]] = {}

    def add(value: str, where: str) -> None:
        if not value or not CJK.search(value):
            return
        keys.setdefault(value, [])
        if where not in keys[value]:
            keys[value].append(where)

    for path in FILES:
        if path.name in EXCLUDE:
            continue
        rel = str(path.relative_to(ROOT))
        tree = ast.parse(path.read_text("utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Name) and func.id == "tr"):
                continue
            if node.args and isinstance(node.args[0], ast.Constant):
                value = node.args[0].value
                if isinstance(value, str):
                    add(value, f"{rel}:{node.lineno}")
    for value in EXTRA_KEYS:
        add(value, "manual")
    return dict(sorted(keys.items()))


def check() -> int:
    from recameralab.translations import TRANSLATIONS

    keys = collect()
    failed = False
    for lang in ("en", "ko"):
        table = TRANSLATIONS.get(lang, {})
        missing = [k for k in keys if k not in table]
        extra = [k for k in table if k not in keys]
        print(f"{lang}: {len(keys) - len(missing)}/{len(keys)} translated, "
              f"{len(extra)} stale")
        if missing:
            failed = True
            for key in missing[:20]:
                print(f"  MISSING {key!r}")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="write inventory JSON")
    ap.add_argument("--check", action="store_true", help="check tables")
    args = ap.parse_args()
    keys = collect()
    if args.write:
        out = ROOT / "translations" / "inventory.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(keys, ensure_ascii=False, indent=2), "utf-8")
        print(f"wrote {out} ({len(keys)} keys)")
    if args.check:
        return check()
    if not args.write and not args.check:
        print(json.dumps(keys, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
