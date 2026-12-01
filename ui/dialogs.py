"""Dialogs for single-device workflows: SSH details and quick flashing."""
from __future__ import annotations

from recameralab.i18n import tr

import datetime
from pathlib import Path

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from recameralab.devices import Device

from . import workers
from recameralab.i18n import list_sep

from .app_state import AppState
from .theme import COLORS
from .widgets import (
    Card,
    PasswordLineEdit,
    Pill,
    button,
    fmt_size,
    muted,
    primary_button,
)

DETECT_LABELS = {
    "supervisor-api": "Supervisor API（/api/deviceMgr/queryDeviceInfo）",
    "version-api": "版本 API（/api/version）",
    "web-page": "Web 首页关键字（reCamera）",
}

SOURCE_LABELS = {"lan": "局域网", "usb": "USB 直连", "manual": "手动添加"}


def is_auth_error(message: str) -> bool:
    text = (message or "").lower()
    return any(key in text for key in (
        "密码", "认证", "authentication", "auth failed", "incorrect password",
        "permission denied", "username or password",
        "암호", "인증", "사용자 이름", "로그인"))


def _short_commit(value: str, length: int = 7) -> str:
    value = str(value or "").strip()
    return value[:length] if value else ""


# ========================================================== device details
class DeviceDetailsDialog(QDialog):
    """Show HTTP identity plus authoritative SSH details for one device."""

    reprobe_requested = pyqtSignal()

    def __init__(self, state: AppState, device: Device, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self.device = device
        self.values: dict[str, QLabel] = {}
        self.setWindowTitle(tr('设备详情 · {0}').format(device.ip))
        self.resize(680, 740)
        self._build()
        cached = device.extra.get("details") if isinstance(device.extra, dict) else None
        self._fill_basic()
        if isinstance(cached, dict) and cached:
            self._apply_details(cached)
            self.status.setText(tr("显示上次读取的详情，可点击“重新读取”刷新"))

    # ------------------------------------------------------------- building
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)
        title = QLabel(tr('设备详情 · {0}').format(self.device.ip))
        title.setObjectName("pageTitle")
        root.addWidget(title)
        subtitle = muted(tr("通过 SSH 读取主机名、内核、启动分区与存储空间；只读，不修改设备"))
        root.addWidget(subtitle)

        self.loading = QProgressBar()
        self.loading.setRange(0, 0)
        self.loading.setTextVisible(False)
        self.loading.setFixedHeight(4)
        self.loading.setVisible(False)
        root.addWidget(self.loading)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setVisible(False)
        root.addWidget(self.status)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(12)

        basic = Card(tr("基本信息"))
        basic_form = QFormLayout()
        basic_form.setSpacing(7)
        basic_form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        for key, caption in (
            ("ip", tr("设备 IP")),
            ("model", tr("型号")),
            ("version", tr("固件版本")),
            ("sn", "SN"),
            ("mac", "MAC"),
            ("source", tr("连接方式")),
            ("online", tr("当前状态")),
            ("detect", tr("识别方式")),
        ):
            basic_form.addRow(caption, self._value_label(key))
        basic.body().addLayout(basic_form)
        body_lay.addWidget(basic)

        system = Card(tr("系统信息（SSH）"))
        system_form = QFormLayout()
        system_form.setSpacing(7)
        system_form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        for key, caption in (
            ("hostname", tr("主机名")),
            ("issue", "/etc/issue"),
            ("kernel", tr("内核")),
            ("root", tr("根分区")),
            ("slot", tr("A/B 启动槽")),
            ("boot_cnt", tr("启动计数")),
            ("userdata", tr("用户数据空间")),
            ("emmc", tr("eMMC 设备")),
            ("build", tr("固件构建")),
        ):
            system_form.addRow(caption, self._value_label(key))
        system.body().addLayout(system_form)
        body_lay.addWidget(system)
        body_lay.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        self.reprobe_btn = button(tr("重新读取"))
        self.reprobe_btn.setToolTip(tr("重新通过 SSH 读取这台设备的详细信息"))
        self.reprobe_btn.clicked.connect(self.reprobe_requested.emit)
        self.copy_btn = button(tr("复制信息"))
        self.copy_btn.clicked.connect(self.copy_info)
        close_btn = button(tr("关闭"))
        close_btn.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(self.reprobe_btn)
        row.addWidget(self.copy_btn)
        row.addStretch(1)
        row.addWidget(close_btn)
        root.addLayout(row)

    def _value_label(self, key: str) -> QLabel:
        value = QLabel("—")
        value.setWordWrap(True)
        value.setTextInteractionFlags(Qt.TextSelectableByMouse)
        value.setMinimumWidth(360)
        self.values[key] = value
        return value

    # --------------------------------------------------------------- filling
    def _set(self, key: str, text: str) -> None:
        label = self.values.get(key)
        if label is not None:
            label.setText(text or "—")

    def _fill_basic(self) -> None:
        dev = self.device
        self._set("ip", dev.ip)
        self._set("model", dev.model)
        self._set("version", dev.version)
        self._set("sn", dev.sn)
        self._set("mac", dev.mac)
        self._set("source", tr(SOURCE_LABELS.get(dev.source, dev.source)))
        self._set("online", tr("在线") if dev.online else tr("离线（记录）"))
        extra = dev.extra if isinstance(dev.extra, dict) else {}
        detect = str(extra.get("detect") or "")
        self._set("detect", tr(DETECT_LABELS.get(detect, "—（历史记录）")))

    def _apply_details(self, info: dict) -> None:
        version = str(info.get("api_version") or self.device.version or "")
        if version:
            self._set("version", version)
        model = str(info.get("model") or "")
        if model:
            self.device.model = model
            self._set("model", model)
        self._set("hostname", str(info.get("hostname") or ""))
        self._set("issue", str(info.get("issue") or ""))
        self._set("kernel", str(info.get("kernel") or ""))

        root_device = str(info.get("root_device") or "")
        self._set("root", root_device)

        bootenv = info.get("bootenv") or {}
        slot = str(bootenv.get("use_part_b", ""))
        slot_text = {"0": "A (/dev/mmcblk0p3)", "1": "B (/dev/mmcblk0p4)"}.get(slot, "")
        self._set("slot", slot_text)
        self._set("boot_cnt", str(bootenv.get("boot_cnt", "")))

        free_kb = info.get("userdata_free_kb")
        total_kb = info.get("userdata_total_kb")
        if isinstance(free_kb, int) and isinstance(total_kb, int):
            self._set(
                "userdata",
                tr('{0} 可用 / 共 {1}').format(fmt_size(free_kb * 1024), fmt_size(total_kb * 1024)),
            )
        else:
            self._set("userdata", "")

        parts = info.get("emmc_parts") or []
        self._set("emmc", list_sep().join(str(p) for p in parts))

        prov = info.get("provenance") or {}
        if isinstance(prov, dict) and prov:
            bits = []
            if prov.get("kind"):
                bits.append(str(prov["kind"]))
            app = _short_commit(prov.get("app_commit", ""))
            os_commit = _short_commit(prov.get("os_commit", ""))
            if app:
                bits.append(f"app {app}")
            if os_commit:
                bits.append(f"os {os_commit}")
            if prov.get("built_at_utc"):
                bits.append(str(prov["built_at_utc"]))
            self._set("build", " · ".join(bits))
        else:
            self._set("build", "")

    # ----------------------------------------------------------------- state
    def start_loading(self) -> None:
        self.loading.setVisible(True)
        self.reprobe_btn.setEnabled(False)
        self.status.setVisible(True)
        self.status.setStyleSheet(f"color:{COLORS['text_secondary']};")
        self.status.setText(tr("正在通过 SSH 读取设备详情…"))

    def apply_info(self, info: dict) -> None:
        self.loading.setVisible(False)
        self.reprobe_btn.setEnabled(True)
        self._fill_basic()
        self._apply_details(info)
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        self.status.setVisible(True)
        self.status.setStyleSheet(f"color:{COLORS['success']};")
        self.status.setText(tr('读取完成 · {0}').format(stamp))

    def apply_error(self, message: str) -> None:
        self.loading.setVisible(False)
        self.reprobe_btn.setEnabled(True)
        self.status.setVisible(True)
        self.status.setStyleSheet(f"color:{COLORS['danger']};")
        self.status.setText(
            tr('读取失败：{0}\n请确认设备 SSH 已开启，以及用户名/密码正确。修改密码可在该设备行的“烧录”弹窗中保存，或到“批量烧录 → 默认凭据”统一应用。').format(message)
        )

    def copy_info(self) -> None:
        lines = [tr('设备详情 {0}').format(self.device.ip)]
        for key, caption in (
            ("ip", tr("设备 IP")),
            ("model", tr("型号")),
            ("version", tr("固件版本")),
            ("sn", "SN"),
            ("mac", "MAC"),
            ("source", tr("连接方式")),
            ("online", tr("当前状态")),
            ("detect", tr("识别方式")),
            ("hostname", tr("主机名")),
            ("issue", "/etc/issue"),
            ("kernel", tr("内核")),
            ("root", tr("根分区")),
            ("slot", tr("A/B 启动槽")),
            ("boot_cnt", tr("启动计数")),
            ("userdata", tr("用户数据空间")),
            ("emmc", tr("eMMC 设备")),
            ("build", tr("固件构建")),
        ):
            label = self.values.get(key)
            if label is not None:
                lines.append(f"{caption}: {label.text()}")
        QApplication.clipboard().setText("\n".join(lines))
        self.status.setVisible(True)
        self.status.setStyleSheet(f"color:{COLORS['success']};")
        self.status.setText(tr("已复制到剪贴板"))


