"""Main window: sidebar navigation + page stack."""
from __future__ import annotations

from pathlib import Path

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QIcon, QPixmap
from PyQt5.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from recameralab.config import APP_NAME, APP_VERSION

from .app_state import AppState
from .pages import (
    DiscoveryPage,
    ExportPage,
    FirmwarePage,
    FlashPage,
    LogPage,
    SettingsPage,
)
from .theme import ASSETS, COLORS


def _app_icon() -> QIcon:
    path = Path(ASSETS) / "icon.png"
    if path.is_file():
        return QIcon(str(path))
    return QIcon()


class BrandWidget(QWidget):
    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(2)
        logo = QLabel()
        logo_path = Path(ASSETS) / "logo.png"
        pix = QPixmap(str(logo_path))
        if not pix.isNull():
            logo.setPixmap(pix.scaledToWidth(188, Qt.SmoothTransformation))
        else:
            logo.setText(APP_NAME)
            logo.setObjectName("brand")
        subtitle = QLabel("批量部署与固件管理")
        subtitle.setObjectName("brandSub")
        lay.addWidget(logo)
        lay.addWidget(subtitle)
        lay.addStretch(1)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.state = AppState()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.setWindowIcon(_app_icon())
        self.resize(1380, 880)
        self.setMinimumSize(1160, 720)
        self._build()
        self.state.devices_changed.connect(self._update_status)
        self.state.selection_changed.connect(self._update_status)
        self.state.library_changed.connect(self._update_status)
        self._update_status()
        self.state.log(f"reCameraLab v{APP_VERSION} 已启动")
        # Like Dahua/Hikvision deployment tools: discover automatically on launch.
        QTimer.singleShot(400, self._auto_scan)

    def _auto_scan(self) -> None:
        page = self.pages["discovery"]
        if page.scan_btn.isEnabled():
            page.start_scan()

    def _build(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(228)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 20, 16, 16)
        side.setSpacing(6)
        side.addWidget(BrandWidget())
        side.addSpacing(18)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.navs: dict[str, QPushButton] = {}
        items = [
            ("discovery", "设备发现"),
            ("firmware", "固件库"),
            ("flash", "批量烧录"),
            ("export", "固件导出"),
            ("logs", "运行日志"),
            ("settings", "设置"),
        ]
        for key, text in items:
            btn = QPushButton(text)
            btn.setObjectName("nav")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(38)
            btn.clicked.connect(lambda _=False, k=key: self.go_to(k))
            self.group.addButton(btn)
            side.addWidget(btn)
            self.navs[key] = btn
        side.addStretch(1)

        version = QLabel(f"v{APP_VERSION}  ·  SG2002 系列")
        version.setObjectName("tiny")
        side.addWidget(version)

        stack_host = QWidget()
        stack_layout = QVBoxLayout(stack_host)
        stack_layout.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        stack_layout.addWidget(self.stack)

        self.pages = {
            "discovery": DiscoveryPage(self.state, self),
            "firmware": FirmwarePage(self.state, self),
            "flash": FlashPage(self.state, self),
            "export": ExportPage(self.state, self),
            "logs": LogPage(self.state, self),
            "settings": SettingsPage(self.state, self),
        }
        for key in ("discovery", "firmware", "flash", "export", "logs", "settings"):
            self.stack.addWidget(self.pages[key])

        lay.addWidget(sidebar)
        lay.addWidget(stack_host, 1)

        self.go_to("discovery")

        self.status_left = QLabel("")
        self.status_right = QLabel("就绪")
        self.statusBar().addWidget(self.status_left, 1)
        self.statusBar().addPermanentWidget(self.status_right)
        self.statusBar().setSizeGripEnabled(False)

    def go_to(self, key: str) -> None:
        self.stack.setCurrentWidget(self.pages[key])
        self.navs[key].setChecked(True)

    def _update_status(self) -> None:
        online = sum(1 for d in self.state.devices.values() if d.online)
        selected = len(self.state.selected)
        self.status_left.setText(
            f"在线设备 {online} 台   ·   已选择 {selected} 台   ·   固件库 {len(self.state.library.packages)} 个")
        self.status_right.setText("局域网扫描就绪")

    # ------------------------------------------------------------ busy state
    def flash_running(self) -> bool:
        """True while a batch flash or a discovery-page quick flash is active."""
        flash_page = self.pages.get("flash")
        if flash_page is not None and flash_page.manager.active:
            return True
        quick = getattr(self.pages.get("discovery"), "quick_flash", None)
        if quick is None:
            return False
        if quick.running:
            return True
        worker = getattr(quick, "worker", None)
        return bool(worker is not None and worker.isRunning())

    def export_running(self) -> bool:
        export_page = self.pages.get("export")
        worker = getattr(export_page, "worker", None)
        return bool(worker is not None and worker.isRunning())

    def closeEvent(self, event) -> None:
        manager = getattr(self.pages["flash"], "manager", None)
        if manager is not None and manager.active:
            answer = QMessageBox.question(
                self, "退出",
                "烧录任务仍在进行中，退出可能导致设备停留在写入状态。\n确定退出？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            manager.cancel()
        discovery = self.pages["discovery"]
        quick = getattr(discovery, "quick_flash", None)
        if quick is not None and quick.running:
            answer = QMessageBox.question(
                self, "退出",
                "单台烧录任务仍在进行中，退出可能导致设备停留在写入状态。\n确定退出？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            quick.cancel()
            if quick.worker is not None:
                quick.worker.wait(15000)
        if quick is not None:
            # The flash may already have reported its result while its thread
            # is still unwinding; never destroy a running QThread.
            if quick.worker is not None and quick.worker.isRunning():
                quick.worker.wait(3000)
            if quick.import_worker is not None and quick.import_worker.isRunning():
                quick.import_worker.wait(3000)
        timer = getattr(discovery, "status_timer", None)
        if timer is not None:
            timer.stop()
        status_worker = getattr(discovery, "status_worker", None)
        if status_worker is not None and status_worker.isRunning():
            status_worker.wait(5000)
        if discovery.scan_worker is not None and discovery.scan_worker.isRunning():
            discovery.scan_worker.cancel()
            discovery.scan_worker.wait(3000)
        for worker in list(discovery.probe_workers):
            if worker.isRunning():
                worker.wait(3000)
        self.state.save_devices()
        super().closeEvent(event)