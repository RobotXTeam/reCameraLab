"""Light, high-density visual language for the reCameraLab console."""
from __future__ import annotations

from pathlib import Path

ASSETS = (Path(__file__).resolve().parent.parent / "assets").as_posix()

COLORS = {
    "bg": "#F5F7FA",
    "surface": "#FFFFFF",
    "surface_alt": "#F9FAFB",
    "border": "#E5E7EB",
    "border_strong": "#D1D5DB",
    "text": "#111827",
    "text_secondary": "#6B7280",
    "text_muted": "#9CA3AF",
    "accent": "#0A7C4A",
    "accent_hover": "#08633B",
    "accent_soft": "#E8F6EE",
    "success": "#059669",
    "success_soft": "#ECFDF5",
    "warning": "#D97706",
    "warning_soft": "#FFFBEB",
    "danger": "#DC2626",
    "danger_soft": "#FEF2F2",
    "sidebar": "#FFFFFF",
}

FONT_STACKS = {
    "zh": '"Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei", '
          '"PingFang SC", "Segoe UI", sans-serif',
    "en": '"Noto Sans", "Segoe UI", "Helvetica Neue", "Noto Sans CJK SC", '
          '"Arial", sans-serif',
    "ko": '"Noto Sans CJK KR", "Malgun Gothic", "Apple SD Gothic Neo", '
          '"Noto Sans", "Segoe UI", sans-serif',
}


