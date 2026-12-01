"""Extract a device's running firmware into a re-usable OTA package."""
from __future__ import annotations

from .i18n import list_sep, tr

import hashlib
import json
import os
import shlex
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .config import FIRMWARE_DIR, save_export_credentials
from .devices import Device
from .firmware import CONFIG_NAME, FirmwarePackage, inspect_package, package_sha256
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
    P_BOOT = (8, 15)
    P_ROOTFS = (15, 78)
    P_CONFIG = (78, 93)
    P_PACK = (93, 100)

    def __init__(
        self,
        device: Device,
        output_dir: Optional[Path] = None,
        ssh_timeout: float = 15.0,
        command_timeout: float = 1800.0,
        include_config: bool = True,
        progress: Optional[ProgressCb] = None,
        log: Optional[LogCb] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.device = device
        self.output_dir = Path(output_dir or FIRMWARE_DIR)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.ssh_timeout = ssh_timeout
        self.command_timeout = command_timeout
        self.include_config = include_config
        self._config_estimate_kb = 0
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
            raise ExportError(tr("用户已取消"))

    # ---------------------------------------------------------------- steps
    def _connect(self) -> None:
        self._p(self.P_CONNECT, 0.3, tr("连接设备"))
        self._session = DeviceSession(
            self.device.ip, self.device.user, self.device.password,
            timeout=self.ssh_timeout,
        ).connect()
        self._logmsg(tr('[{0}] SSH 已连接').format(self.device.ip))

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
            raise ExportError(tr('目标不是 reCamera 设备 (model={0!r})').format(model))
        rc, out, _ = sess.exec("mountpoint -n /", timeout=20)
        if rc != 0 or not out.strip():
            raise ExportError(tr("无法确定根分区"))
        root_dev = out.split()[0]
        if root_dev not in (ROOTFS_A, ROOTFS_B):
            raise ExportError(tr('未知的根分区: {0}').format(root_dev))
        rc, out, _ = sess.sudo(f"blockdev --getsize64 {root_dev}", timeout=20)
        try:
            size = int(out.strip())
        except ValueError as exc:
            raise ExportError(tr("无法读取 rootfs 分区大小")) from exc
        rc, out, _ = sess.exec("df -k /userdata | tail -1", timeout=20)
        try:
            free_kb = int(out.split()[3])
        except (ValueError, IndexError):
            free_kb = 0
        # A 512 MiB dump streams to the host; nothing is staged on the device,
        # so only a tiny amount of free space is actually required.
        if free_kb < 4096:
            raise ExportError(tr("设备 /userdata 剩余空间过小"))

        if self.include_config:
            for tool in ("tar", "unzip"):
                rc, out, _ = sess.exec(f"command -v {tool}", timeout=10)
                if rc != 0:
                    raise ExportError(tr('设备缺少工具: {0}（无法打包配置）').format(tool))
            self._config_estimate_kb = self._config_size_kb()
            need_kb = self._config_estimate_kb + 32 * 1024
            if self._config_estimate_kb and free_kb < need_kb:
                raise ExportError(
                    tr('/userdata 空间不足以打包设备配置：需要约 {0} MB，剩余 {1} MB。请关闭“包含设备配置”后重试。').format(need_kb // 1024, free_kb // 1024))
        return root_dev, size

    def _config_size_kb(self) -> int:
        """Estimate the uncompressed size of the configuration trees."""
        assert self._session
        rc, out, _ = self._session.sudo(
            "du -sk /userdata/.overlay_fs /userdata/local 2>/dev/null "
            "| awk '{s+=$1} END {print s+0}'",
            timeout=180,
        )
        try:
            return int(out.strip() or 0)
        except ValueError:
            return 0

    def _dump(self, cmd: str, dest: Path, size: int,
              rng: tuple[float, float], label: str) -> None:
        assert self._session
        self._p(rng, 0.01, tr('读取 {0}').format(label))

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
                tr('读取 {0} {1}% · {2:.1f} MB/s · 剩余 {3}分{4:02d}秒').format(label, done * 100 // max(1, size), speed, minutes, seconds),
            )

        self._session.download_command(
            cmd, dest, total_size=size, progress=cb, cancel=self._cancel,
            timeout=max(900.0, self.command_timeout),
        )
        got = dest.stat().st_size
        if got <= 0:
            raise ExportError(tr('{0} 导出为空').format(label))
        self._p(rng, 0.99, tr('校验 {0}').format(label))
        self._logmsg(tr('[{0}] {1} 已读取 {2} 字节').format(self.device.ip, label, got))

    def _collect_config(self, work: Path) -> Optional[Path]:
        """Pack /userdata configuration (overlay upper + supervisor state)."""
        if not self.include_config:
            return None
        assert self._session
        sess = self._session
        paths: list[str] = []
        for name in (".overlay_fs", "local"):
            rc, out, _ = sess.sudo(
                f"test -d /userdata/{name} && echo ok", timeout=20)
            if "ok" in out:
                paths.append(name)
        if not paths:
            self._logmsg(
                tr('[{0}] 设备没有可导出的配置目录，已跳过配置打包').format(self.device.ip))
            return None

        remote = "/userdata/.recameralab-config.tar.gz"
        staging = "/userdata/.recameralab-config-src"
        dest = work / CONFIG_NAME
        excluded = (
            ".overlay_fs/.work",
            ".overlay_fs/var/log",
            ".overlay_fs/var/cache",
            ".overlay_fs/var/tmp",
            ".overlay_fs/tmp",
            "local/logs",
            "local/.supervisor_sessions",
        )
        self._p(self.P_CONFIG, 0.01, tr("打包设备配置（/userdata）"))
        self._logmsg(
            tr('[{0}] 正在打包设备配置: {1}（约 {2} MB 未压缩）').format(self.device.ip, list_sep().join(paths), self._config_estimate_kb // 1024))
        # BusyBox tar has no --exclude, so build a hardlink staging tree on
        # the same filesystem (no data copy), delete the excluded paths from
        # the staging links, and archive that.  If hardlinks are unavailable,
        # fall back to a full copy.
        copies = ""
        for name in paths:
            copies += (
                f"rm -rf {staging}/{name}; "
                f"cp -al /userdata/{name} {staging}/ 2>/dev/null || "
                f"{{ rm -rf {staging}/{name}; "
                f"cp -a /userdata/{name} {staging}/ || exit 1; }}; "
            )
        drop = " ".join(f"{staging}/{name}" for name in excluded)
        create = (
            f"rm -rf {staging} {remote}; mkdir -p {staging}; "
            f"{copies} "
            f"rm -rf {drop}; "
            f"tar -czf {remote} -C {staging} . ; "
            f"[ -s {remote} ] && tar -tzf {remote} >/dev/null 2>&1 "
            f"&& stat -c %s {remote}; "
            f"rm -rf {staging}"
        )
        rc, out, err = sess.sudo(
            create, timeout=max(self.command_timeout, 1800.0))
        try:
            total = int(out.strip().splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise ExportError(
                tr('设备配置打包失败: {0}').format((err or out).strip()[-400:])) from exc
        self._logmsg(
            tr('[{0}] 配置归档已生成: {1} MB').format(self.device.ip, total // (1024 * 1024)))

        def cb(done: int, _total: int) -> None:
            self._check_cancel()
            self._p(self.P_CONFIG, min(0.99, done / max(1, total)),
                    tr('读取设备配置 {0}%').format(done * 100 // max(1, total)))

        try:
            sess.download_command(
                f"cat {remote}", dest, total_size=total, progress=cb,
                timeout=1800)
        finally:
            try:
                sess.sudo(f"rm -f {remote}", timeout=60)
            except Exception:
                pass
        if dest.stat().st_size != total:
            raise ExportError(
                tr('配置归档读取不完整: {0} ≠ {1} 字节').format(dest.stat().st_size, total))
        self._p(self.P_CONFIG, 1.0, tr("设备配置打包完成"))
        return dest

    def _pack(self, fip: Path, boot: Path, rootfs: Path,
              version: str, config: Optional[Path] = None) -> FirmwarePackage:
        self._p(self.P_PACK, 0.05, tr("计算镜像校验值"))
        md5_map = {
            "fip.bin": _md5(fip),
            "boot.emmc": _md5(boot),
            "rootfs_ext4.emmc": _md5(rootfs),
        }
        if config is not None and config.is_file():
            md5_map[CONFIG_NAME] = _md5(config)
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
                self._p(self.P_PACK, 0.15, tr("打包 rootfs（约 500 MB）"))
                zf.write(rootfs, "rootfs_ext4.emmc")
                if CONFIG_NAME in md5_map:
                    # The tar.gz is already compressed; storing it avoids a
                    # pointless second compression pass.
                    zf.write(config, CONFIG_NAME, compress_type=zipfile.ZIP_STORED)
                zf.writestr(
                    "md5sum.txt",
                    "".join(f"{md5_map[n]}  {n}\n" for n in md5_map),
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
        pkg.notes = tr('从 {0} 导出于 {1}').format(self.device.ip, time.strftime('%Y-%m-%d %H:%M:%S'))
        self._p(self.P_PACK, 0.97, tr("计算固件包 SHA256"))
        package_sha256(pkg)
        self._p(self.P_PACK, 0.99, tr("打包完成"))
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
        config: Optional[Path] = None
        try:
            self._connect()
            self._p(self.P_PREFLIGHT, 0.4, tr("读取设备信息"))
            root_dev, root_size = self._preflight()
            version = self._version()
            result.version = version
            self._logmsg(tr('[{0}] 固件版本 {1}，根分区 {2}').format(self.device.ip, version, root_dev))
            self._dump(f"head -c {FIP_SIZE} {FIP_PART}", fip, FIP_SIZE, self.P_FIP, "fip")
            self._dump(f"head -c {BOOT_SIZE} {BOOT_PART}", boot, BOOT_SIZE, self.P_BOOT, "boot")
            self._dump(f"head -c {root_size} {root_dev}", rootfs, root_size, self.P_ROOTFS, "rootfs")
            config = self._collect_config(work)
            pkg = self._pack(fip, boot, rootfs, version, config)
            result.package = pkg
            result.ok = True
            if pkg.has_config:
                # The post-reboot check may need the source credentials when
                # the cloned configuration carries its own /etc/shadow.
                save_export_credentials(pkg.id, self.device.user,
                                        self.device.password)
                result.message = tr('导出成功（含设备配置）: {0}').format(Path(pkg.path).name)
            else:
                result.message = tr('导出成功: {0}').format(Path(pkg.path).name)
            self._p((99, 100), 1.0, tr("完成"))
        except ExportError as exc:
            result.ok = False
            result.message = str(exc)
            self._logmsg(tr('[{0}] 导出失败: {1}').format(self.device.ip, exc))
        except SSHError as exc:
            result.ok = False
            result.message = tr('SSH 错误: {0}').format(exc)
        except Exception as exc:  # noqa: BLE001
            result.ok = False
            result.message = tr('未预期错误: {0}').format(exc)
        finally:
            if self._session:
                self._session.close()
            for f in (fip, boot, rootfs, config):
                if f is None:
                    continue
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