"""QThread workers that keep long-running work off the UI thread."""
from __future__ import annotations

from recameralab.i18n import tr

import threading
import traceback
from pathlib import Path

from PyQt5.QtCore import QObject, QThread, pyqtSignal

from recameralab.devices import Device, discover, refresh_statuses, ssh_probe
from recameralab.exporter import ExportResult, Exporter
from recameralab.firmware import (
    FirmwareError,
    FirmwareLibrary,
    FirmwarePackage,
    GitHubClient,
    import_to_library,
    package_sha256,
)
from recameralab.flash import FlashResult, Flasher


class ScanWorker(QThread):
    progress = pyqtSignal(int, int)
    found = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, settings, ifaces=None, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.ifaces = ifaces
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            devices = discover(
                ifaces=self.ifaces,
                workers=self.settings.scan_workers,
                progress=lambda d, t: self.progress.emit(d, t),
                cancel=self._cancel.is_set,
                default_user=self.settings.default_user,
                default_password=self.settings.default_password,
            )
            self.found.emit(devices)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class ProbeWorker(QThread):
    done = pyqtSignal(str, dict)
    failed = pyqtSignal(str, str)

    def __init__(self, device: Device, parent=None) -> None:
        super().__init__(parent)
        self.device = device

    def run(self) -> None:
        try:
            info = ssh_probe(self.device, timeout=12)
            self.done.emit(self.device.ip, info)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(self.device.ip, str(exc))


class StatusWorker(QThread):
    """Refresh online/offline and HTTP identity for known devices."""

    updated = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, devices: list[Device], workers: int = 16,
                 timeout: float = 3.0, parent=None) -> None:
        super().__init__(parent)
        self.devices = list(devices)
        self.workers = workers
        self.timeout = timeout

    def run(self) -> None:
        try:
            self.updated.emit(refresh_statuses(
                self.devices, workers=self.workers, timeout=self.timeout))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class FlashWorker(QThread):
    progress = pyqtSignal(str, float, str)   # ip, percent, text
    log = pyqtSignal(str)
    done = pyqtSignal(object)                # FlashResult

    def __init__(self, device: Device, package: FirmwarePackage, options: dict,
                 parent=None) -> None:
        super().__init__(parent)
        self.device = device
        self.package = package
        self.options = options
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            flasher = Flasher(
                self.device,
                self.package,
                wipe_userdata=self.options.get("wipe", False),
                keep_backup=self.options.get("backup", True),
                quiesce=self.options.get("quiesce", True),
                apply_config=self.options.get("apply_config", True),
                ssh_timeout=self.options.get("ssh_timeout", 15.0),
                command_timeout=self.options.get("command_timeout", 900.0),
                progress=lambda p, t: self.progress.emit(self.device.ip, p, t),
                log=lambda m: self.log.emit(m),
                cancel=self._cancel.is_set,
            )
            result = flasher.run()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            result = FlashResult(ip=self.device.ip, ok=False,
                                 message=tr('未预期错误: {0}').format(exc))
        self.done.emit(result)


class FlashManager(QObject):
    """Runs FlashWorkers with a bounded concurrency."""

    device_progress = pyqtSignal(str, float, str)
    device_done = pyqtSignal(object)
    log = pyqtSignal(str)
    finished = pyqtSignal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._queue: list[FlashWorker] = []
        self._running: dict[str, FlashWorker] = {}
        self._results: list[FlashResult] = []
        self._concurrency = 1
        self._cancelled = False

    @property
    def active(self) -> bool:
        return bool(self._queue or self._running)

    def start(self, devices: list[Device], package: FirmwarePackage,
              options: dict, concurrency: int) -> None:
        self._concurrency = max(1, concurrency)
        self._cancelled = False
        self._results = []
        self._queue = []
        for dev in devices:
            worker = FlashWorker(dev, package, options)
            worker.progress.connect(self.device_progress)
            worker.log.connect(self.log)
            worker.done.connect(self._on_done)
            self._queue.append(worker)
        self.log.emit(tr('开始批量烧录：{0} 台设备，固件 {1}').format(len(devices), package.name))
        self._pump()

    def _pump(self) -> None:
        while self._queue and len(self._running) < self._concurrency and not self._cancelled:
            worker = self._queue.pop(0)
            self._running[worker.device.ip] = worker
            worker.start()
        if not self._queue and not self._running:
            self.finished.emit(list(self._results))

    def _on_done(self, result: FlashResult) -> None:
        self._running.pop(result.ip, None)
        self._results.append(result)
        self.device_done.emit(result)
        self._pump()

    def cancel(self) -> None:
        self._cancelled = True
        for worker in list(self._running.values()):
            worker.cancel()
        for worker in self._queue:
            worker.cancel()
        self._queue = []
        self.log.emit(tr("已请求取消批量烧录"))


class ExportWorker(QThread):
    progress = pyqtSignal(float, str)
    log = pyqtSignal(str)
    done = pyqtSignal(object)

    def __init__(self, device: Device, output_dir: Path | None,
                 include_config: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.device = device
        self.output_dir = output_dir
        self.include_config = include_config
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        exp = Exporter(
            self.device,
            output_dir=self.output_dir,
            include_config=self.include_config,
            progress=lambda p, t: self.progress.emit(p, t),
            log=lambda m: self.log.emit(m),
            cancel=self._cancel.is_set,
        )
        self.done.emit(exp.run())


class GitHubListWorker(QThread):
    done = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings

    def run(self) -> None:
        try:
            gh = GitHubClient(self.settings.github_repo, self.settings.github_token,
                              self.settings.proxy)
            self.done.emit(gh.releases(limit=30))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class DownloadWorker(QThread):
    progress = pyqtSignal(int, int)
    log = pyqtSignal(str)
    done = pyqtSignal(object)      # FirmwarePackage
    failed = pyqtSignal(str)

    def __init__(self, settings, asset: dict, library: FirmwareLibrary, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.asset = asset
        self.library = library
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            gh = GitHubClient(self.settings.github_repo, self.settings.github_token,
                              self.settings.proxy)
            self.log.emit(tr('下载 {0} …').format(self.asset['name']))
            path = gh.download_asset(
                self.asset,
                progress=lambda d, t: self.progress.emit(d, t),
                cancel=self._cancel.is_set,
            )
            pkg = import_to_library(path, self.library, source="github")
            package_sha256(pkg, progress=None)
            self.library.save()
            self.done.emit(pkg)
        except FirmwareError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"{exc}")


class ImportWorker(QThread):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, path: str, library: FirmwareLibrary, parent=None) -> None:
        super().__init__(parent)
        self.path = path
        self.library = library

    def run(self) -> None:
        try:
            pkg = import_to_library(self.path, self.library, source="local")
            package_sha256(pkg, progress=None)
            self.library.save()
            self.done.emit(pkg)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))