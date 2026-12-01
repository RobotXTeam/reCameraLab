"""All pages of the reCameraLab console."""
from __future__ import annotations

import os
from pathlib import Path

from PyQt5.QtCore import QProcess, Qt, QTimer, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QScrollArea,
)

from recameralab.config import APP_VERSION, FIRMWARE_DIR, LOG_DIR
from recameralab.i18n import LANGUAGE_NAMES, list_sep, tr
from recameralab.devices import Device, LocalInterface, local_interfaces
from recameralab.firmware import UNKNOWN_VERSION, FirmwarePackage
from recameralab.flash import FlashResult

from . import workers
from .app_state import AppState
from .dialogs import DeviceDetailsDialog, QuickFlashDialog, is_auth_error
from .theme import COLORS
from .widgets import (
    Card,
    CheckedRowTintDelegate,
    PasswordLineEdit,
    Pill,
    StatCard,
    aligned,
    button,
    fmt_size,
    label,
    muted,
    page_header,
    primary_button,
    small_button,
)


def _table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.horizontalHeader().setHighlightSections(False)
    table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    table.horizontalHeader().setStretchLastSection(True)
    table.verticalHeader().setDefaultSectionSize(40)
    table.verticalHeader().setMinimumSectionSize(38)
    return table


# ============================================================ discovery page
class DiscoveryPage(QWidget):
    def __init__(self, state: AppState, window) -> None:
        super().__init__()
        self.state = state
        self.window = window
        self.scan_worker: workers.ScanWorker | None = None
        self.status_worker: workers.StatusWorker | None = None
        self._status_manual = False
        self.probe_workers: list[workers.ProbeWorker] = []
        self.details_dialog: DeviceDetailsDialog | None = None
        self.quick_flash: QuickFlashDialog | None = None
        self._probing: set[str] = set()
        self._interfaces: list[LocalInterface] = []
        self._iface_keys: set[str] = set()
        self._scanning = False
        self._scan_scope = ""
        self._scan_scope_short = ""
        self._updating = False
        self._build()
        self._refresh_interfaces(first=True)
        self.state.devices_changed.connect(self.refresh)
        self.state.selection_changed.connect(self._sync_checks)
        self.refresh()
        # Keep offline/online badges honest without a full subnet scan.
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(20000)
        self.status_timer.timeout.connect(self._auto_status_refresh)
        self.status_timer.start()

    # ------------------------------------------------------------- building
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(16)

        header, right = page_header(tr("设备库"))
        self.iface_btn = QToolButton()
        self.iface_btn.setObjectName("ifaceSelect")
        self.iface_btn.setMinimumWidth(200)
        self.iface_btn.setPopupMode(QToolButton.InstantPopup)
        self.iface_btn.setToolTip(tr("选择要扫描的网卡（按网卡所在 /24 网段探测）"))
        self.iface_menu = QMenu(self.iface_btn)
        self.iface_menu.aboutToShow.connect(self._rebuild_iface_menu)
        self.iface_btn.setMenu(self.iface_menu)
        self.scan_btn = primary_button(tr("扫描局域网"))
        self.scan_btn.clicked.connect(self.start_scan)
        self.stop_btn = button(tr("停止"))
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_scan)
        self.status_btn = button(tr("刷新状态"))
        self.status_btn.setToolTip(tr("立即刷新已保存设备的在线状态（不重新扫描网段）"))
        self.status_btn.clicked.connect(lambda: self.refresh_status(manual=True))
        self.probe_btn = button(tr("设备详情"))
        self.probe_btn.setToolTip(tr("通过 SSH 读取主机名、内核、启动分区与存储空间"))
        self.probe_btn.clicked.connect(self.probe_selected)
        self.manual_btn = button(tr("手动添加"))
        self.manual_btn.clicked.connect(self.add_manual)
        for w in (self.iface_btn, self.scan_btn, self.stop_btn, self.status_btn,
                  self.probe_btn, self.manual_btn):
            right.addWidget(w)
        root.addWidget(header)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.stat_online = StatCard(tr("在线设备"), "0", tr("当前可连接的 reCamera"))
        self.stat_selected = StatCard(tr("已选择"), "0", tr("将参与批量操作"))
        self.stat_versions = StatCard(tr("固件版本"), "0", tr("在线设备的不同版本数"))
        for card in (self.stat_online, self.stat_selected, self.stat_versions):
            stats.addWidget(card)
        root.addLayout(stats)

        card = Card(tr("设备列表"))
        self.scan_status = muted(tr("尚未扫描"))
        card.add_title_widget(self.scan_status)
        self.table = _table(["", tr("设备 IP"), tr("型号"), tr("固件版本"), "SN", tr("连接"), tr("状态"), tr("操作")])
        self.table.setColumnWidth(0, 34)
        self.table.setColumnWidth(1, 118)
        self.table.setColumnWidth(2, 170)
        self.table.setColumnWidth(3, 110)
        self.table.setColumnWidth(4, 176)
        self.table.setColumnWidth(5, 112)
        self.table.setColumnWidth(6, 92)
        self.table.setColumnWidth(7, 196)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.itemChanged.connect(self._on_item_changed)
        card.body().addWidget(self.table)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.select_all = button(tr("全选"))
        self.select_all.clicked.connect(lambda: self._set_all(True))
        self.clear_all = button(tr("清空选择"))
        self.clear_all.clicked.connect(lambda: self._set_all(False))
        self.remove_btn = button(tr("移除设备"), danger=True)
        self.remove_btn.clicked.connect(self.remove_selected_row)
        footer.addWidget(self.select_all)
        footer.addWidget(self.clear_all)
        footer.addWidget(self.remove_btn)
        footer.addStretch(1)
        card.body().addLayout(footer)
        root.addWidget(card, 1)

    # -------------------------------------------------------------- refresh
    def refresh(self) -> None:
        self._updating = True
        devices = sorted(self.state.devices.values(), key=lambda d: d.ip)
        self._clear_cell_widgets()
        self.table.setRowCount(len(devices))
        for row, dev in enumerate(devices):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            check.setCheckState(Qt.Checked if dev.ip in self.state.selected else Qt.Unchecked)
            check.setData(Qt.UserRole, dev.ip)
            self.table.setItem(row, 0, check)
            self.table.setItem(row, 1, QTableWidgetItem(dev.ip))
            model_item = QTableWidgetItem(dev.model or "—")
            model_item.setToolTip(dev.model)
            self.table.setItem(row, 2, model_item)
            self.table.setItem(row, 3, QTableWidgetItem(dev.version or "—"))
            sn_item = QTableWidgetItem(dev.sn or "—")
            sn_item.setToolTip(dev.sn)
            self.table.setItem(row, 4, sn_item)
            source = tr("USB 直连") if dev.source == "usb" else (tr("手动") if dev.source == "manual" else tr("局域网"))
            source_item = QTableWidgetItem(source)
            source_item.setToolTip(source)
            self.table.setItem(row, 5, source_item)
            status = Pill(tr("在线") if dev.online else tr("离线"), "ok" if dev.online else "idle")
            self.table.setCellWidget(row, 6, aligned(status))
            self.table.setCellWidget(row, 7, self._row_actions(dev))
            for col in range(1, 7):
                item = self.table.item(row, col)
                if item:
                    item.setData(Qt.UserRole, dev.ip)
        self._updating = False
        self._update_stats()

    def _clear_cell_widgets(self) -> None:
        """Hide and release cell widgets before a rebuild.

        setCellWidget() replacement schedules the old widget for deletion, but
        it can stay painted at (0, 0) until the event loop collects it. Hiding
        it immediately avoids stale buttons overlapping the rebuilt rows.
        """
        for row in range(self.table.rowCount()):
            for col in (6, 7):
                widget = self.table.cellWidget(row, col)
                if widget is not None:
                    widget.hide()
                    self.table.removeCellWidget(row, col)
                    widget.deleteLater()

    def _row_actions(self, dev: Device) -> QWidget:
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.setSpacing(6)
        detail = small_button(tr("详情"))
        detail.setToolTip(tr("通过 SSH 读取这台设备的详细信息"))
        detail.clicked.connect(lambda _=False, d=dev: self.show_details(d))
        flash = small_button(tr("烧录"), primary=True)
        flash.setToolTip(tr("选择固件包后直接烧录这一台设备"))
        flash.clicked.connect(lambda _=False, d=dev: self.open_quick_flash(d))
        lay.addWidget(detail)
        lay.addWidget(flash)
        lay.addStretch(1)
        return host

    def _sync_checks(self) -> None:
        self._updating = True
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            ip_item = self.table.item(row, 1)
            if item and ip_item:
                checked = ip_item.text() in self.state.selected
                item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self._updating = False
        self._update_stats()

    def _update_stats(self) -> None:
        devices = list(self.state.devices.values())
        online = [d for d in devices if d.online]
        self.stat_online.set_value(str(len(online)), tr('共 {0} 台已记录').format(len(devices)))
        self.stat_selected.set_value(str(len(self.state.selected)), tr("参与批量烧录"))
        versions = {d.version for d in online if d.version}
        self.stat_versions.set_value(str(len(versions)), list_sep().join(sorted(versions)) or "—")

    # ---------------------------------------------------------------- events
    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._updating or item.column() != 0:
            return
        ip = item.data(Qt.UserRole)
        if not ip:
            row = item.row()
            ip_item = self.table.item(row, 1)
            ip = ip_item.text() if ip_item else ""
        if ip:
            self.state.toggle(ip, item.checkState() == Qt.Checked)

    def _set_all(self, on: bool) -> None:
        self._updating = True
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item:
                item.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self._updating = False
        ips = {d.ip for d in self.state.devices.values()} if on else set()
        self.state.set_selected(ips)
        self.refresh()

    def remove_selected_row(self) -> None:
        rows = sorted({i.row() for i in self.table.selectedItems()})
        if not rows:
            QMessageBox.information(self, tr("移除设备"), tr("请先在表格中选择一行设备"))
            return
        item = self.table.item(rows[0], 1)
        if item:
            self.state.remove(item.text())
            self.state.log(tr('已从列表移除 {0}').format(item.text()))

    # ------------------------------------------------------------ interfaces
    def _default_iface_keys(self) -> set[str]:
        physical = {i.key for i in self._interfaces if i.is_physical}
        return physical or {i.key for i in self._interfaces}

    def _refresh_interfaces(self, first: bool = False) -> None:
        self._interfaces = local_interfaces()
        available = {i.key for i in self._interfaces}
        if first:
            saved = set(self.state.settings.scan_ifaces)
            if saved:
                self._iface_keys = saved & available
                if not self._iface_keys:
                    self._iface_keys = self._default_iface_keys()
            else:
                self._iface_keys = self._default_iface_keys()
        else:
            # A hot-unplugged interface silently drops out of the selection.
            self._iface_keys &= available
        self._update_iface_button()

    def _update_iface_button(self) -> None:
        available = self._interfaces
        selected = [i for i in available if i.key in self._iface_keys]
        selected_keys = {i.key for i in selected}
        if not available:
            text = tr("未检测到网卡")
        elif not selected:
            text = tr("未选择网卡")
        elif len(selected) == len(available):
            text = tr("全部网卡")
        elif selected_keys == {i.key for i in available if i.is_physical}:
            text = tr("全部物理网卡")
        elif len(selected) == 1:
            text = selected[0].short_label
        else:
            text = tr('已选 {0} 个网段').format(len(selected))
        self.iface_btn.setText(text)
        tip = tr("选择要扫描的网卡（按网卡所在 /24 网段探测）")
        if selected:
            tip += "\n" + "\n".join(i.label for i in selected)
        self.iface_btn.setToolTip(tip)
        self.iface_btn.setEnabled(bool(available))
        self.scan_btn.setEnabled(bool(selected) and not self._scanning)

    def _rebuild_iface_menu(self) -> None:
        self._refresh_interfaces()
        menu = self.iface_menu
        menu.clear()
        all_act = menu.addAction(tr("全选（所有网卡）"))
        all_act.triggered.connect(
            lambda _=False: self._set_iface_keys({i.key for i in self._interfaces}))
        phys_act = menu.addAction(tr("仅物理网卡"))
        phys_act.triggered.connect(
            lambda _=False: self._set_iface_keys(self._default_iface_keys()))
        menu.addSeparator()
        if not self._interfaces:
            act = menu.addAction(tr("未检测到可用网卡"))
            act.setEnabled(False)
            return
        for iface in self._interfaces:
            act = menu.addAction(iface.label)
            act.setCheckable(True)
            act.setChecked(iface.key in self._iface_keys)
            act.triggered.connect(
                lambda checked, key=iface.key: self._toggle_iface(key, checked))
        menu.addSeparator()
        hint = menu.addAction(tr("可多选；扫描仅覆盖所选网卡的 /24 网段"))
        hint.setEnabled(False)

    def _toggle_iface(self, key: str, checked: bool) -> None:
        if checked:
            self._iface_keys.add(key)
        else:
            self._iface_keys.discard(key)
        self._persist_ifaces()
        self._update_iface_button()

    def _set_iface_keys(self, keys: set[str]) -> None:
        self._iface_keys = set(keys)
        self._persist_ifaces()
        self._update_iface_button()

    def _persist_ifaces(self) -> None:
        self.state.settings.scan_ifaces = sorted(self._iface_keys)
        self.state.settings.save()

    def _selected_interfaces(self) -> list[LocalInterface]:
        return [i for i in self._interfaces if i.key in self._iface_keys]

    # ----------------------------------------------------------- status refresh
    def _auto_status_refresh(self) -> None:
        if self._scanning or self.window.flash_running():
            return
        self.refresh_status(manual=False)

    def refresh_status(self, manual: bool = False) -> bool:
        if self.status_worker is not None and self.status_worker.isRunning():
            return False
        if self._scanning:
            if manual:
                self.scan_status.setText(tr("扫描进行中，请稍后刷新状态"))
            return False
        devices = list(self.state.devices.values())
        if not devices:
            if manual:
                self.scan_status.setText(tr("设备列表为空，请先扫描局域网"))
            return False
        self._status_manual = manual
        self.status_worker = workers.StatusWorker(devices)
        self.status_worker.updated.connect(self._status_updated)
        self.status_worker.failed.connect(self._status_failed)
        self.status_worker.finished.connect(self._status_finished)
        self.status_worker.start()
        self.status_btn.setEnabled(False)
        self.scan_btn.setEnabled(False)
        if manual:
            self.scan_status.setText(tr("正在刷新设备状态…"))
        return True

    def _status_updated(self, updates: dict) -> None:
        if self.sender() is not self.status_worker:
            return
        transitions = []
        for ip, info in updates.items():
            dev = self.state.get(ip)
            if dev is not None and bool(info) != dev.online:
                transitions.append((ip, bool(info)))
        self.state.apply_status(updates)
        for ip, online in transitions:
            self.state.log(tr('[{0}] 状态刷新：{1}').format(ip, tr('上线') if online else tr('离线')))
        online = sum(1 for d in self.state.devices.values() if d.online)
        if self._status_manual or transitions:
            self.scan_status.setText(tr('设备状态已刷新 · {0} 台在线').format(online))

    def _status_failed(self, message: str) -> None:
        if self.sender() is not self.status_worker:
            return
        self.state.log(tr('刷新设备状态失败: {0}').format(message))
        if self._status_manual:
            self.scan_status.setText(tr("刷新设备状态失败"))

    def _status_finished(self) -> None:
        if self.sender() is not self.status_worker:
            return
        self.status_worker = None
        self.status_btn.setEnabled(True)
        self._update_iface_button()

    # ----------------------------------------------------------------- scan
    def start_scan(self) -> None:
        if self._scanning:
            return
        if self.status_worker is not None and self.status_worker.isRunning():
            self.scan_status.setText(tr("正在刷新状态，请稍后扫描"))
            return
        self._refresh_interfaces()
        if not self._interfaces:
            self.scan_status.setText(tr("未检测到可用网卡"))
            return
        chosen = self._selected_interfaces()
        if not chosen:
            QMessageBox.information(
                self, tr("扫描局域网"), tr("请先在“扫描网卡”下拉框中至少选择一块网卡。"))
            self._update_iface_button()
            return
        self._scanning = True
        self.scan_btn.setEnabled(False)
        self.status_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._scan_scope = list_sep().join(i.short_label for i in chosen)
        self._scan_scope_short = (chosen[0].short_label if len(chosen) == 1
                                  else tr('{0} 个网段').format(len(chosen)))
        self.scan_status.setToolTip(self._scan_scope)
        self.scan_status.setText(tr('准备扫描（{0}）…').format(self._scan_scope_short))
        self.scan_worker = workers.ScanWorker(self.state.settings, chosen)
        self.scan_worker.progress.connect(self._scan_progress)
        self.scan_worker.found.connect(self._scan_found)
        self.scan_worker.failed.connect(self._scan_failed)
        self.scan_worker.finished.connect(self._scan_finished)
        self.scan_worker.start()
        self.state.log(tr('开始扫描局域网设备（{0}）').format(self._scan_scope))

    def stop_scan(self) -> None:
        if self.scan_worker:
            self.scan_worker.cancel()
            self.scan_status.setText(tr("正在停止…"))

    def _scan_progress(self, done: int, total: int) -> None:
        self.scan_status.setText(
            tr('扫描中 {0}/{1} · {2}').format(done, total, self._scan_scope_short))

    def _scan_found(self, devices: list[Device]) -> None:
        self.state.merge_found(devices)
        self.scan_status.setText(
            tr('发现 {0} 台 reCamera · {1}').format(len(devices), self._scan_scope_short))
        scope = f" ({self._scan_scope})" if self._scan_scope else ""
        self.state.log(tr('扫描完成：发现 {0} 台设备{1}').format(len(devices), scope))

    def _scan_failed(self, message: str) -> None:
        self.scan_status.setText(tr("扫描失败"))
        QMessageBox.warning(self, tr("扫描失败"), message)
        self.state.log(tr('扫描失败: {0}').format(message))

    def _scan_finished(self) -> None:
        self._scanning = False
        self.stop_btn.setEnabled(False)
        self.status_btn.setEnabled(True)
        self._update_iface_button()

    # ---------------------------------------------------------------- probe
    def probe_selected(self) -> None:
        dev = self._detail_target()
        if dev is not None:
            self.show_details(dev)

    def _detail_target(self) -> Device | None:
        rows = sorted({i.row() for i in self.table.selectedItems()})
        if rows:
            item = self.table.item(rows[0], 1)
            if item:
                dev = self.state.get(item.text())
                if dev is not None:
                    return dev
        selected = self.state.selected_devices()
        if len(selected) == 1:
            return selected[0]
        if len(selected) > 1:
            QMessageBox.information(
                self, tr("设备详情"),
                tr('已勾选 {0} 台设备。\n请先点击列表中的某一行，再点击“设备详情”；也可以直接点击每行右侧的“详情”按钮。').format(len(selected)))
        else:
            QMessageBox.information(
                self, tr("设备详情"), tr("请先点击列表中的一台设备，再点击“设备详情”。"))
        return None

    def show_details(self, dev: Device) -> None:
        if self.details_dialog is not None and self.details_dialog.isVisible():
            self.details_dialog.raise_()
            self.details_dialog.activateWindow()
            return
        dlg = DeviceDetailsDialog(self.state, dev, self)
        dlg.reprobe_requested.connect(
            lambda d=dev, w=dlg: self._start_probe(d, w))
        self.details_dialog = dlg
        self._start_probe(dev, dlg)
        dlg.exec_()
        if self.details_dialog is dlg:
            self.details_dialog = None

    def _start_probe(self, dev: Device, dlg: DeviceDetailsDialog) -> None:
        dlg.start_loading()
        if dev.ip in self._probing:
            # A probe for this IP is already in flight; the active dialog will
            # receive its result through _probe_done.
            return
        self._probing.add(dev.ip)
        worker = workers.ProbeWorker(Device(
            ip=dev.ip, user=dev.user, password=dev.password))
        worker.done.connect(self._probe_done)
        worker.failed.connect(self._probe_failed)
        worker.finished.connect(lambda w=worker: self.probe_workers.remove(w)
                                if w in self.probe_workers else None)
        self.probe_workers.append(worker)
        worker.start()
        self.state.log(tr('[{0}] 正在通过 SSH 读取设备详情').format(dev.ip))

    def _probe_done(self, ip: str, info: dict) -> None:
        self._probing.discard(ip)
        dev = self.state.get(ip)
        if dev:
            version = str(info.get("api_version") or "")
            if not version:
                issue = str(info.get("issue") or "")
                parts = issue.split()
                if len(parts) >= 2:
                    version = parts[1]
            dev.version = version or dev.version
            dev.model = info.get("model") or dev.model
            dev.online = True
            if not isinstance(dev.extra, dict):
                dev.extra = {}
            dev.extra["details"] = info
            if info.get("osName"):
                dev.extra["osName"] = info["osName"]
            self.state.save_devices()
            bootenv = info.get("bootenv") or {}
            slot = str(bootenv.get("use_part_b", ""))
            slot_text = {"0": "A", "1": "B"}.get(slot, "?")
            self.state.log(
                tr('[{0}] 详情读取成功：{1} · 根分区 {2} · 启动槽 {3}').format(ip, info.get('hostname', '?'), info.get('root_device', '?'), slot_text))
            self.state.devices_changed.emit()
        dlg = self.details_dialog
        if dlg is not None and dlg.device.ip == ip:
            if dev is not None:
                dlg.device = dev
            dlg.apply_info(info)

    def _probe_failed(self, ip: str, message: str) -> None:
        self._probing.discard(ip)
        self.state.log(tr('[{0}] 读取设备详情失败: {1}').format(ip, message))
        dlg = self.details_dialog
        if dlg is not None and dlg.device.ip == ip:
            dlg.apply_error(message)

    # ----------------------------------------------------------- quick flash
    def open_quick_flash(self, dev: Device) -> None:
        if self.quick_flash is not None:
            existing = self.quick_flash
            if existing.running:
                QMessageBox.information(
                    self, tr("烧录设备"),
                    tr('正在烧录 {0}，请等待任务结束后再操作其它设备。').format(existing.device.ip))
                existing.raise_()
                existing.activateWindow()
                return
            if existing.import_worker is not None:
                QMessageBox.information(
                    self, tr("烧录设备"), tr("正在导入固件包，请稍候…"))
                existing.raise_()
                existing.activateWindow()
                return
            if existing.device.ip == dev.ip:
                existing.show()
                existing.raise_()
                existing.activateWindow()
                return
            # Reuse the slot for another device only after the finished dialog
            # is really gone, so it cannot be flashed by mistake.
            existing.close()
            if existing.isVisible():
                existing.raise_()
                existing.activateWindow()
                return
            self.quick_flash = None
        if self.window.flash_running():
            QMessageBox.information(
                self, tr("烧录设备"), tr("已有烧录任务正在进行，请等待完成后再试"))
            return
        if self.window.export_running():
            QMessageBox.information(
                self, tr("烧录设备"), tr("固件导出正在进行，请稍后再烧录"))
            return
        dlg = QuickFlashDialog(self.state, dev, self.window, self)
        self.quick_flash = dlg
        dlg.finished.connect(lambda _=0, w=dlg: self._quick_closed(w))
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _quick_closed(self, dlg: QuickFlashDialog) -> None:
        if self.quick_flash is dlg:
            self.quick_flash = None

    # -------------------------------------------------------------- dialogs
    def add_manual(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("手动添加设备"))
        form = QFormLayout(dlg)
        ip = QLineEdit()
        ip.setPlaceholderText(tr("例如 192.168.2.120"))
        user = QLineEdit(self.state.settings.default_user)
        pw = PasswordLineEdit(self.state.settings.default_password)
        form.addRow(tr("设备 IP"), ip)
        form.addRow(tr("用户名"), user)
        form.addRow(tr("密码"), pw)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec_() == QDialog.Accepted and ip.text().strip():
            dev = Device(ip=ip.text().strip(), user=user.text().strip() or "recamera",
                         password=pw.text(), source="manual", online=True)
            self.state.upsert(dev)
            self.state.log(tr('手动添加设备 {0}').format(dev.ip))