# ============================================================== quick flash
class QuickFlashDialog(QDialog):
    """Flash one discovered device with a few basic options."""

    def __init__(self, state: AppState, device: Device, window, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self.device = device
        self.window = window
        self.worker: workers.FlashWorker | None = None
        self.import_worker: workers.ImportWorker | None = None
        self._flash_dev: Device | None = None
        self._running = False
        self._active_wipe = False
        self.setWindowTitle(tr('烧录设备 · {0}').format(device.ip))
        self.setWindowModality(Qt.NonModal)
        self.resize(640, 680)
        self._build()
        self.reload_packages()
        self.state.library_changed.connect(self.reload_packages)

    @property
    def running(self) -> bool:
        return self._running

    # ------------------------------------------------------------- building
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        title = QLabel(tr('烧录设备 · {0}').format(self.device.ip))
        title.setObjectName("pageTitle")
        root.addWidget(title)
        if not self.device.online:
            warn = QLabel(tr("注意：设备当前标记为离线，烧录会先尝试连接；若不可达将直接失败。"))
            warn.setWordWrap(True)
            warn.setStyleSheet(f"color:{COLORS['warning']};")
            root.addWidget(warn)

        fw_card = Card(tr("固件与选项"))
        form = QFormLayout()
        form.setSpacing(11)
        combo_row = QHBoxLayout()
        combo_row.setSpacing(8)
        self.pkg_combo = QComboBox()
        combo_row.addWidget(self.pkg_combo, 1)
        self.pkg_combo.currentIndexChanged.connect(
            lambda _=0: self._update_start_enabled())
        self.import_btn = button(tr("导入固件包…"))
        self.import_btn.setToolTip(tr("从本机 ZIP 导入到固件库并选中"))
        self.import_btn.clicked.connect(self.import_firmware)
        combo_row.addWidget(self.import_btn)
        form.addRow(tr("固件包"), combo_row)
        cred_row = QHBoxLayout()
        cred_row.setSpacing(8)
        self.user_edit = QLineEdit(self.state.settings.default_user or "recamera")
        self.user_edit.setPlaceholderText(tr("SSH 用户名"))
        self.pw_edit = PasswordLineEdit(self.state.settings.default_password)
        self.pw_edit.setPlaceholderText(tr("SSH 密码"))
        self.save_cred_btn = button(tr("保存凭据"))
        self.save_cred_btn.setToolTip(tr("只更新设备列表中的登录凭据，不执行烧录"))
        self.save_cred_btn.clicked.connect(self.save_credentials)
        cred_row.addWidget(self.user_edit, 2)
        cred_row.addWidget(self.pw_edit, 3)
        cred_row.addWidget(self.save_cred_btn)
        form.addRow(tr("登录凭据"), cred_row)
        self.wipe_check = QCheckBox(tr("烧录前清空用户数据（恢复出厂设置）"))
        self.wipe_check.setChecked(self.state.settings.wipe_userdata)
        self.wipe_check.setToolTip(tr(
            "在新固件写入前清除 /userdata 中的用户文件；勾选后设备恢复出厂状态，"
            "不会应用固件内置配置。"))
        form.addRow("", self.wipe_check)
        self.config_check = QCheckBox(tr("应用固件内置配置（与导出设备一致）"))
        self.config_check.setChecked(True)
        self.config_check.setToolTip(tr(
            "把导出固件时打包的设备配置写入本机，使网络、应用与登录设置"
            "与导出设备完全相同。固件包不含配置时此项不可用。"))
        form.addRow("", self.config_check)
        self.config_hint = muted("")
        self.config_hint.setWordWrap(True)
        self.config_hint.setVisible(False)
        form.addRow("", self.config_hint)
        self.wipe_check.toggled.connect(self._update_config_availability)
        self.pkg_combo.currentIndexChanged.connect(self._update_config_availability)
        self.backup_check = QCheckBox(tr("烧录前备份原机 fip / boot"))
        self.backup_check.setChecked(self.state.settings.keep_device_backup)
        form.addRow("", self.backup_check)
        self.quiesce_check = QCheckBox(tr("烧录时暂停设备应用（显著加快传输）"))
        self.quiesce_check.setChecked(True)
        form.addRow("", self.quiesce_check)
        fw_card.body().addLayout(form)
        self.pkg_summary = muted("")
        fw_card.body().addWidget(self.pkg_summary)
        root.addWidget(fw_card)

        prog_card = Card(tr("烧录进度"))
        top = QHBoxLayout()
        self.stage = QLabel(tr("等待开始"))
        self.stage.setObjectName("cardTitle")
        self.stage.setWordWrap(True)
        top.addWidget(self.stage, 1)
        self.pill = Pill(tr("就绪"), "idle")
        top.addWidget(self.pill)
        prog_card.body().addLayout(top)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(12)
        prog_card.body().addWidget(self.bar)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(110)
        self.log_view.setPlaceholderText(tr("烧录日志会显示在这里"))
        prog_card.body().addWidget(self.log_view)
        root.addWidget(prog_card, 1)

        self.start_btn = primary_button(tr("开始烧录"))
        self.start_btn.setMinimumHeight(38)
        self.start_btn.clicked.connect(self.start)
        self.cancel_btn = button(tr("取消"))
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel)
        self.close_btn = button(tr("关闭"))
        self.close_btn.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addWidget(self.start_btn, 1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.close_btn)
        root.addLayout(row)

    # -------------------------------------------------------------- packages
    def reload_packages(self) -> None:
        current = self.pkg_combo.currentData()
        packages = sorted(self.state.library.packages,
                          key=lambda p: p.added_at, reverse=True)
        self.pkg_combo.blockSignals(True)
        self.pkg_combo.clear()
        for pkg in packages:
            kind = {"ota": "OTA", "full": tr("整包"), "export": tr("导出")}.get(pkg.kind, pkg.kind)
            self.pkg_combo.addItem(
                tr('{0} · {1} · {2}').format(tr(pkg.version), kind,
                                             Path(pkg.path).name), pkg.id)
        if not packages:
            self.pkg_combo.addItem(tr("固件库为空，请先导入固件包"), None)
        idx = self.pkg_combo.findData(current)
        if idx >= 0:
            self.pkg_combo.setCurrentIndex(idx)
        self.pkg_combo.blockSignals(False)
        if not packages:
            self.pkg_summary.setText(tr("请点击“导入固件包…”选择 ZIP 固件"))
        else:
            self.pkg_summary.setText("")
        self._update_config_availability()
        self._update_start_enabled()

    def _current_package(self):
        ident = self.pkg_combo.currentData()
        return self.state.library.by_id(ident) if ident else None

    def _update_config_availability(self, *_args) -> None:
        pkg = self._current_package()
        has_config = bool(pkg is not None and pkg.has_config)
        wipe = self.wipe_check.isChecked()
        self.config_check.setEnabled(has_config and not wipe)
        if has_config and not wipe:
            self.config_check.setChecked(True)
            self.config_hint.setText("")
        else:
            self.config_check.setChecked(False)
            self.config_hint.setText(
                tr("已选择恢复出厂设置，不应用固件配置。") if wipe else
                tr("当前固件包不含设备配置；用本版本重新导出固件即可包含。"))
        self.config_hint.setVisible(bool(self.config_hint.text()))

    def _update_start_enabled(self) -> None:
        self.start_btn.setEnabled(
            not self._running
            and self.worker is None
            and self.import_worker is None
            and self._current_package() is not None
        )

    # ---------------------------------------------------------------- import
    def import_firmware(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("选择固件包"), str(Path.home()), tr("固件包 (*.zip);;所有文件 (*)"))
        if not path:
            return
        self.import_btn.setEnabled(False)
        self.pkg_summary.setText(tr("正在解析固件包…"))
        self.import_worker = workers.ImportWorker(path, self.state.library)
        self.import_worker.done.connect(self._import_done)
        self.import_worker.failed.connect(self._import_failed)
        self.import_worker.finished.connect(self._import_finished)
        self.import_worker.start()
        self._update_start_enabled()

    def _import_done(self, pkg) -> None:
        self.state.refresh_library()
        self.reload_packages()
        idx = self.pkg_combo.findData(pkg.id)
        if idx >= 0:
            self.pkg_combo.setCurrentIndex(idx)
        self.pkg_summary.setText(tr('已导入 {0}（版本 {1}）').format(Path(pkg.path).name, tr(pkg.version)))
        self.state.log(tr('导入固件 {0}（版本 {1}）').format(Path(pkg.path).name, tr(pkg.version)))

    def _import_failed(self, message: str) -> None:
        self.pkg_summary.setText(tr("导入失败"))
        QMessageBox.warning(self, tr("导入失败"), message)
        self.state.log(tr('导入固件失败: {0}').format(message))

    def _import_finished(self) -> None:
        self.import_worker = None
        self.import_btn.setEnabled(True)
        self._update_start_enabled()

    # ----------------------------------------------------------------- start
    def save_credentials(self) -> None:
        """Persist this device's login credentials without flashing."""
        if self._running:
            return
        if self.window.flash_running():
            QMessageBox.information(
                self, tr("保存凭据"), tr("烧录任务正在进行，请等待完成后再修改凭据"))
            return
        if self.window.export_running():
            QMessageBox.information(
                self, tr("保存凭据"), tr("固件导出正在进行，请稍后再修改凭据"))
            return
        user = self.user_edit.text().strip() or "recamera"
        password = self.pw_edit.text()
        if not password:
            QMessageBox.warning(self, tr("保存凭据"), tr("请输入设备 SSH 密码"))
            self.pw_edit.setFocus()
            return
        dev = self.state.get(self.device.ip)
        if dev is None:
            QMessageBox.information(
                self, tr("保存凭据"), tr("该设备不在设备列表中，请先扫描或手动添加"))
            return
        answer = QMessageBox.question(
            self, tr("保存凭据"),
            tr('保存 {0} 的登录凭据（用户 {1}）？\n\n此操作不会验证密码是否正确，也不会烧录。').format(dev.ip, user),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        dev.user = user
        dev.password = password
        self.state.save_devices()
        self.state.devices_changed.emit()
        self.state.log(tr('[{0}] 已保存设备登录凭据（用户 {1}）').format(dev.ip, user))
        self.stage.setText(tr("登录凭据已保存（未烧录）"))

    def start(self) -> None:
        if self._running:
            return
        if self.window.flash_running():
            QMessageBox.information(self, tr("烧录设备"), tr("已有烧录任务正在进行，请等待完成后再试"))
            return
        if self.window.export_running():
            QMessageBox.information(self, tr("烧录设备"), tr("固件导出正在进行，请稍后再烧录"))
            return
        pkg = self._current_package()
        if pkg is None:
            QMessageBox.information(self, tr("烧录设备"), tr("请先选择或导入一个固件包"))
            return
        if not pkg.exists:
            QMessageBox.warning(
                self, tr("烧录设备"), tr('固件文件不存在：\n{0}\n请重新导入。').format(pkg.path))
            return
        user = self.user_edit.text().strip() or "recamera"
        password = self.pw_edit.text()
        if not password:
            QMessageBox.warning(self, tr("烧录设备"), tr("请输入设备 SSH 密码"))
            self.pw_edit.setFocus()
            return

        base = self.state.get(self.device.ip) or self.device
        flash_dev = Device.from_dict({
            **base.to_dict(), "user": user, "password": password})
        wipe = self.wipe_check.isChecked()
        answer = QMessageBox.question(
            self, tr("确认烧录"),
            tr('即将向 {0} 烧录 {1}：\n\n  固件包：{2}\n  登录用户：{3}\n  清空用户数据（恢复出厂）：{4}\n  应用固件内置配置：{5}\n\n烧录过程中请勿断电。是否继续？').format(base.ip, tr(pkg.version), Path(pkg.path).name, user, tr('是') if wipe else tr('否'), tr('是') if self.config_check.isChecked() else tr('否')),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return

        self._active_wipe = wipe
        self._flash_dev = flash_dev
        self.state.settings.wipe_userdata = wipe
        self.state.settings.keep_device_backup = self.backup_check.isChecked()
        self.state.settings.save()

        self.log_view.clear()
        self.bar.setValue(0)
        self.bar.setObjectName("")
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)
        self.stage.setText(tr("正在连接设备…"))
        self.pill.set_status(tr("烧录中"), "info")
        self._set_running(True)
        options = {
            "wipe": wipe,
            "backup": self.backup_check.isChecked(),
            "quiesce": self.quiesce_check.isChecked(),
            "apply_config": self.config_check.isChecked(),
            "ssh_timeout": self.state.settings.ssh_timeout,
            "command_timeout": self.state.settings.command_timeout,
        }
        self.worker = workers.FlashWorker(flash_dev, pkg, options)
        self.worker.progress.connect(self._on_progress)
        self.worker.log.connect(self._append_log)
        self.worker.done.connect(self._on_done)
        self.worker.finished.connect(self._on_worker_finished)
        self.worker.start()
        self.state.log(
            tr('[{0}] 开始单台烧录：{1}（{2}，用户 {3}）').format(base.ip, pkg.version, Path(pkg.path).name, user))

    def _set_running(self, running: bool) -> None:
        self._running = running
        for widget in (self.pkg_combo, self.import_btn, self.user_edit,
                       self.pw_edit, self.save_cred_btn,
                       self.wipe_check, self.config_check, self.backup_check,
                       self.quiesce_check):
            widget.setEnabled(not running)
        self.cancel_btn.setVisible(running)
        self.cancel_btn.setEnabled(running)
        self.close_btn.setEnabled(not running)
        self._update_start_enabled()

    def cancel(self) -> None:
        if self.worker is not None:
            self.worker.cancel()
            self.cancel_btn.setEnabled(False)
            self.stage.setText(tr("正在取消…"))
            self._append_log(tr("已请求取消，等待当前步骤结束…"))

    # -------------------------------------------------------------- progress
    def _on_progress(self, _ip: str, pct: float, text: str) -> None:
        self.bar.setValue(int(pct))
        self.stage.setText(text)

    def _append_log(self, line: str) -> None:
        self.log_view.appendPlainText(line)
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_done(self, result) -> None:
        self.bar.setValue(100 if result.ok else self.bar.value())
        self.bar.setObjectName("done" if result.ok else "fail")
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)
        self.pill.set_status(tr("成功") if result.ok else tr("失败"),
                             "ok" if result.ok else "err")
        if result.ok:
            self.stage.setText(tr('烧录完成，设备已重启并运行 {0}').format(result.version or ''))
        else:
            self.stage.setText(tr('烧录失败：{0}').format(result.message))
        self._append_log(result.message)
        self._set_running(False)

        used = self._flash_dev or getattr(self.worker, "device", None) or self.device
        dev = self.state.get(result.ip) or self.device
        if result.ok:
            dev.version = result.version or dev.version
            dev.online = True
            # _postcheck logged in after the reboot and may have fallen back
            # to the factory password; keep whatever it actually verified.
            dev.user = used.user
            dev.password = used.password
            self.user_edit.setText(dev.user)
            self.pw_edit.setText(dev.password)
            self.state.log(
                tr('[{0}] 单台烧录成功，版本 {1}').format(result.ip, dev.version))
            for warning in result.warnings:
                self._append_log(warning)
                self.state.log(f"[{result.ip}] {warning}")
            if "postcheck-unverified" in result.warning_codes:
                hint = (tr("提示：设备已请求清空数据，但重启后未能复核登录；"
                        "若连接失败，请尝试出厂密码 recamera。"))
                self._append_log(hint)
                self.state.log(f"[{result.ip}] {hint}")
        else:
            self.state.log(tr('[{0}] 单台烧录失败: {1}').format(result.ip, result.message))
            for warning in result.warnings:
                self._append_log(warning)
                self.state.log(f"[{result.ip}] {warning}")
            if "password-reset" in result.warning_codes:
                dev.user = used.user
                dev.password = used.password
                self.user_edit.setText(dev.user)
                self.pw_edit.setText(dev.password)
            hints = []
            if self._active_wipe:
                hints.append(
                    tr("注意：本次烧录请求了清空用户数据；若最终未确认成功，"
                    "设备密码可能已恢复为 recamera，可尝试用 recamera 连接。"))
            if is_auth_error(result.message):
                hints.append(
                    tr("账号或密码错误：可在上方“登录凭据”中修改并保存，"
                    "或到“批量烧录 → 默认凭据”统一应用。"))
            if hints:
                for hint in hints:
                    self._append_log(hint)
                self.stage.setText(
                    tr('烧录失败：{0}\n').format(result.message) + "\n".join(hints))
            if is_auth_error(result.message):
                self.pw_edit.setFocus()
                self.pw_edit.selectAll()
        self.state.save_devices()
        # The flasher may have back-filled a missing package SHA256.
        self.state.library.save()
        self.state.devices_changed.emit()

    def _on_worker_finished(self) -> None:
        self.worker = None

    # ----------------------------------------------------------------- close
    def _close_blocked(self) -> bool:
        if self._running:
            QMessageBox.information(
                self, tr("烧录进行中"),
                tr("烧录任务正在进行。\n请点击“取消”并等待任务结束后再关闭窗口。"))
            return True
        if self.import_worker is not None and self.import_worker.isRunning():
            QMessageBox.information(self, tr("导入进行中"), tr("正在解析固件包，请稍候…"))
            return True
        return False

    def _prepare_close(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            # The flash already reported its result; wait for the thread to
            # unwind so Qt does not destroy a running QThread.
            self.worker.wait(2000)
        try:
            self.state.library_changed.disconnect(self.reload_packages)
        except TypeError:
            pass

    def reject(self) -> None:
        # Esc calls reject() directly and would otherwise bypass closeEvent's
        # running/cleanup guards.
        if self._close_blocked():
            return
        self._prepare_close()
        super().reject()

    def closeEvent(self, event) -> None:
        if self._close_blocked():
            event.ignore()
            return
        self._prepare_close()
        super().closeEvent(event)