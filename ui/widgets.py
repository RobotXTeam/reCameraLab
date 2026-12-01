"""Small reusable widgets for the light console look."""
from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from recameralab.i18n import tr

from .theme import COLORS, pill_qss


def fmt_size(num: float) -> str:
    num = float(num or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.0f} {unit}" if unit in ("B", "KB") else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


class Card(QFrame):
    def __init__(self, title: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.vbox = QVBoxLayout(self)
        self.vbox.setContentsMargins(18, 16, 18, 16)
        self.vbox.setSpacing(12)
        self.title_label: Optional[QLabel] = None
        if title:
            row = QHBoxLayout()
            row.setSpacing(8)
            self.title_label = QLabel(title)
            self.title_label.setObjectName("cardTitle")
            row.addWidget(self.title_label)
            row.addStretch(1)
            self.title_row = row
            self.vbox.addLayout(row)
        else:
            self.title_row = None

    def add_title_widget(self, widget: QWidget) -> None:
        if self.title_row is not None:
            self.title_row.addWidget(widget)

    def body(self) -> QVBoxLayout:
        return self.vbox


class StatCard(Card):
    def __init__(self, label: str, value: str = "0", hint: str = "", parent=None) -> None:
        super().__init__("", parent)
        self.setMinimumHeight(96)
        self.value_label = QLabel(value)
        self.value_label.setObjectName("statValue")
        self.label_label = QLabel(label)
        self.label_label.setObjectName("statLabel")
        self.hint_label = QLabel(hint)
        self.hint_label.setObjectName("tiny")
        self.vbox.addWidget(self.label_label)
        self.vbox.addWidget(self.value_label)
        self.vbox.addWidget(self.hint_label)
        self.vbox.addStretch(1)

    def set_value(self, value: str, hint: str = "") -> None:
        self.value_label.setText(value)
        if hint:
            self.hint_label.setText(hint)


class Pill(QLabel):
    def __init__(self, text: str = "", kind: str = "idle", parent=None) -> None:
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.kind = kind
        self.set_kind(kind)

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self.setStyleSheet(pill_qss(kind))

    def set_status(self, text: str, kind: str) -> None:
        self.setText(text)
        self.set_kind(kind)


def primary_button(text: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("primary")
    btn.setCursor(Qt.PointingHandCursor)
    return btn


def button(text: str, danger: bool = False) -> QPushButton:
    btn = QPushButton(text)
    if danger:
        btn.setObjectName("danger")
    btn.setCursor(Qt.PointingHandCursor)
    return btn


def small_button(text: str, primary: bool = False) -> QPushButton:
    """Compact button for table row actions."""
    btn = QPushButton(text)
    btn.setObjectName("smallPrimary" if primary else "small")
    btn.setCursor(Qt.PointingHandCursor)
    return btn


class CheckedRowTintDelegate(QStyledItemDelegate):
    """Keep a green tint on rows whose checkbox in column 0 is checked.

    Qt style sheets disable QTableWidgetItem background brushes, so the tint
    is painted as a translucent overlay after the normal item rendering.
    """

    def __init__(self, rgba=(10, 124, 74, 38), parent=None) -> None:
        super().__init__(parent)
        self.color = QColor(*rgba)

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        if index.sibling(index.row(), 0).data(Qt.CheckStateRole) == Qt.Checked:
            painter.save()
            painter.fillRect(option.rect, self.color)
            painter.restore()


def label(text: str, kind: str = "") -> QLabel:
    lab = QLabel(text)
    if kind:
        lab.setObjectName(kind)
    return lab


def page_header(title: str, subtitle: str = "") -> tuple[QWidget, QHBoxLayout]:
    widget = QWidget()
    outer = QHBoxLayout(widget)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(12)
    text_box = QVBoxLayout()
    text_box.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("pageTitle")
    text_box.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setObjectName("pageSub")
        s.setWordWrap(True)
        text_box.addWidget(s)
    outer.addLayout(text_box)
    outer.addStretch(1)
    return widget, outer


def aligned(widget: QWidget, left_margin: int = 8) -> QWidget:
    """Wrap a widget in a left-aligned cell container for table cellWidgets."""
    host = QWidget()
    lay = QHBoxLayout(host)
    lay.setContentsMargins(left_margin, 0, 4, 0)
    lay.setSpacing(0)
    lay.addWidget(widget)
    lay.addStretch(1)
    return host


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()


def muted(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("muted")
    return lab

def _eye_icon(visible: bool) -> QIcon:
    """Draw a small eye (open when the password is visible, slashed when hidden)."""
    size = 40
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    grey = QColor(COLORS["text_secondary"])
    painter.setPen(QPen(grey, 2.6))
    painter.setBrush(Qt.NoBrush)
    path = QPainterPath()
    path.moveTo(6, 20)
    path.quadTo(20, 7, 34, 20)
    path.quadTo(20, 33, 6, 20)
    painter.drawPath(path)
    painter.setBrush(grey)
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(QPointF(20, 20), 4.8, 4.8)
    if not visible:
        painter.setPen(QPen(QColor(COLORS["danger"]), 3.2))
        painter.drawLine(8, 32, 32, 8)
    painter.end()
    return QIcon(pix)


class PasswordLineEdit(QLineEdit):
    """Password field with a click-to-reveal eye button."""

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self.setEchoMode(QLineEdit.Password)
        self._eye = self.addAction(_eye_icon(False), QLineEdit.TrailingPosition)
        self._eye.setToolTip(tr("显示密码"))
        self._eye.triggered.connect(self.toggle_visibility)

    def toggle_visibility(self) -> None:
        showing = self.echoMode() == QLineEdit.Normal
        self.setEchoMode(QLineEdit.Password if showing else QLineEdit.Normal)
        now_visible = self.echoMode() == QLineEdit.Normal
        self._eye.setIcon(_eye_icon(now_visible))
        self._eye.setToolTip(tr("隐藏密码") if now_visible else tr("显示密码"))