# ============================================================= firmware page
class FirmwarePage(QWidget):
    def __init__(self, state: AppState, window) -> None:
        super().__init__()
        self.state = state
        self.window = window
        self.import_worker: workers.ImportWorker | None = None
        self.gh_worker: workers.GitHubListWorker | None = None
        self.checked_ids: set[str] = set()
        self._updating = False
        self._build()
        self.state.library_changed.connect(self.refresh)
        self.refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(16)
        header, right = page_header(tr("固件库"))
        self.import_btn = primary_button(tr("导入本地固件"))
        self.import_btn.clicked.connect(self.import_local)
        self.gh_btn = button(tr("从 GitHub 获取"))
        self.gh_btn.clicked.connect(self.open_github)
        self.del_btn = button(tr("删除已选"), danger=True)
        self.del_btn.setEnabled(False)
        self.del_btn.setToolTip(tr("勾选固件包左侧的方框后，点击这里批量删除"))
        self.del_btn.clicked.connect(self.delete_selected)
        for w in (self.import_btn, self.gh_btn, self.del_btn):
            right.addWidget(w)
        root.addWidget(header)

        stats = QHBoxLayout()
        stats.setSpacing(14)
        self.stat_count = StatCard(tr("固件数量"), "0", tr("可用于部署"))
        self.stat_size = StatCard(tr("占用空间"), "0", tr("固件缓存目录"))
        self.stat_latest = StatCard(tr("最新版本"), "—", tr("按版本号排序"))
        for card in (self.stat_count, self.stat_size, self.stat_latest):
            stats.addWidget(card)
        root.addLayout(stats)

        card = Card(tr("固件包"))
        self.status = muted("")
        card.add_title_widget(self.status)
        self.table = _table(["", tr("名称"), tr("版本"), tr("类型"), tr("来源"), tr("大小"), tr("添加时间")])
        self.table.setColumnWidth(0, 40)
        self.table.setColumnWidth(1, 400)
        self.table.setColumnWidth(2, 90)
        self.table.setColumnWidth(3, 90)
        self.table.setColumnWidth(4, 90)
        self.table.setColumnWidth(5, 100)
        self.table.setItemDelegate(CheckedRowTintDelegate(parent=self.table))
        self.table.itemChanged.connect(self._on_check_changed)
        card.body().addWidget(self.table)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.select_all = button(tr("全选"))
        self.select_all.clicked.connect(lambda: self._set_all_checks(True))
        self.clear_all = button(tr("清空选择"))
        self.clear_all.clicked.connect(lambda: self._set_all_checks(False))
        footer.addWidget(self.select_all)
        footer.addWidget(self.clear_all)
        footer.addStretch(1)
        self.sel_hint = muted(tr("勾选固件包后，点击右上角“删除已选”"))
        footer.addWidget(self.sel_hint)
        card.body().addLayout(footer)
        root.addWidget(card, 1)

    def refresh(self) -> None:
        self._updating = True
        pkgs = sorted(self.state.library.packages, key=lambda p: p.added_at, reverse=True)
        present = {p.id for p in pkgs}
        self.checked_ids &= present
        self.table.setRowCount(len(pkgs))
        for row, pkg in enumerate(pkgs):
            checked = pkg.id in self.checked_ids
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            check.setCheckState(Qt.Checked if checked else Qt.Unchecked)
            check.setData(Qt.UserRole, pkg.id)
            self.table.setItem(row, 0, check)
            name = QTableWidgetItem(Path(pkg.path).name)
            name.setData(Qt.UserRole, pkg.id)
            name.setToolTip(f"{pkg.path}\nSHA256: {pkg.sha256 or '—'}")
            self.table.setItem(row, 1, name)
            self.table.setItem(row, 2, QTableWidgetItem(tr(pkg.version)))
            kind = {"ota": "OTA", "full": tr("整包"), "export": tr("设备导出")}.get(pkg.kind, pkg.kind)
            self.table.setItem(row, 3, QTableWidgetItem(kind))
            src = {"local": tr("本地"), "github": "GitHub", "export": tr("导出")}.get(pkg.source, pkg.source)
            self.table.setItem(row, 4, QTableWidgetItem(src))
            self.table.setItem(row, 5, QTableWidgetItem(fmt_size(pkg.size)))
            import datetime
            self.table.setItem(row, 6, QTableWidgetItem(
                datetime.datetime.fromtimestamp(pkg.added_at).strftime("%Y-%m-%d %H:%M")))
        self._updating = False
        self.table.viewport().update()
        self._update_selection_ui()
        total = sum(p.size for p in pkgs)
        self.stat_count.set_value(str(len(pkgs)), tr("可用于批量部署"))
        self.stat_size.set_value(fmt_size(total), str(FIRMWARE_DIR))
        versions = sorted({p.version for p in pkgs
                           if p.version and p.version != UNKNOWN_VERSION})
        self.stat_latest.set_value(versions[-1] if versions else "—", tr("最新固件版本"))

    def _on_check_changed(self, item: QTableWidgetItem) -> None:
        if self._updating or item.column() != 0:
            return
        pkg_id = item.data(Qt.UserRole)
        if not pkg_id:
            return
        checked = item.checkState() == Qt.Checked
        if checked:
            self.checked_ids.add(pkg_id)
        else:
            self.checked_ids.discard(pkg_id)
        self.table.viewport().update()
        self._update_selection_ui()

    def _set_all_checks(self, on: bool) -> None:
        self._updating = True
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is None:
                continue
            item.setCheckState(Qt.Checked if on else Qt.Unchecked)
            pkg_id = item.data(Qt.UserRole)
            if pkg_id:
                if on:
                    self.checked_ids.add(pkg_id)
                else:
                    self.checked_ids.discard(pkg_id)
        self._updating = False
        self.table.viewport().update()
        self._update_selection_ui()

    def _update_selection_ui(self) -> None:
        count = len(self.checked_ids)
        self.del_btn.setEnabled(count > 0)
        if count:
            self.sel_hint.setText(tr('已勾选 {0} 个固件包').format(count))
        else:
            self.sel_hint.setText(tr("勾选固件包后，点击右上角“删除已选”"))

    def _checked_packages(self) -> list[FirmwarePackage]:
        return [pkg for pkg in self.state.library.packages
                if pkg.id in self.checked_ids]

    def import_local(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("选择固件包"), str(Path.home()), tr("固件包 (*.zip);;所有文件 (*)"))
        if not path:
            return
        self.status.setText(tr("正在解析固件包…"))
        self.import_btn.setEnabled(False)
        self.import_worker = workers.ImportWorker(path, self.state.library)
        self.import_worker.done.connect(self._import_done)
        self.import_worker.failed.connect(self._import_failed)
        self.import_worker.finished.connect(lambda: self.import_btn.setEnabled(True))
        self.import_worker.start()

    def _import_done(self, pkg: FirmwarePackage) -> None:
        self.status.setText("")
        self.state.refresh_library()
        self.state.log(tr('导入固件 {0}（版本 {1}）').format(Path(pkg.path).name, tr(pkg.version)))
        QMessageBox.information(self, tr("导入成功"),
                                tr('已导入 {0}\n版本：{1}').format(Path(pkg.path).name, tr(pkg.version)))

    def _import_failed(self, message: str) -> None:
        self.status.setText("")
        QMessageBox.warning(self, tr("导入失败"), message)
        self.state.log(tr('导入固件失败: {0}').format(message))

    def delete_selected(self) -> None:
        if self.window.flash_running():
            QMessageBox.information(self, tr("删除固件"), tr("烧录任务正在进行，暂不能删除固件"))
            return
        pkgs = self._checked_packages()
        if not pkgs:
            QMessageBox.information(
                self, tr("删除固件"), tr("请先勾选要删除的固件包（表格最左侧的方框）"))
            return
        names = [Path(p.path).name for p in pkgs]
        shown = "\n".join(f"  · {n}" for n in names[:8])
        if len(names) > 8:
            shown += tr('\n  … 等 {0} 个固件包').format(len(names))
        answer = QMessageBox.question(
            self, tr("删除固件"),
            tr('从固件库移除以下 {0} 个固件包？\n\n{1}\n\n对应的 ZIP 文件也会被删除，且不可恢复。').format(len(pkgs), shown),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        for pkg in pkgs:
            self.state.library.remove(pkg, delete_file=True)
            self.state.log(tr('删除固件 {0}').format(Path(pkg.path).name))
        self.checked_ids.clear()
        self.state.refresh_library()

    def open_github(self) -> None:
        dlg = GitHubDialog(self.state, self)
        dlg.exec_()


class GitHubDialog(QDialog):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self.setWindowTitle(tr("从 GitHub 获取固件"))
        self.resize(980, 600)
        self.worker: workers.GitHubListWorker | None = None
        self.dl_worker: workers.DownloadWorker | None = None
        self.releases: list[dict] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        top = QHBoxLayout()
        t = QLabel(tr("reCamera-OS 官方发布"))
        t.setObjectName("cardTitle")
        top.addWidget(t)
        top.addStretch(1)
        self.repo_label = muted(tr('仓库：{0}').format(state.settings.github_repo))
        top.addWidget(self.repo_label)
        self.refresh_btn = button(tr("刷新列表"))
        self.refresh_btn.clicked.connect(self.load_releases)
        top.addWidget(self.refresh_btn)
        root.addLayout(top)

        self.table = _table([tr("版本"), tr("发布日期"), tr("固件文件"), tr("大小"), tr("操作")])
        self.table.setColumnWidth(0, 100)
        self.table.setColumnWidth(1, 110)
        self.table.setColumnWidth(2, 380)
        self.table.setColumnWidth(3, 100)
        self.table.setColumnWidth(4, 90)
        root.addWidget(self.table, 1)

        self.status = muted(tr("正在获取发布列表…"))
        root.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        root.addWidget(self.progress)
        close = button(tr("关闭"))
        close.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close)
        root.addLayout(bottom)
        self.load_releases()

    def load_releases(self) -> None:
        self.refresh_btn.setEnabled(False)
        self.status.setText(tr("正在获取发布列表…"))
        self.worker = workers.GitHubListWorker(self.state.settings)
        self.worker.done.connect(self._loaded)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(lambda: self.refresh_btn.setEnabled(True))
        self.worker.start()

    def _loaded(self, releases: list) -> None:
        self.releases = releases
        rows = []
        for rel in releases:
            ota = [a for a in rel["assets"] if a["is_ota"]]
            assets = ota or rel["assets"]
            for asset in assets:
                rows.append((rel, asset))
        self.table.setRowCount(len(rows))
        for row, (rel, asset) in enumerate(rows):
            self.table.setItem(row, 0, QTableWidgetItem(rel["tag"]))
            self.table.setItem(row, 1, QTableWidgetItem(rel["published"][:10]))
            name = QTableWidgetItem(asset["name"])
            name.setToolTip(asset["url"])
            self.table.setItem(row, 2, name)
            self.table.setItem(row, 3, QTableWidgetItem(fmt_size(asset["size"])))
            btn = button(tr("下载"))
            btn.clicked.connect(lambda _=False, a=asset: self.download(a))
            self.table.setCellWidget(row, 4, btn)
        self.status.setText(tr('共 {0} 个可下载固件').format(len(rows)))

    def _failed(self, message: str) -> None:
        self.status.setText(tr('获取失败：{0}').format(message))

    def download(self, asset: dict) -> None:
        if self.dl_worker and self.dl_worker.isRunning():
            return
        answer = QMessageBox.question(
            self, tr("下载固件"),
            tr('从 GitHub 下载 {0}（{1}）到固件库？').format(asset['name'], fmt_size(asset['size'])))
        if answer != QMessageBox.Yes:
            return
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status.setText(tr('正在下载 {0}…').format(asset['name']))
        self.dl_worker = workers.DownloadWorker(self.state.settings, asset, self.state.library)
        self.dl_worker.progress.connect(self._dl_progress)
        self.dl_worker.done.connect(self._dl_done)
        self.dl_worker.failed.connect(self._failed)
        self.dl_worker.start()

    def _dl_progress(self, done: int, total: int) -> None:
        if total:
            self.progress.setValue(int(done * 100 / total))

    def _dl_done(self, pkg: FirmwarePackage) -> None:
        self.progress.setVisible(False)
        self.status.setText(tr('下载完成：{0}（版本 {1}）').format(Path(pkg.path).name, tr(pkg.version)))
        self.state.refresh_library()
        self.state.log(tr('从 GitHub 下载固件 {0}').format(Path(pkg.path).name))

    def closeEvent(self, event) -> None:
        for worker in (self.worker, self.dl_worker):
            if worker is not None and worker.isRunning():
                cancel = getattr(worker, "cancel", None)
                if cancel:
                    cancel()
                worker.wait(5000)
        super().closeEvent(event)