def build_qss(language: str = "zh") -> str:
    font_stack = FONT_STACKS.get(language, FONT_STACKS["zh"])
    return f"""
* {{
    font-family: {font_stack};
    font-size: 13px;
    color: {COLORS['text']};
}}
QMainWindow, QWidget#root {{ background: {COLORS['bg']}; }}
QWidget#sidebar {{ background: {COLORS['sidebar']}; border-right: 1px solid {COLORS['border']}; }}
QLabel#brand {{ font-size: 17px; font-weight: 700; }}
QLabel#brandSub {{ font-size: 11px; color: {COLORS['text_muted']}; }}
QLabel#pageTitle {{ font-size: 22px; font-weight: 700; }}
QLabel#pageSub {{ font-size: 12px; color: {COLORS['text_secondary']}; }}
QLabel#cardTitle {{ font-size: 13px; font-weight: 600; }}
QLabel#statValue {{ font-size: 26px; font-weight: 700; }}
QLabel#statLabel {{ font-size: 12px; color: {COLORS['text_secondary']}; }}
QLabel#muted {{ color: {COLORS['text_secondary']}; }}
QLabel#tiny {{ font-size: 11px; color: {COLORS['text_muted']}; }}

QFrame#card {{
    background: {COLORS['surface']};
    border: 1px solid {COLORS['border']};
    border-radius: 12px;
}}

QPushButton {{
    background: {COLORS['surface']};
    border: 1px solid {COLORS['border_strong']};
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 500;
}}
QPushButton:hover {{ background: {COLORS['surface_alt']}; }}
QPushButton:pressed {{ background: #F3F4F6; }}
QPushButton:disabled {{ color: {COLORS['text_muted']}; background: #F9FAFB; border-color: {COLORS['border']}; }}

QPushButton#primary {{
    background: {COLORS['accent']};
    border: 1px solid {COLORS['accent']};
    color: white;
    font-weight: 600;
    padding: 8px 18px;
}}
QPushButton#primary:hover {{ background: {COLORS['accent_hover']}; }}
QPushButton#primary:disabled {{ background: #93C5FD; border-color: #93C5FD; }}

QPushButton#danger {{
    color: {COLORS['danger']};
    border-color: #FCA5A5;
}}
QPushButton#danger:hover {{ background: {COLORS['danger_soft']}; }}

QToolButton#ifaceSelect {{
    background: {COLORS['surface']};
    border: 1px solid {COLORS['border_strong']};
    border-radius: 8px;
    padding: 7px 26px 7px 10px;
    font-weight: 500;
}}
QToolButton#ifaceSelect:hover {{ background: {COLORS['surface_alt']}; }}
QToolButton#ifaceSelect:disabled {{ color: {COLORS['text_muted']}; background: #F9FAFB; }}
QToolButton#ifaceSelect::menu-indicator {{
    image: url({ASSETS}/chevron.png);
    width: 12px;
    height: 12px;
    subcontrol-origin: padding;
    subcontrol-position: right center;
    right: 8px;
}}

QPushButton#small {{
    padding: 4px 10px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#smallPrimary {{
    background: {COLORS['accent']};
    border: 1px solid {COLORS['accent']};
    color: white;
    padding: 4px 12px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#smallPrimary:hover {{ background: {COLORS['accent_hover']}; }}
QPushButton#smallPrimary:disabled {{
    background: #93C5FD; border-color: #93C5FD; color: white;
}}

QPushButton#nav {{
    text-align: left;
    border: none;
    background: transparent;
    padding: 10px 12px;
    border-radius: 8px;
    font-weight: 500;
    color: {COLORS['text_secondary']};
}}
QPushButton#nav:hover {{ background: {COLORS['surface_alt']}; color: {COLORS['text']}; }}
QPushButton#nav:checked {{
    background: {COLORS['accent_soft']};
    color: {COLORS['accent']};
    font-weight: 600;
}}

QLineEdit, QComboBox, QSpinBox {{
    background: white;
    border: 1px solid {COLORS['border_strong']};
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: {COLORS['accent']};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border-color: {COLORS['accent']};
}}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url({ASSETS}/chevron.png); width: 12px; height: 12px; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; border: none; }}
QComboBox QAbstractItemView {{
    background: white;
    border: 1px solid {COLORS['border']};
    selection-background-color: {COLORS['accent_soft']};
    selection-color: {COLORS['text']};
    outline: none;
}}

QCheckBox {{ spacing: 7px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid #C7CBD1; background: white;
}}
QCheckBox::indicator:checked {{
    background: {COLORS['accent']}; border-color: {COLORS['accent']};
    image: url({ASSETS}/check.png);
}}
QCheckBox::indicator:hover {{ border-color: {COLORS['accent']}; }}

QTableWidget {{
    background: white;
    border: 1px solid {COLORS['border']};
    border-radius: 10px;
    gridline-color: transparent;
    alternate-background-color: #FAFBFC;
    selection-background-color: {COLORS['accent_soft']};
    selection-color: {COLORS['text']};
    outline: none;
}}
QTableWidget::item {{ padding: 6px 8px; border-bottom: 1px solid #F1F2F4; }}
QHeaderView::section {{
    background: {COLORS['surface_alt']};
    color: {COLORS['text_secondary']};
    font-size: 11px;
    font-weight: 600;
    padding: 9px 8px;
    border: none;
    border-bottom: 1px solid {COLORS['border']};
}}
QTableCornerButton::section {{ background: {COLORS['surface_alt']}; border: none; }}

QProgressBar {{
    background: #EEF0F3;
    border: none;
    border-radius: 5px;
    height: 10px;
    text-align: center;
    font-size: 10px;
    color: transparent;
}}
QProgressBar::chunk {{
    border-radius: 5px;
    background: {COLORS['accent']};
}}
QProgressBar#done::chunk {{ background: {COLORS['success']}; }}
QProgressBar#fail::chunk {{ background: {COLORS['danger']}; }}

QTextEdit, QPlainTextEdit {{
    background: #0F172A;
    color: #D6DEEB;
    border: 1px solid #1E293B;
    border-radius: 10px;
    font-family: "JetBrains Mono", "Cascadia Mono", "DejaVu Sans Mono", monospace;
    font-size: 12px;
    padding: 8px;
    selection-background-color: #334155;
}}

QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QToolTip {{
    background: #111827; color: white; border: none; padding: 5px 8px;
    border-radius: 4px;
}}

QSplitter::handle {{ background: transparent; }}
QStatusBar {{ background: {COLORS['surface']}; border-top: 1px solid {COLORS['border']};
             color: {COLORS['text_secondary']}; padding: 3px 10px; min-height: 26px; }}
QStatusBar QLabel {{ color: {COLORS['text_secondary']}; font-size: 12px; }}
QStatusBar::item {{ border: none; }}
"""

PILL_STYLES = {
    "ok": (COLORS["success_soft"], COLORS["success"]),
    "warn": (COLORS["warning_soft"], COLORS["warning"]),
    "err": (COLORS["danger_soft"], COLORS["danger"]),
    "info": (COLORS["accent_soft"], COLORS["accent"]),
    "idle": ("#F3F4F6", COLORS["text_secondary"]),
}


def pill_qss(kind: str) -> str:
    bg, fg = PILL_STYLES.get(kind, PILL_STYLES["idle"])
    return (
        f"background: {bg}; color: {fg}; border-radius: 9px;"
        f"padding: 2px 9px; font-size: 11px; font-weight: 600;"
    )


QSS = build_qss("zh")
