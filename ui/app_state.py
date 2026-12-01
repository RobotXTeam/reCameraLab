"""Shared application state: devices, selection, firmware library, settings."""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from PyQt5.QtCore import QObject, pyqtSignal

from recameralab.config import DEVICES_FILE, LOG_DIR, Settings, load_json, save_json
from recameralab.devices import Device
from recameralab.firmware import FirmwareLibrary


class AppState(QObject):
    devices_changed = pyqtSignal()
    selection_changed = pyqtSignal()
    library_changed = pyqtSignal()
    settings_changed = pyqtSignal()
    log_message = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.settings = Settings.load()
        self.library = FirmwareLibrary()
        self.devices: dict[str, Device] = {}
        self.selected: set[str] = set()
        self._log_path = LOG_DIR / "recameralab.log"
        self._load_devices()

    # ------------------------------------------------------------------ logs
    def log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        line = f"[{stamp}] {text}"
        try:
            with open(self._log_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
        self.log_message.emit(line)

    # --------------------------------------------------------------- devices
    def _load_devices(self) -> None:
        raw = load_json(DEVICES_FILE, [])
        for item in raw:
            try:
                dev = Device.from_dict(item)
            except Exception:
                continue
            dev.online = False
            self.devices[dev.ip] = dev

    def save_devices(self) -> None:
        save_json(DEVICES_FILE, [d.to_dict() for d in self.devices.values()])

    def merge_found(self, found: list[Device]) -> None:
        for dev in found:
            old = self.devices.get(dev.ip)
            if old:
                # Preserve per-device credentials the user may have edited and
                # any detail a partial API response could not refresh.
                dev.user = old.user
                dev.password = old.password
                dev.model = dev.model or old.model
                dev.sn = dev.sn or old.sn
                dev.mac = dev.mac or old.mac
                dev.version = dev.version or old.version
                # Keep cached SSH details until a new probe replaces them.
                dev.extra = {**(old.extra or {}), **(dev.extra or {})}
            self.devices[dev.ip] = dev
        for ip, dev in self.devices.items():
            if ip not in {d.ip for d in found}:
                dev.online = False
        self.save_devices()
        self.devices_changed.emit()

    def upsert(self, dev: Device) -> None:
        self.devices[dev.ip] = dev
        self.save_devices()
        self.devices_changed.emit()

    def apply_status(self, updates: dict[str, dict | None]) -> None:
        """Apply a lightweight HTTP status refresh to known devices.

        Credentials are never touched. Online/offline changes only trigger a
        UI refresh; disk writes happen only when identity fields changed.
        """
        persisted = False
        changed = False
        for ip, info in updates.items():
            dev = self.devices.get(ip)
            if dev is None:
                continue
            online = info is not None
            if dev.online != online:
                changed = True
            dev.online = online
            if info is None:
                continue

            version = str(info.get("osVersion") or info.get("version") or "")
            if version and version != dev.version:
                dev.version = version
                persisted = changed = True
            model = str(info.get("type") or info.get("model") or "")
            if model and model != dev.model:
                dev.model = model
                persisted = changed = True
            sn = str(info.get("sn") or "")
            if sn and sn != dev.sn:
                dev.sn = sn
                persisted = changed = True
            mac = str(info.get("mac") or "")
            if mac and mac != dev.mac:
                dev.mac = mac
                persisted = changed = True
            if not isinstance(dev.extra, dict):
                dev.extra = {}
            os_name = info.get("osName")
            if os_name and dev.extra.get("osName") != os_name:
                dev.extra["osName"] = os_name
                persisted = changed = True
            detect = info.get("_detect")
            if detect and dev.extra.get("detect") != detect:
                dev.extra["detect"] = detect
                persisted = changed = True
            dev.last_seen = time.time()

        if persisted:
            self.save_devices()
        if changed:
            self.devices_changed.emit()

    def remove(self, ip: str) -> None:
        self.devices.pop(ip, None)
        self.selected.discard(ip)
        self.save_devices()
        self.devices_changed.emit()
        self.selection_changed.emit()

    def get(self, ip: str) -> Device | None:
        return self.devices.get(ip)

    # ------------------------------------------------------------- selection
    def set_selected(self, ips: set[str]) -> None:
        self.selected = {ip for ip in ips if ip in self.devices}
        self.selection_changed.emit()

    def toggle(self, ip: str, on: bool) -> None:
        if on:
            if ip in self.devices:
                self.selected.add(ip)
        else:
            self.selected.discard(ip)
        self.selection_changed.emit()

    def selected_devices(self) -> list[Device]:
        return [self.devices[ip] for ip in sorted(self.selected) if ip in self.devices]

    # --------------------------------------------------------------- library
    def refresh_library(self) -> None:
        self.library.load()
        self.library_changed.emit()

    def add_package(self, pkg) -> None:
        self.library.add(pkg)
        self.library_changed.emit()