# ================================================================ flash page
class FlashPage(QWidget):
    def __init__(self, state: AppState, window) -> None:
        super().__init__()
        self.state = state
        self.window = window
        self.manager = workers.FlashManager(self)
        self.rows: dict[str, dict] = {}
        self.packages: list[FirmwarePackage] = []
        self._active_wipe = False
        self._build()
        self.state.devices_changed.connect(self.rebuild)
        self.state.selection_changed.connect(self._sync_list_checks)
        self.state.library_changed.connect(self.reload_packages)
        self.manager.device_progress.connect(self._on_progress)
        self.manager.device_done.connect(self._on_done)
        self.manager.log.connect(self.state.log)
        self.manager.finished.connect(self._on_finished)
        self.rebuild()
        self.reload_packages()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(16)
        header, right = page_header(tr("批量烧录"))
        self.cred_btn = button(tr("默认凭据"))
        self.cred_btn.setToolTip(
            tr("修改默认用户名/密码（与设置页同步），可同时应用到当前设备列表"))
        self.cred_btn.clicked.connect(self.edit_defaults)
        self.refresh_btn = button(tr("刷新设备"))
        self.refresh_btn.setToolTip(tr("重新探测设备在线状态并刷新列表"))
        self.refresh_btn.clicked.connect(self.refresh_devices)
        right.addWidget(self.cred_btn)
        right.addWidget(self.refresh_btn)
        root.addWidget(header)

        split = QSplitter(Qt.Horizontal)
        left = Card(tr("目标设备"))
        self.dev_list = QListWidget()
        self.dev_list.setStyleSheet(
            "QListWidget{background:white;border:1px solid #E5E7EB;border-radius:10px;padding:6px;}"
            "QListWidget::item{padding:6px;border-radius:6px;}"
            "QListWidget::item:selected{background:#EFF6FF;color:#111827;}"
        )
        self.dev_list.itemChanged.connect(self._sync_selection)
        left.body().addWidget(self.dev_list)
        self.sel_hint = muted(tr("已选 0 台"))
        left.body().addWidget(self.sel_hint)

        right_card = Card(tr("固件与选项"))
        form = QFormLayout()
        form.setSpacing(12)
        self.pkg_combo = QComboBox()
        form.addRow(tr("固件包"), self.pkg_combo)
        self.wipe_check = QCheckBox(tr("烧录前清空用户数据（恢复出厂设置）"))
        self.wipe_check.setChecked(self.state.settings.wipe_userdata)
        self.wipe_check.setToolTip(tr(
            "在新固件写入前清除 /userdata 中的用户文件；勾选后设备恢复出厂状态，"
            "不会应用固件内置配置。"))
        form.addRow("", self.wipe_check)
        self.config_check = QCheckBox(tr("应用固件内置配置（与导出设备一致）"))
        self.config_check.setChecked(True)
        self.config_check.setToolTip(tr(
            "把导出固件时打包的设备配置写入本机，使烧录后的网络、应用与登录设置"
            "与导出设备完全相同。固件包不含配置时此项不可用。"))
        form.addRow("", self.config_check)
        self.config_hint = muted("")
        self.config_hint.setWordWrap(True)
        self.config_hint.setVisible(False)
        form.addRow("", self.config_hint)
        self.wipe_check.toggled.connect(self._on_wipe_toggled)
        self.pkg_combo.currentIndexChanged.connect(self._update_config_availability)
        self.backup_check = QCheckBox(tr("烧录前备份原机 fip / boot"))
        self.backup_check.setChecked(self.state.settings.keep_device_backup)
        form.addRow("", self.backup_check)
        self.quiesce_check = QCheckBox(tr("烧录时暂停设备应用（显著加快传输）"))
        self.quiesce_check.setChecked(True)
        form.addRow("", self.quiesce_check)
        self.conc_spin = QSpinBox()
        self.conc_spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.conc_spin.setRange(1, 8)
        self.conc_spin.setValue(max(1, self.state.settings.concurrency))
        form.addRow(tr("并发数量"), self.conc_spin)
        right_card.body().addLayout(form)
        self.start_btn = primary_button(tr("开始烧录"))
        self.start_btn.setMinimumHeight(40)
        self.start_btn.clicked.connect(self.start)
        self.cancel_btn = button(tr("取消"))
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.manager.cancel)
        btn_row = QHBoxLayout()
        btn_row.addWidget(self.start_btn, 1)
        btn_row.addWidget(self.cancel_btn)
        right_card.body().addLayout(btn_row)
        self.summary = muted(tr("请选择固件并勾选设备"))
        right_card.body().addWidget(self.summary)
        right_card.body().addStretch(1)

        split.addWidget(left)
        split.addWidget(right_card)
        split.setSizes([520, 620])
        root.addWidget(split, 1)

        progress_card = Card(tr("烧录进度"))
        self.table = _table([tr("设备"), tr("当前阶段"), tr("进度"), tr("状态"), tr("用时")])
        self.table.setColumnWidth(0, 160)
        self.table.setColumnWidth(1, 300)
        self.table.setColumnWidth(2, 260)
        self.table.setColumnWidth(3, 100)
        self.table.setColumnWidth(4, 90)
        progress_card.body().addWidget(self.table)
        root.addWidget(progress_card, 1)

    # -------------------------------------------------------------- refresh
    def refresh_devices(self) -> None:
        self.rebuild()
        self.window.pages["discovery"].refresh_status(manual=True)

    def rebuild(self) -> None:
        selected_before = set(self.state.selected)
        self.dev_list.blockSignals(True)
        self.dev_list.clear()
        for dev in sorted(self.state.devices.values(), key=lambda d: d.ip):
            text = f"{dev.ip}    {dev.version or tr('版本未知')}    {tr('在线') if dev.online else tr('离线')}"
            item = QListWidgetItem(text)
            item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            item.setData(Qt.UserRole, dev.ip)
            item.setCheckState(Qt.Checked if dev.ip in selected_before else Qt.Unchecked)
            if not dev.online:
                item.setForeground(Qt.gray)
            self.dev_list.addItem(item)
        self.dev_list.blockSignals(False)
        self.sel_hint.setText(tr('已选 {0} 台').format(len(self.state.selected)))

    def _sync_list_checks(self) -> None:
        self.dev_list.blockSignals(True)
        for row in range(self.dev_list.count()):
            item = self.dev_list.item(row)
            ip = item.data(Qt.UserRole)
            item.setCheckState(Qt.Checked if ip in self.state.selected else Qt.Unchecked)
        self.dev_list.blockSignals(False)
        self.sel_hint.setText(tr('已选 {0} 台').format(len(self.state.selected)))

    def _sync_selection(self, item: QListWidgetItem) -> None:
        ip = item.data(Qt.UserRole)
        if ip:
            self.state.toggle(ip, item.checkState() == Qt.Checked)
            self.sel_hint.setText(tr('已选 {0} 台').format(len(self.state.selected)))

    def reload_packages(self) -> None:
        current = self.pkg_combo.currentData()
        self.packages = sorted(self.state.library.packages,
                               key=lambda p: p.added_at, reverse=True)
        self.pkg_combo.blockSignals(True)
        self.pkg_combo.clear()
        for pkg in self.packages:
            kind = {"ota": "OTA", "full": tr("整包"), "export": tr("导出")}.get(pkg.kind, pkg.kind)
            self.pkg_combo.addItem(
                tr('{0} · {1} · {2}').format(tr(pkg.version), kind,
                                             Path(pkg.path).name), pkg.id)
        idx = self.pkg_combo.findData(current)
        if idx >= 0:
            self.pkg_combo.setCurrentIndex(idx)
        self.pkg_combo.blockSignals(False)
        if not self.packages:
            self.summary.setText(tr("固件库为空，请先在“固件库”导入或下载固件"))
        self._update_config_availability()

    def _current_package(self) -> FirmwarePackage | None:
        ident = self.pkg_combo.currentData()
        return self.state.library.by_id(ident) if ident else None

    def _pkg_has_config(self) -> bool:
        pkg = self._current_package()
        return bool(pkg is not None and pkg.has_config)

    def _on_wipe_toggled(self, _checked: bool) -> None:
        self._update_config_availability()

    def _update_config_availability(self, *_args) -> None:
        has_config = self._pkg_has_config()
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

    def edit_defaults(self) -> None:
        """Edit the shared default credentials from the batch-flash page."""
        if self.window.flash_running():
            QMessageBox.information(
                self, tr("默认凭据"), tr("烧录任务正在进行，请等待完成后再修改凭据"))
            return
        if self.window.export_running():
            QMessageBox.information(
                self, tr("默认凭据"), tr("固件导出正在进行，请稍后再修改凭据"))
            return
        s = self.state.settings
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("默认凭据"))
        form = QFormLayout(dlg)
        user = QLineEdit(s.default_user)
        pw = PasswordLineEdit(s.default_password)
        apply_all = QCheckBox(tr("同时应用到当前列表中的所有设备（覆盖各设备已保存的密码）"))
        apply_all.setChecked(True)
        hint = muted(
            tr("这里的用户名/密码与“设置”页的默认凭据是同一组值，保存后两处同步。"))
        hint.setWordWrap(True)
        form.addRow(tr("用户名"), user)
        form.addRow(tr("密码"), pw)
        form.addRow("", apply_all)
        form.addRow("", hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("确定"))
        buttons.button(QDialogButtonBox.Cancel).setText(tr("取消"))
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec_() != QDialog.Accepted:
            return

        new_user = user.text().strip() or "recamera"
        new_password = pw.text()
        s.default_user = new_user
        s.default_password = new_password
        s.save()
        self.state.settings_changed.emit()

        applied = 0
        if apply_all.isChecked():
            targets = list(self.state.devices.values())
            differing = [(d.ip, d.user) for d in targets
                         if (d.user, d.password) != (new_user, new_password)]
            proceed = True
            if differing:
                shown = "\n".join(tr('  · {0}（当前用户 {1}）').format(ip, u)
                                  for ip, u in differing[:8])
                if len(differing) > 8:
                    shown += tr('\n  … 等 {0} 台设备').format(len(differing))
                answer = QMessageBox.question(
                    self, tr("覆盖设备凭据"),
                    tr('以下 {0} 台设备当前保存的凭据与新默认值不同，应用后会覆盖它们各自的密码：\n\n{1}\n\n如果某台设备使用其它密码，覆盖后将无法连接。是否继续应用？').format(len(differing), shown),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                proceed = answer == QMessageBox.Yes
            if proceed:
                for dev in targets:
                    dev.user = new_user
                    dev.password = new_password
                applied = len(targets)
                self.state.save_devices()
                self.state.devices_changed.emit()
        if applied:
            self.state.log(tr('默认凭据已更新（与设置页同步），已应用到 {0} 台设备').format(applied))
        else:
            self.state.log(tr("默认凭据已更新（与设置页同步），未应用到已有设备"))

    # ----------------------------------------------------------------- start
    def start(self) -> None:
        if self.window.flash_running():
            QMessageBox.information(self, tr("批量烧录"), tr("已有烧录任务正在进行，请等待完成后再试"))
            return
        if self.window.export_running():
            QMessageBox.information(self, tr("批量烧录"), tr("固件导出正在进行，请稍后再烧录"))
            return
        pkg = self._current_package()
        devices = [d for d in self.state.selected_devices() if d.online]
        if not pkg:
            QMessageBox.information(self, tr("批量烧录"), tr("请先选择固件包"))
            return
        if not devices:
            QMessageBox.information(self, tr("批量烧录"), tr("请先勾选至少一台在线设备"))
            return
        detail = "\n".join(f"  · {d.ip}  ({d.version or tr('未知版本')})" for d in devices)
        answer = QMessageBox.question(
            self, tr("确认烧录"),
            tr('即将向 {0} 台设备烧录 {1}：\n\n{2}\n\n清空用户数据（恢复出厂）：{3}\n应用固件内置配置：{4}\n烧录过程中请勿断电。是否继续？').format(len(devices), tr(pkg.version), detail, tr('是') if self.wipe_check.isChecked() else tr('否'), tr('是') if self.config_check.isChecked() else tr('否')),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return

        self._active_wipe = self.wipe_check.isChecked()
        self.state.settings.wipe_userdata = self._active_wipe
        self.state.settings.keep_device_backup = self.backup_check.isChecked()
        self.state.settings.concurrency = self.conc_spin.value()
        self.state.settings.save()

        self.rows = {}
        self.table.setRowCount(0)
        for dev in devices:
            self._add_row(dev.ip)
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.summary.setText(tr('正在烧录 {0} 台设备…').format(len(devices)))
        options = {
            "wipe": self._active_wipe,
            "backup": self.backup_check.isChecked(),
            "quiesce": self.quiesce_check.isChecked(),
            "apply_config": self.config_check.isChecked(),
            "ssh_timeout": self.state.settings.ssh_timeout,
            "command_timeout": self.state.settings.command_timeout,
        }
        self.manager.start(devices, pkg, options, self.conc_spin.value())

    def _add_row(self, ip: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(ip))
        self.table.setItem(row, 1, QTableWidgetItem(tr("等待中")))
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(False)
        bar.setFixedHeight(12)
        self.table.setCellWidget(row, 2, aligned(bar, 4))
        pill = Pill(tr("排队中"), "idle")
        self.table.setCellWidget(row, 3, aligned(pill))
        self.table.setItem(row, 4, QTableWidgetItem("—"))
        self.rows[ip] = {"row": row, "bar": bar, "pill": pill,
                         "stage": self.table.item(row, 1),
                         "time": self.table.item(row, 4)}

    def _on_progress(self, ip: str, pct: float, text: str) -> None:
        info = self.rows.get(ip)
        if not info:
            return
        info["bar"].setValue(int(pct))
        info["stage"].setText(text)
        if info["pill"].kind == "idle":
            info["pill"].set_status(tr("烧录中"), "info")

    def _on_done(self, result: FlashResult) -> None:
        info = self.rows.get(result.ip)
        if not info:
            return
        info["bar"].setValue(100 if result.ok else info["bar"].value())
        info["bar"].setObjectName("done" if result.ok else "fail")
        info["bar"].style().unpolish(info["bar"])
        info["bar"].style().polish(info["bar"])
        info["pill"].set_status(tr("成功") if result.ok else tr("失败"), "ok" if result.ok else "err")
        info["pill"].setToolTip(result.message)
        info["stage"].setText(result.message if not result.ok else tr('完成，版本 {0}').format(tr(result.version)))
        info["time"].setText(f"{result.elapsed:.0f}s")
        if result.ok:
            # Failures are already written to the log by the flash worker.
            self.state.log(tr('[{0}] 成功: {1}').format(result.ip, result.message))
        for warning in result.warnings:
            self.state.log(f"[{result.ip}] {warning}")
        if result.ok and "postcheck-unverified" in result.warning_codes:
            self.state.log(
                tr('[{0}] 提示：设备已请求清空数据，但重启后未能复核登录；若连接失败，请尝试出厂密码 recamera。').format(result.ip))
        if result.ok:
            dev = self.state.get(result.ip)
            if dev:
                dev.version = result.version or dev.version
                dev.online = True
                # Keep the credentials the rebooted device actually accepted:
                # Flasher._postcheck updates them on the live object if the
                # wipe really reset the password to the factory default.
            self.state.save_devices()
        else:
            if self._active_wipe:
                self.state.log(
                    tr('[{0}] 注意：本次请求了清空用户数据；若烧录最终未确认成功，设备密码可能已恢复为 recamera，可尝试用 recamera 连接。').format(result.ip))
            if is_auth_error(result.message):
                self.state.log(
                    tr('[{0}] 提示：账号或密码错误。请在“批量烧录 → 默认凭据”中修改密码并应用，或在设备行的“烧录”弹窗中保存该设备凭据。').format(result.ip))

    def _on_finished(self, results: list[FlashResult]) -> None:
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        ok = sum(1 for r in results if r.ok)
        self.summary.setText(tr('批量烧录结束：成功 {0} / 共 {1} 台').format(ok, len(results)))
        # The flasher may have back-filled a missing package SHA256.
        self.state.library.save()
        self.state.devices_changed.emit()


# =============================================================== export page
class ExportPage(QWidget):
    def __init__(self, state: AppState, window) -> None:
        super().__init__()
        self.state = state
        self.window = window
        self.worker: workers.ExportWorker | None = None
        self._export_creds: tuple[str, str, str] | None = None
        self._defaults_snapshot = (state.settings.default_user,
                                   state.settings.default_password)
        self._build()
        self.state.settings_changed.connect(self._sync_default_credentials)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(16)
        header, right = page_header(tr("固件导出"))
        right.addStretch(1)
        root.addWidget(header)

        split = QSplitter(Qt.Horizontal)

        form_card = Card(tr("设备连接"))
        form = QFormLayout()
        form.setSpacing(12)
        self.ip_edit = QLineEdit("192.168.42.1")
        self.ip_edit.setToolTip(tr("默认 USB 直连地址 192.168.42.1，可直接修改"))
        self._ip_default = True
        self._style_ip_default()
        self.ip_edit.textEdited.connect(self._ip_edited)
        self.user_edit = QLineEdit(self.state.settings.default_user)
        self.pw_edit = PasswordLineEdit(self.state.settings.default_password)
        for field in (self.ip_edit, self.user_edit, self.pw_edit):
            field.setMinimumWidth(230)
        form.addRow(tr("设备 IP"), self.ip_edit)
        form.addRow(tr("用户名"), self.user_edit)
        form.addRow(tr("密码"), self.pw_edit)
        self.config_check = QCheckBox(tr("包含设备配置（网络 / 应用 / 登录设置）"))
        self.config_check.setChecked(True)
        self.config_check.setToolTip(tr(
            "打包 /userdata 中的系统配置、已安装应用与登录设置，"
            "使烧录后的设备与这台导出设备配置一致；不包含录音、上传等用户文件。"))
        form.addRow("", self.config_check)
        form_card.body().addLayout(form)
        self.pick_btn = button(tr("从设备列表选择"))
        self.pick_btn.clicked.connect(self.pick_device)
        self.export_btn = primary_button(tr("连接并导出固件"))
        self.export_btn.setMinimumHeight(40)
        self.export_btn.clicked.connect(self.start_export)
        self.cancel_btn = button(tr("取消"))
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel)
        form_card.body().addWidget(self.pick_btn)
        form_card.body().addWidget(self.export_btn)
        row = QHBoxLayout()
        row.addWidget(self.cancel_btn)
        row.addStretch(1)
        form_card.body().addLayout(row)
        form_card.body().addStretch(1)

        result_card = Card(tr("导出任务"))
        self.stage = QLabel(tr("等待开始"))
        self.stage.setObjectName("cardTitle")
        result_card.body().addWidget(self.stage)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(12)
        result_card.body().addWidget(self.bar)
        self.detail = muted(tr("将读取约 520 MB 的镜像数据，耗时取决于连接速度"))
        self.detail.setWordWrap(True)
        result_card.body().addWidget(self.detail)
        self.result_box = QVBoxLayout()
        result_card.body().addLayout(self.result_box)
        result_card.body().addStretch(1)

        note = Card(tr("说明"))
        note_text = muted(tr(
            "导出的固件包含 U-Boot（fip）、内核（boot）、根文件系统（rootfs）以及可选的设备配置；"
            "配置包含 /userdata 中的网络、应用与登录设置，不包含录音、上传等用户文件。"
            "导出包可直接烧录到其它同型号设备，烧录后配置与导出设备一致。读取过程只读访问 eMMC，不会修改设备。"))
        note_text.setWordWrap(True)
        note.body().addWidget(note_text)

        form_card.setMinimumWidth(400)
        result_card.setMinimumWidth(420)
        split.addWidget(form_card)
        split.addWidget(result_card)
        split.setSizes([440, 700])
        root.addWidget(split, 1)
        root.addWidget(note)

    def _style_ip_default(self) -> None:
        # The factory default is shown in muted grey until the user edits it.
        self.ip_edit.setStyleSheet(
            "color: #9CA3AF;" if self._ip_default else "")

    def _ip_edited(self, _text: str) -> None:
        if self._ip_default:
            self._ip_default = False
            self._style_ip_default()

    def showEvent(self, event) -> None:
        self._sync_default_credentials()
        super().showEvent(event)

    def _sync_default_credentials(self) -> None:
        """Refresh untouched credential fields when the shared defaults change."""
        s = self.state.settings
        current = (s.default_user, s.default_password)
        if (self.user_edit.text(), self.pw_edit.text()) == self._defaults_snapshot:
            self.user_edit.setText(current[0])
            self.pw_edit.setText(current[1])
        self._defaults_snapshot = current

    def pick_device(self) -> None:
        if not self.state.devices:
            QMessageBox.information(self, tr("选择设备"), tr("设备列表为空，请先在“设备库”中扫描"))
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("选择设备"))
        lay = QVBoxLayout(dlg)
        lst = QListWidget()
        for dev in sorted(self.state.devices.values(), key=lambda d: d.ip):
            item = QListWidgetItem(f"{dev.ip}    {dev.version or tr('未知版本')}")
            item.setData(Qt.UserRole, dev.ip)
            lst.addItem(item)
        lay.addWidget(lst)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        if dlg.exec_() == QDialog.Accepted and lst.currentItem():
            ip = lst.currentItem().data(Qt.UserRole)
            dev = self.state.get(ip)
            self.ip_edit.setText(ip)
            self._ip_default = False
            self._style_ip_default()
            if dev:
                self.user_edit.setText(dev.user)
                self.pw_edit.setText(dev.password)

    def _set_running(self, running: bool) -> None:
        self.export_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)
        self.pick_btn.setEnabled(not running)
        self.ip_edit.setEnabled(not running)
        self.user_edit.setEnabled(not running)
        self.pw_edit.setEnabled(not running)
        self.config_check.setEnabled(not running)

    def start_export(self) -> None:
        if self.window.flash_running():
            QMessageBox.information(self, tr("固件导出"), tr("烧录任务正在进行，请稍后再导出"))
            return
        ip = self.ip_edit.text().strip()
        if not ip:
            QMessageBox.information(self, tr("固件导出"), tr("请输入设备 IP"))
            return
        user = self.user_edit.text().strip() or "recamera"
        password = self.pw_edit.text()
        if not password:
            QMessageBox.warning(self, tr("固件导出"), tr("请输入设备 SSH 密码"))
            self.pw_edit.setFocus()
            return
        base = self.state.get(ip) or Device(ip=ip)
        export_dev = Device.from_dict({
            **base.to_dict(), "user": user, "password": password})
        self._export_creds = (ip, user, password)
        self._clear_result()
        self._set_running(True)
        self.stage.setText(tr("正在连接设备…"))
        self.bar.setValue(0)
        self.detail.setText("")
        self.worker = workers.ExportWorker(
            export_dev, FIRMWARE_DIR,
            include_config=self.config_check.isChecked())
        self.worker.progress.connect(self._progress)
        self.worker.log.connect(self.state.log)
        self.worker.done.connect(self._done)
        self.worker.finished.connect(lambda: self._set_running(False))
        self.worker.start()

    def cancel(self) -> None:
        if self.worker:
            self.worker.cancel()

    def _clear_result(self) -> None:
        while self.result_box.count():
            item = self.result_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _progress(self, pct: float, text: str) -> None:
        self.bar.setValue(int(pct))
        self.stage.setText(text)

    def _done(self, result) -> None:
        if result.ok and result.package:
            self.state.add_package(result.package)
            if self._export_creds is not None:
                ip, user, password = self._export_creds
                dev = self.state.get(ip)
                if dev is not None:
                    dev.user = user
                    dev.password = password
                    self.state.save_devices()
                    self.state.log(
                        tr('[{0}] 导出成功，已保存设备登录凭据（用户 {1}）').format(ip, user))
            self.bar.setValue(100)
            self.stage.setText(tr("导出完成"))
            name = QLabel(Path(result.package.path).name)
            name.setObjectName("cardTitle")
            info = muted(
                tr('版本 {0} · {1} · 耗时 {2:.0f} 秒').format(result.version, fmt_size(result.package.size), result.elapsed))
            open_btn = button(tr("打开固件目录"))
            open_btn.clicked.connect(
                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(FIRMWARE_DIR))))
            use_btn = button(tr("去烧录"))
            use_btn.clicked.connect(lambda: self.window.go_to("flash"))
            self.result_box.addWidget(name)
            self.result_box.addWidget(info)
            row = QHBoxLayout()
            row.addWidget(open_btn)
            row.addWidget(use_btn)
            row.addStretch(1)
            self.result_box.addLayout(row)
            self.state.log(tr('固件导出成功：{0}').format(result.package.path))
        else:
            self.stage.setText(tr("导出失败"))
            self.bar.setValue(0)
            err = QLabel(result.message)
            err.setWordWrap(True)
            err.setStyleSheet(f"color:{COLORS['danger']};")
            self.result_box.addWidget(err)
            self.state.log(tr('固件导出失败：{0}').format(result.message))


