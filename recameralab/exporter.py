"""Extract a device's running firmware into a re-usable OTA package."""
from __future__ import annotations

import hashlib
import json
import os
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .config import FIRMWARE_DIR
from .devices import Device
from .firmware import FirmwarePackage, inspect_package, package_sha256
from .ssh import DeviceSession, SSHError

MI = 1024 * 1024
FIP_PART = "/dev/mmcblk0boot0"
BOOT_PART = "/dev/mmcblk0p1"
ROOTFS_A = "/dev/mmcblk0p3"
ROOTFS_B = "/dev/mmcblk0p4"
FIP_SIZE = 1 * MI
BOOT_SIZE = 8 * MI


class ExportError(RuntimeError):
    pass


@dataclass
class ExportResult:
    ip: str
    ok: bool
    message: str = ""
    package: Optional[FirmwarePackage] = None
    version: str = ""
    elapsed: float = 0.0


ProgressCb = Callable[[float, str], None]
LogCb = Callable[[str], None]


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(4 * MI)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class Exporter:
    P_CONNECT = (0, 4)
    P_PREFLIGHT = (4, 6)
    P_FIP = (6, 8)
    P_BOOT = (8, 16)
    P_ROOTFS = (16, 90)
    P_PACK = (90, 100)

    def __init__(
        self,
        device: Device,
        output_dir: Optional[Path] = None,
        ssh_timeout: float = 15.0,
        progress: Optional[ProgressCb] = None,
        log: Optional[LogCb] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.device = device
        self.output_dir = Path(output_dir or FIRMWARE_DIR)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.ssh_timeout = ssh_timeout
        self._progress = progress
        self._log = log
        self._cancel = cancel
        self._session: Optional[DeviceSession] = None

    def _p(self, rng: tuple[float, float], frac: float, text: str) -> None:
        frac = max(0.0, min(1.0, frac))
        pct = rng[0] + (rng[1] - rng[0]) * frac
        if self._progress:
            self._progress(pct, text)

    def _logmsg(self, text: str) -> None:
        if self._log:
            self._log(text)

    def _check_cancel(self) -> None:
        if self._cancel and self._cancel():
            raise ExportError("用户已取消")

    # ---------------------------------------------------------------- steps
    def _connect(self) -> None:
        self._p(self.P_CONNECT, 0.3, "连接设备")
        self._session = DeviceSession(
            self.device.ip, self.device.user, self.device.password,
            timeout=self.ssh_timeout,
        ).connect()
        self._logmsg(f"[{self.device.ip}] SSH 已连接")

    def _version(self) -> str:
        assert self._session
        rc, out, _ = self._session.exec(
            "curl -s -m 5 http://127.0.0.1/api/version", timeout=15
        )
        if rc == 0 and out.strip():
            try:
                payload = json.loads(out)
                if payload.get("code") == 0 and payload.get("data"):
                    return str(payload["data"])
            except ValueError:
                pass
        rc, out, _ = self._session.exec("cat /etc/issue", timeout=10)
        parts = out.strip().split()
        if len(parts) >= 2 and parts[0].lower().startswith("recamera"):
            return parts[1]
        return "unknown"

    def _preflight(self) -> tuple[str, int]:
        assert self._session
        sess = self._session
        model = sess.read_file("/proc/device-tree/model").strip("\x00 \n")
        if model and "recamera" not in model.lower() and "seeed" not in model.lower():
            raise ExportError(f"目标不是 reCamera 设备 (model={model!r})")
        rc, out, _ = sess.exec("mountpoint -n /", timeout=20)
        if rc != 0 or not out.strip():
            raise ExportError("无法确定根分区")
        root_dev = out.split()[0]
        if root_dev not in (ROOTFS_A, ROOTFS_B):
            raise ExportError(f"未知的根分区: {root_dev}")
        rc, out, _ = sess.sudo(f"blockdev --getsize64 {root_dev}", timeout=20)
        try:
            size = int(out.strip())
        except ValueError as exc:
            raise ExportError("无法读取 rootfs 分区大小") from exc
        rc, out, _ = sess.exec("df -k /userdata | tail -1", timeout=20)
        try:
            free_kb = int(out.split()[3])
        except (ValueError, IndexError):
            free_kb = 0
        # A 512 MiB dump streams to the host; nothing is staged on the device,
        # so only a tiny amount of free space is actually required.
        if free_kb < 4096:
            raise ExportError("设备 /userdata 剩余空间过小")
        return root_dev, size

    def _dump(self, cmd: str, dest: Path, size: int,
              rng: tuple[float, float], label: str) -> None:
        assert self._session
        self._p(rng, 0.01, f"读取 {label}")

        started = time.monotonic()

        def cb(done: int, total: int) -> None:
            self._check_cancel()
            elapsed = max(0.05, time.monotonic() - started)
            speed = done / elapsed / MI
            remain = max(0, size - done) / max(0.01, done / elapsed)
            minutes, seconds = divmod(int(remain), 60)
            self._p(
                rng,
                min(0.99, done / max(1, size)),
                f"读取 {label} {done * 100 // max(1, size)}% · {speed:.1f} MB/s · 剩余 {minutes}分{seconds:02d}秒",
            )

        self._session.download_command(
            cmd, dest, total_size=size, progress=cb, cancel=self._cancel, timeout=900
        )
        got = dest.stat().st_size
        if got <= 0:
            raise ExportError(f"{label} 导出为空")
        self._p(rng, 0.99, f"校验 {label}")
        self._logmsg(f"[{self.device.ip}] {label} 已读取 {got} 字节")

    def _pack(self, fip: Path, boot: Path, rootfs: Path,
              version: str) -> FirmwarePackage:
        self._p(self.P_PACK, 0.05, "计算镜像校验值")
        md5_map = {
            "fip.bin": _md5(fip),
            "boot.emmc": _md5(boot),
            "rootfs_ext4.emmc": _md5(rootfs),
        }
        safe_ver = version if version and version != "unknown" else "unknown"
        base = f"sg2002_reCamera_{safe_ver}_emmc_ota.zip"
        dest = self.output_dir / base
        n = 1
        while dest.exists():
            n += 1
            dest = self.output_dir / f"sg2002_reCamera_{safe_ver}_emmc_ota_export{n}.zip"

        tmp = dest.with_suffix(".zip.part")
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
                zf.write(fip, "fip.bin")
                zf.write(boot, "boot.emmc")
                self._p(self.P_PACK, 0.15, "打包 rootfs（约 500 MB）")
                zf.write(rootfs, "rootfs_ext4.emmc")
                zf.writestr(
                    "md5sum.txt",
                    "".join(f"{md5_map[n]}  {n}\n" for n in
                            ("fip.bin", "boot.emmc", "rootfs_ext4.emmc")),
                )
            tmp.replace(dest)
        except Exception:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise

        pkg = inspect_package(dest, source="export")
        pkg.version = version if version != "unknown" else pkg.version
        pkg.notes = f"从 {self.device.ip} 导出于 {time.strftime('%Y-%m-%d %H:%M:%S')}"
        self._p(self.P_PACK, 0.97, "计算固件包 SHA256")
        package_sha256(pkg)
        self._p(self.P_PACK, 0.99, "打包完成")
        return pkg

    # ------------------------------------------------------------------ run
    def run(self) -> ExportResult:
        started = time.monotonic()
        result = ExportResult(ip=self.device.ip, ok=False)
        work = self.output_dir / f".export-{self.device.ip}-{int(time.time())}"
        work.mkdir(parents=True, exist_ok=True)
        fip = work / "fip.bin"
        boot = work / "boot.emmc"
        rootfs = work / "rootfs_ext4.emmc"
        try:
            self._connect()
            self._p(self.P_PREFLIGHT, 0.4, "读取设备信息")
            root_dev, root_size = self._preflight()
            version = self._version()
            result.version = version
            self._logmsg(f"[{self.device.ip}] 固件版本 {version}，根分区 {root_dev}")
            self._dump(f"head -c {FIP_SIZE} {FIP_PART}", fip, FIP_SIZE, self.P_FIP, "fip")
            self._dump(f"head -c {BOOT_SIZE} {BOOT_PART}", boot, BOOT_SIZE, self.P_BOOT, "boot")
            self._dump(f"head -c {root_size} {root_dev}", rootfs, root_size, self.P_ROOTFS, "rootfs")
            pkg = self._pack(fip, boot, rootfs, version)
            result.package = pkg
            result.ok = True
            result.message = f"导出成功: {Path(pkg.path).name}"
            self._p((99, 100), 1.0, "完成")
        except ExportError as exc:
            result.ok = False
            result.message = str(exc)
            self._logmsg(f"[{self.device.ip}] 导出失败: {exc}")
        except SSHError as exc:
            result.ok = False
            result.message = f"SSH 错误: {exc}"
        except Exception as exc:  # noqa: BLE001
            result.ok = False
            result.message = f"未预期错误: {exc}"
        finally:
            if self._session:
                self._session.close()
            for f in (fip, boot, rootfs):
                try:
                    f.unlink()
                except OSError:
                    pass
            try:
                work.rmdir()
            except OSError:
                pass
            result.elapsed = time.monotonic() - started
        return result