# ================================================================== log page
class LogPage(QWidget):
    def __init__(self, state: AppState, window) -> None:
        super().__init__()
        self.state = state
        self._build()
        self.state.log_message.connect(self._append)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(16)
        header, right = page_header(tr("运行日志"))
        clear = button(tr("清空显示"))
        clear.clicked.connect(lambda: self.text.clear())
        open_dir = button(tr("打开日志文件"))
        open_dir.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(LOG_DIR))))
        right.addWidget(clear)
        right.addWidget(open_dir)
        root.addWidget(header)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        root.addWidget(self.text, 1)
        try:
            history = (LOG_DIR / "recameralab.log").read_text("utf-8")
            self.text.setPlainText("\n".join(history.splitlines()[-800:]))
        except OSError:
            pass

    def _append(self, line: str) -> None:
        self.text.appendPlainText(line)
        bar = self.text.verticalScrollBar()
        bar.setValue(bar.maximum())


# ============================================================= settings page
class SettingsPage(QWidget):
    def __init__(self, state: AppState, window) -> None:
        super().__init__()
        self.state = state
        self.window = window
        self._build()
        self.state.settings_changed.connect(self._reload_from_settings)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(16)
        header, right = page_header(tr("设置"))
        root.addWidget(header)

        card = Card(tr("基础设置"))
        form = QFormLayout()
        form.setSpacing(12)
        s = self.state.settings
        self.language = QComboBox()
        for code in ("en", "zh", "ko"):
            self.language.addItem(LANGUAGE_NAMES[code], code)
        lang_index = self.language.findData(s.language)
        if lang_index >= 0:
            self.language.setCurrentIndex(lang_index)
        self.user = QLineEdit(s.default_user)
        self.pw = PasswordLineEdit(s.default_password)
        self.conc = QSpinBox()
        self.conc.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.conc.setRange(1, 8)
        self.conc.setValue(s.concurrency)
        self.scan_workers = QSpinBox()
        self.scan_workers.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.scan_workers.setRange(16, 256)
        self.scan_workers.setValue(s.scan_workers)
        self.wipe = QCheckBox(tr("烧录时默认清空用户数据（恢复出厂设置）"))
        self.wipe.setChecked(s.wipe_userdata)
        self.backup = QCheckBox(tr("烧录前默认备份原机 fip / boot"))
        self.backup.setChecked(s.keep_device_backup)
        form.addRow(tr("界面语言"), self.language)
        form.addRow(tr("默认用户名"), self.user)
        form.addRow(tr("默认密码"), self.pw)
        cred_hint = muted(
            tr("默认凭据与“批量烧录 → 默认凭据”共用同一组值，保存后两处同步。"
            "默认值用于新发现或手动添加的设备；修改已发现设备的密码，"
            "请在该设备行的“烧录”弹窗中保存，或在“批量烧录 → 默认凭据”中应用。"))
        cred_hint.setWordWrap(True)
        form.addRow("", cred_hint)
        form.addRow(tr("烧录并发数"), self.conc)
        form.addRow(tr("扫描并发数"), self.scan_workers)
        form.addRow("", self.wipe)
        form.addRow("", self.backup)
        card.body().addLayout(form)

        gh_card = Card(tr("GitHub 与网络"))
        gh_form = QFormLayout()
        gh_form.setSpacing(12)
        self.repo = QLineEdit(s.github_repo)
        self.token = PasswordLineEdit(s.github_token)
        self.token.setPlaceholderText(tr("可选，提高 API 限额"))
        self.proxy = QLineEdit(s.proxy)
        self.proxy.setPlaceholderText(tr("例如 http://127.0.0.1:7897，留空使用系统代理"))
        gh_form.addRow(tr("固件仓库"), self.repo)
        gh_form.addRow("GitHub Token", self.token)
        gh_form.addRow(tr("HTTP 代理"), self.proxy)
        gh_card.body().addLayout(gh_form)

        save = primary_button(tr("保存设置"))
        save.clicked.connect(self.save)
        row = QHBoxLayout()
        row.addWidget(save)
        row.addStretch(1)
        card.body().addLayout(row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(16)
        body_lay.addWidget(card)
        body_lay.addWidget(gh_card)
        body_lay.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

    def _reload_from_settings(self) -> None:
        # Only the default credentials are shared with the batch-page dialog;
        # do not discard unsaved edits in the other settings fields.
        s = self.state.settings
        self.user.setText(s.default_user)
        self.pw.setText(s.default_password)

    def restart_app(self) -> None:
        """Relaunch the application so a new language takes effect."""
        import sys

        program = sys.executable
        args: list[str] = []
        if not getattr(sys, "frozen", False):
            args.append(str(Path(sys.argv[0]).resolve()))
        args += [a for a in sys.argv[1:] if a != "--screenshot"]
        QProcess.startDetached(program, args)
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def save(self) -> None:
        s = self.state.settings
        old_language = s.language
        new_language = self.language.currentData() or "en"
        s.language = new_language
        s.default_user = self.user.text().strip() or "recamera"
        s.default_password = self.pw.text()
        s.concurrency = self.conc.value()
        s.scan_workers = self.scan_workers.value()
        s.wipe_userdata = self.wipe.isChecked()
        s.keep_device_backup = self.backup.isChecked()
        s.github_repo = self.repo.text().strip() or "Seeed-Studio/reCamera-OS"
        s.github_token = self.token.text().strip()
        s.proxy = self.proxy.text().strip()
        s.save()
        self.state.settings_changed.emit()
        self.state.log(tr("设置已保存"))
        if new_language != old_language:
            if self.window.flash_running() or self.window.export_running():
                QMessageBox.information(
                    self, tr("设置"),
                    tr("语言设置已保存。当前有烧录或导出任务，请完成任务后重启应用以应用新语言。"))
                return
            answer = QMessageBox.question(
                self, tr("界面语言"),
                tr("语言设置已保存。是否立即重启应用以应用新语言？"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if answer == QMessageBox.Yes:
                self.restart_app()
                return
        QMessageBox.information(self, tr("设置"), tr("设置已保存"))