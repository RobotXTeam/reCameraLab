"""Firmware flashing workflow for reCamera (SG2002) devices.

The procedure mirrors the vendor OTA package layout:

* ``fip.bin``          -> /dev/mmcblk0boot0   (U-Boot / FSBL, 1 MiB area)
* ``boot.emmc``        -> /dev/mmcblk0p1     (kernel + DTB FIT, 8 MiB BOOT)
* ``rootfs_ext4.emmc`` -> inactive rootfs    (p3 or p4, 512 MiB A/B slot)
* ``fw_setenv``        -> switch ``use_part_b`` to the freshly written slot

Every write is read back and MD5-checked against the package manifest before
the boot slot is switched, and the device is only rebooted after all three
images have been verified.  Optional user-data wiping is performed right
before the reboot, so a re-flash yields a factory-clean unit.
"""
from __future__ import annotations

from .i18n import tr

import json
import os
import re
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .config import BACKUP_DIR
from .devices import Device, wait_until_online
from .firmware import UNKNOWN_VERSION, FirmwarePackage, package_sha256
from .ssh import DeviceSession, SSHError

MI = 1024 * 1024
FIP_PART = "/dev/mmcblk0boot0"
BOOT_PART = "/dev/mmcblk0p1"
ROOTFS_A = "/dev/mmcblk0p3"
ROOTFS_B = "/dev/mmcblk0p4"
FIP_SIZE = 1 * MI          # exported/backup size of the FIP area
BOOT_SIZE = 8 * MI         # full BOOT partition

CONFIG_ARCHIVE = "userdata_config.tar.gz"


class FlashError(RuntimeError):
    pass


def pick_reported_version(api_version: str, issue_version: str, expected: str) -> str:
    """Choose the version string shown to the user.

    Official images may expose the vendor baseline in one place and the real
    release in the other (0.2.6 image: /etc/issue=0.2.6, API=0.2.4; the custom
    0.4.13 build: /etc/issue=0.2.4, API=0.4.13). Prefer whichever matches the
    package name, then the API (what the Web UI shows).
    """
    values = [v for v in (api_version, issue_version) if v]
    if expected and expected != UNKNOWN_VERSION and expected in values:
        return expected
    return api_version or issue_version or UNKNOWN_VERSION


@dataclass
class FlashResult:
    ip: str
    ok: bool
    message: str = ""
    version: str = ""
    target_part: str = ""
    elapsed: float = 0.0
    warnings: list[str] = field(default_factory=list)
    warning_codes: list[str] = field(default_factory=list)


ProgressCb = Callable[[float, str], None]
LogCb = Callable[[str], None]


class Flasher:
    # progress ranges (percent)
    P_CONNECT = (0, 3)
    P_PREFLIGHT = (3, 6)
    P_BACKUP = (6, 8)
    P_UPLOAD = (8, 40)
    P_VERIFY_PKG = (40, 44)
    P_ROOTFS = (44, 84)
    P_ROOTFS_VERIFY = (84, 88)
    P_FIP = (88, 90)
    P_BOOT = (90, 92)
    P_ENV = (92, 93)
    P_CONFIG = (93, 96)
    P_WIPE = (93, 96)
    P_REBOOT = (96, 97)
    P_WAIT = (97, 100)

    def __init__(
        self,
        device: Device,
        package: FirmwarePackage,
        wipe_userdata: bool = False,
        keep_backup: bool = True,
        quiesce: bool = True,
        apply_config: bool = True,
        ssh_timeout: float = 15.0,
        command_timeout: float = 900.0,
        progress: Optional[ProgressCb] = None,
        log: Optional[LogCb] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.device = device
        self.package = package
        self.wipe_userdata = wipe_userdata
        self.keep_backup = keep_backup
        self.quiesce = quiesce
        self.apply_config = apply_config and self.has_config
        self.ssh_timeout = ssh_timeout
        self.command_timeout = command_timeout
        self._progress = progress
        self._log = log
        self._cancel = cancel
        self._result = FlashResult(ip=device.ip, ok=False)
        self._session: Optional[DeviceSession] = None
        self._target = ""
        self._root_dev = ""
        self._remote_zip = ""

    @property
    def has_config(self) -> bool:
        return CONFIG_ARCHIVE in (self.package.images or {})

    def _warn(self, code: str, text: str) -> None:
        self._result.warning_codes.append(code)
        self._result.warnings.append(text)

    # ------------------------------------------------------------- helpers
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
            raise FlashError(tr("用户已取消"))

    def _sudo(self, cmd: str, timeout: Optional[float] = None) -> str:
        assert self._session
        rc, out, err = self._session.sudo(
            cmd, timeout=timeout or self.command_timeout
        )
        if rc != 0:
            raise FlashError(tr('设备命令失败: {0}\n{1}').format(cmd, err.strip() or out.strip()))
        return out

    # ---------------------------------------------------------------- steps
    def _connect(self) -> None:
        self._p(self.P_CONNECT, 0.5, tr("连接设备"))
        self._session = DeviceSession(
            self.device.ip,
            self.device.user,
            self.device.password,
            timeout=self.ssh_timeout,
        ).connect()
        self._logmsg(tr('[{0}] SSH 已连接 ({1})').format(self.device.ip, self.device.user))

    def _preflight(self) -> None:
        self._p(self.P_PREFLIGHT, 0.3, tr("检查设备与分区"))
        sess = self._session
        assert sess

        model = sess.read_file("/proc/device-tree/model").strip("\x00 \n")
        if model and "recamera" not in model.lower() and "seeed" not in model.lower():
            raise FlashError(tr('目标不是 reCamera 设备 (model={0!r})').format(model))
        self.device.model = model or self.device.model

        rc, out, _ = sess.exec("mountpoint -n /", timeout=20)
        if rc != 0 or not out.strip():
            raise FlashError(tr("无法确定设备当前根分区"))
        self._root_dev = out.split()[0]
        if self._root_dev not in (ROOTFS_A, ROOTFS_B):
            raise FlashError(tr('未知的根分区: {0}').format(self._root_dev))
        self._target = ROOTFS_B if self._root_dev == ROOTFS_A else ROOTFS_A
        self._result.target_part = self._target
        self._logmsg(
            tr('[{0}] 当前根={1} → 写入 {2}').format(self.device.ip, self._root_dev, self._target)
        )

        for dev in (FIP_PART, BOOT_PART, self._target, "/dev/mmcblk0p6"):
            rc, out, _ = sess.sudo(f"test -b {dev} && echo ok", timeout=20)
            if "ok" not in out:
                raise FlashError(tr('缺少设备节点 {0}').format(dev))

        # Partition capacity checks
        rootfs_size = self.package.image("rootfs_ext4.emmc").size
        rc, out, _ = sess.sudo(f"blockdev --getsize64 {self._target}", timeout=20)
        try:
            target_size = int(out.strip())
        except ValueError as exc:
            raise FlashError(tr("无法读取目标分区容量")) from exc
        if rootfs_size > target_size:
            raise FlashError(
                tr('固件 rootfs {0} 字节大于目标分区 {1} 字节').format(rootfs_size, target_size)
            )

        rc, out, _ = sess.exec("df -k /userdata | tail -1", timeout=20)
        try:
            free_kb = int(out.split()[3])
        except (ValueError, IndexError) as exc:
            raise FlashError(tr("无法读取 /userdata 剩余空间")) from exc
        need_kb = self.package.size // 1024 + 64 * 1024
        if self.apply_config:
            # The ZIP stays on /userdata while the config archive is expanded
            # into a staging directory, so reserve room for both.
            cfg = (self.package.images or {}).get(CONFIG_ARCHIVE) or {}
            need_kb += int(cfg.get("size") or 0) * 5 // 1024
        if free_kb < need_kb:
            raise FlashError(
                tr('/userdata 空间不足: 需要 {0} MB，剩余 {1} MB').format(need_kb // 1024, free_kb // 1024)
            )
        tools = ["unzip", "md5sum", "dd", "fw_setenv"]
        if self.apply_config:
            tools.append("tar")
        for tool in tools:
            rc, out, _ = sess.exec(f"command -v {tool}", timeout=10)
            if rc != 0:
                raise FlashError(tr('设备缺少工具: {0}').format(tool))

    def _pause_apps(self) -> None:
        """Stop the camera app / supervisor while flashing.

        They are the main CPU consumers on a stock unit; stopping them roughly
        doubles SSH throughput. Everything is restored by the reboot.
        """
        if not self.quiesce:
            return
        self._p(self.P_PREFLIGHT, 0.8, tr("暂停设备应用"))
        try:
            self._sudo(
                "for s in S93sscma-supervisor; do "
                "[ -x /etc/init.d/$s ] && /etc/init.d/$s stop >/dev/null 2>&1; done; "
                "killall -q yolo26-detector sscma-node node 2>/dev/null; true",
                timeout=60,
            )
            self._logmsg(tr('[{0}] 已暂停设备应用，释放 CPU').format(self.device.ip))
        except Exception as exc:
            self._warn("pause-apps", tr('暂停设备应用失败: {0}').format(exc))

    def _backup(self) -> None:
        if not self.keep_backup:
            return
        self._p(self.P_BACKUP, 0.2, tr("备份原机 fip / boot"))
        assert self._session
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = BACKUP_DIR / f"{self.device.ip}-{stamp}"
        dest.mkdir(parents=True, exist_ok=True)
        try:
            self._session.download_command(
                f"head -c {FIP_SIZE} {FIP_PART}",
                dest / "fip.bin",
                total_size=FIP_SIZE,
                timeout=120,
            )
            self._session.download_command(
                f"head -c {BOOT_SIZE} {BOOT_PART}",
                dest / "boot.emmc",
                total_size=BOOT_SIZE,
                timeout=180,
            )
            rc, out, _ = self._session.sudo("fw_printenv", timeout=30)
            (dest / "fw_env.txt").write_text(out or "", "utf-8")
            (dest / "meta.json").write_text(
                json.dumps(
                    {
                        "ip": self.device.ip,
                        "user": self.device.user,
                        "package": self.package.name,
                        "version_before": self.device.version,
                        "root_device": self._root_dev,
                        "time": stamp,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                "utf-8",
            )
            self._logmsg(tr('[{0}] 原机 fip/boot 已备份到 {1}').format(self.device.ip, dest))
        except Exception as exc:  # backup is best-effort, never block a flash
            self._warn("backup", tr('备份原机固件失败: {0}').format(exc))
            self._logmsg(tr('[{0}] 警告: 备份失败 {1}').format(self.device.ip, exc))

    def _upload(self) -> None:
        self._p(self.P_UPLOAD, 0.0, tr("上传固件包"))
        assert self._session
        remote = "/userdata/.recameralab-upload.zip"
        total = max(1, self.package.size)

        def cb(done: int, _total: int) -> None:
            self._p(self.P_UPLOAD, min(0.99, done / total), tr('上传固件包 {0}%').format(done * 100 // total))

        self._session.upload_stream(
            self.package.path, remote, progress=cb, cancel=self._cancel,
            timeout=self.command_timeout,
        )
        self._p(self.P_UPLOAD, 1.0, tr("上传完成"))
        self._remote_zip = remote

    def _verify_package(self) -> None:
        self._p(self.P_VERIFY_PKG, 0.3, tr("校验固件包"))
        assert self._session
        if not self.package.sha256:
            self._logmsg(
                tr('[{0}] 固件包缺少 SHA256 记录，正在本地补算…').format(self.device.ip))
            try:
                package_sha256(self.package)
            except OSError as exc:
                raise FlashError(tr('无法计算固件包 SHA256: {0}').format(exc)) from exc
            self._logmsg(
                tr('[{0}] SHA256 {1}… 已补算').format(self.device.ip, self.package.sha256[:12]))
        device_sha = self._session.file_sha256(
            self._remote_zip, timeout=self.command_timeout
        )
        if device_sha.lower() != self.package.sha256.lower():
            raise FlashError(
                tr('固件包传输校验失败 (设备 {0}… ≠ 本地 {1}…)').format(device_sha[:12], self.package.sha256[:12])
            )

    def _write_image_from_zip(self, entry: str, part: str, size: int, md5: str,
                              rng: tuple[float, float], label: str) -> None:
        assert self._session
        self._p(rng, 0.0, tr('写入 {0}').format(label))
        cmd = (
            f"unzip -p {shlex.quote(self._remote_zip)} {shlex.quote(entry)} "
            f"| dd of={shlex.quote(part)} bs=1M conv=fsync status=progress"
        )
        last = 0.0
        buf = b""

        def on_err(chunk: bytes) -> None:
            nonlocal buf, last
            buf += chunk
            now = time.monotonic()
            if now - last < 0.2:
                return
            last = now
            text = buf.decode("utf-8", "replace")
            matches = re.findall(r"(\d+)\s+bytes", text)
            if matches:
                done = int(matches[-1])
                self._p(rng, min(0.99, done / max(1, size)), f"{label} {done * 100 // max(1, size)}%")
            buf = buf[-4096:]

        rc, out, err = self._session.sudo_stream(
            cmd, on_stderr=on_err, timeout=self.command_timeout, cancel=self._cancel
        )
        if rc != 0:
            raise FlashError(tr('写入 {0} 失败: {1}').format(label, err.strip()[-400:]))
        counts = re.findall(r"(\d+)\s+bytes", err)
        written = int(counts[-1]) if counts else 0
        if written < size:
            raise FlashError(
                tr('写入 {0} 数据不足: 实际 {1} 字节，预期 {2} 字节（固件包读取失败）').format(label, written, size)
            )

        self._p(rng, 0.99, tr('校验 {0}').format(label))
        actual = self._session.file_md5_of_device(part, size, timeout=self.command_timeout)
        if actual.lower() != md5.lower():
            raise FlashError(tr('{0} 校验失败: {1} ≠ {2}').format(label, actual, md5))
        self._p(rng, 1.0, tr('{0} 完成').format(label))

    def _require_remote_zip(self) -> None:
        assert self._session
        rc, out, _ = self._session.exec(
            f"test -f {shlex.quote(self._remote_zip)} && echo ok", timeout=15
        )
        if "ok" not in out:
            raise FlashError(tr("设备上的固件包不存在，已中止写入（未修改任何分区）"))

    def _write_fip(self) -> None:
        self._require_remote_zip()
        img = self.package.image("fip.bin")
        self._p(self.P_FIP, 0.2, tr("写入 fip.bin"))
        self._sudo(f"echo 0 > /sys/block/mmcblk0boot0/force_ro")
        try:
            self._write_image_from_zip(
                "fip.bin", FIP_PART, img.size, img.md5, self.P_FIP, "fip.bin"
            )
        finally:
            self._sudo(f"echo 1 > /sys/block/mmcblk0boot0/force_ro")

    def _write_boot(self) -> None:
        self._require_remote_zip()
        img = self.package.image("boot.emmc")
        self._write_image_from_zip(
            "boot.emmc", BOOT_PART, img.size, img.md5, self.P_BOOT, "boot.emmc"
        )

    def _write_rootfs(self) -> None:
        img = self.package.image("rootfs_ext4.emmc")
        self._write_image_from_zip(
            "rootfs_ext4.emmc", self._target, img.size, img.md5,
            self.P_ROOTFS, "rootfs"
        )

    def _cleanup_upload(self) -> None:
        try:
            self._sudo(f"rm -f {shlex.quote(self._remote_zip)}", timeout=60)
        except Exception as exc:
            self._warn("cleanup-upload", tr('清理上传包失败: {0}').format(exc))

    def _switch_slot(self) -> None:
        self._p(self.P_ENV, 0.3, tr("切换启动分区"))
        part_b = "0" if self._target == ROOTFS_A else "1"
        self._sudo(
            f"fw_setenv use_part_b {part_b}; "
            f"fw_setenv boot_cnt 0; "
            f"fw_setenv boot_failed_limits 5; "
            f"fw_setenv boot_rollback"
        )
        out = self._sudo("fw_printenv use_part_b boot_cnt", timeout=30)
        if f"use_part_b={part_b}" not in out:
            raise FlashError(tr('启动分区切换未生效: {0}').format(out.strip()))
        self._logmsg(tr('[{0}] 启动分区已切换到 {1} (use_part_b={2})').format(self.device.ip, self._target, part_b))

    def _wipe_pre(self) -> None:
        """Clear user files before any image is written.

        ``/userdata/.overlay_fs`` is deliberately kept until the very end:
        it is the live overlayfs upper backing /etc, /usr and /home, so
        deleting it mid-session can destabilise the running system.  Every
        other user-data entry is removed now, before the upload/write phase.
        """
        if not self.wipe_userdata:
            return
        self._p(self.P_WIPE, 0.15, tr("烧录前清空用户数据"))
        cmd = (
            "for entry in /userdata/* /userdata/.[!.]*; do "
            "[ -e \"$entry\" ] || [ -L \"$entry\" ] || continue; "
            "case \"$entry\" in "
            "/userdata/.overlay_fs|/userdata/.swapfile|/userdata/ko-backup|"
            "/userdata/lost+found|/userdata/.upgrade|/userdata/local) continue;; "
            "esac; rm -rf \"$entry\"; done; sync; true"
        )
        self._sudo(cmd, timeout=300)
        self._logmsg(tr('[{0}] 烧录前用户数据已清空（保留运行中的 overlay）').format(self.device.ip))

    def _wipe_full(self) -> None:
        """Factory reset: drop the overlay and all remaining /userdata data."""
        if not self.wipe_userdata:
            return
        self._p(self.P_WIPE, 0.75, tr("恢复出厂状态"))
        self._sudo("swapoff -a 2>/dev/null; true", timeout=60)
        self._sudo(
            "rm -rf /userdata/* /userdata/.[!.]* 2>/dev/null; sync; true",
            timeout=300,
        )
        out = self._sudo("ls -A /userdata | tr '\\n' ' '", timeout=30)
        self._logmsg(tr('[{0}] 用户数据已清空: [{1}]').format(self.device.ip, out.strip()))

    def _wipe_remaining(self) -> None:
        """Complete a wipe when the firmware configuration must be kept.

        Top-level user files were removed before the upload and the exported
        configuration replaced the overlay/state, so only auxiliary system
        data (swap file, driver backups, upgrade staging) is left to remove.
        """
        if not self.wipe_userdata:
            return
        self._p(self.P_WIPE, 0.9, tr("清理残余用户数据"))
        self._sudo("swapoff -a 2>/dev/null; true", timeout=60)
        self._sudo(
            "rm -rf /userdata/.swapfile /userdata/ko-backup "
            "/userdata/.upgrade 2>/dev/null; sync; true",
            timeout=120,
        )

    def _apply_config(self) -> None:
        """Restore the exported device configuration from the firmware package.

        The archive is extracted and validated in a staging directory before
        the old overlay/config is touched, so a corrupt archive cannot leave
        the unit without configuration.
        """
        if not self.apply_config:
            return
        assert self._session
        staging = "/userdata/.recameralab-config"
        self._p(self.P_CONFIG, 0.05, tr("应用固件内置配置"))
        cmd = (
            f"rm -rf {staging} && mkdir -p {staging} && "
            f"unzip -p {shlex.quote(self._remote_zip)} {CONFIG_ARCHIVE} "
            f"| tar -xzf - -C {staging} && "
            f"( [ -d {staging}/.overlay_fs ] || [ -d {staging}/local ] )"
        )
        rc, out, err = self._session.sudo(cmd, timeout=self.command_timeout)
        if rc != 0:
            raise FlashError(
                tr('固件包内的配置归档无法解压: {0}').format((err or out).strip()[-400:]))
        self._p(self.P_CONFIG, 0.7, tr("替换设备配置"))
        # Only replace a directory the archive actually carries; a partial
        # archive must never leave the target without its existing config.
        cmd = (
            f"if [ -d {staging}/.overlay_fs ]; then "
            f"rm -rf /userdata/.overlay_fs; mv {staging}/.overlay_fs /userdata/.overlay_fs; fi; "
            f"if [ -d {staging}/local ]; then "
            f"rm -rf /userdata/local; mv {staging}/local /userdata/local; fi; "
            f"rm -rf /userdata/.upgrade {staging}; sync; true"
        )
        self._sudo(cmd, timeout=300)
        out = self._sudo("ls -A /userdata | tr '\\n' ' '", timeout=30)
        self._logmsg(
            tr('[{0}] 已应用固件内置配置（与导出设备一致）: [{1}]').format(self.device.ip, out.strip()))

    def _reboot(self) -> None:
        self._p(self.P_REBOOT, 0.3, tr("重启设备"))
        assert self._session
        try:
            self._session.sudo("sync; sleep 1; reboot -f", timeout=20)
        except Exception:
            pass  # connection drop is expected
        self._logmsg(tr('[{0}] 已下发重启命令').format(self.device.ip))

    def _wait(self) -> str:
        self._p(self.P_WAIT, 0.2, tr("等待设备重新上线"))
        # The supervisor's /api/version can lag the OS version (official
        # builds report the vendor package baseline, e.g. 0.2.4 inside the
        # 0.2.6 release), so wait for a settled device and verify the boot
        # slot afterwards instead of gating on the reported string.
        ok, version = wait_until_online(
            self.device.ip,
            timeout=300,
            require_version=None,
            cancel=self._cancel,
        )
        if not ok:
            raise FlashError(tr("等待设备上线超时（设备未在 300 秒内恢复）"))
        self._logmsg(tr('[{0}] 设备已上线，上报版本 {1}').format(self.device.ip, version))
        return version

    def _postcheck(self, version: str) -> str:
        """Verify the device really booted the freshly written slot.

        Returns the OS version reported by /etc/issue when available. A slot
        mismatch is fatal (the unit rolled back); a version string mismatch is
        only a warning because vendor packages embed an older internal version.
        """
        sess = None
        from .config import load_export_credentials

        users = [self.device.user]
        for user in ("recamera", "root"):
            if user not in users:
                users.append(user)
        passwords = [self.device.password, "recamera"]
        exported = load_export_credentials(self.package.id)
        if exported:
            for user, password in exported:
                if user not in users:
                    users.append(user)
                if password not in passwords:
                    passwords.append(password)
        candidates: list[tuple[str, str]] = []
        for user in users:
            for password in passwords:
                if (user, password) not in candidates:
                    candidates.append((user, password))
        last_error: Exception | None = None
        for index, (user, password) in enumerate(candidates):
            # The original credential pair gets a second chance; fallbacks are
            # tried once so a wrong password cannot stall the post-check.
            for _attempt in range(2 if index == 0 else 1):
                try:
                    sess = DeviceSession(
                        self.device.ip, user, password,
                        timeout=self.ssh_timeout,
                    ).connect()
                    if (user, password) != (self.device.user, self.device.password):
                        self.device.user = user
                        self.device.password = password
                        if password == "recamera" and user == "recamera":
                            self._warn(
                                "password-reset",
                                tr("烧录后密码已恢复为出厂默认 recamera"))
                        else:
                            self._warn(
                                "credentials-updated",
                                tr('烧录后使用固件配置中的登录凭据（用户 {0}）').format(user))
                    break
                except SSHError as exc:
                    last_error = exc
                    time.sleep(3)
            if sess is not None:
                break
        if sess is None:
            self._warn(
                "postcheck-unverified",
                tr('重启后无法复核（{0}），已按上线状态判定').format(last_error or tr('SSH 连接失败')))
            return version
        try:
            rc, out, _ = sess.exec("mountpoint -n /", timeout=20)
            root_dev = out.split()[0] if out.strip() else ""
            if root_dev and root_dev != self._target:
                raise FlashError(
                    tr('设备启动到了 {0}，不是新写入的 {1}（A/B 槽已回滚，烧录未生效）').format(root_dev, self._target)
                )
            rc, out, _ = sess.exec("cat /etc/issue", timeout=10)
            issue = out.strip()
            issue_version = ""
            parts = issue.split()
            if len(parts) >= 2 and parts[0].lower().startswith("recamera"):
                issue_version = parts[1]
            self._logmsg(
                tr('[{0}] 复核：根分区 {1}，issue {2}').format(self.device.ip, root_dev, issue or '?'))
            expected = self.package.version
            if (expected and expected != UNKNOWN_VERSION
                    and expected not in (version, issue_version)):
                self._warn(
                    "version-mismatch",
                    tr('设备上报版本 {0} / issue {1} 与包名 {2} 不一致（厂商内部版本号），已确认运行在新分区').format(version, issue_version or '?', expected))
            return pick_reported_version(version, issue_version, expected)
        finally:
            sess.close()

    # ------------------------------------------------------------------ run
    def run(self) -> FlashResult:
        started = time.monotonic()
        try:
            self._connect()
            self._preflight()
            self._pause_apps()
            # User data is cleared before the upload/write phase; the live
            # overlay upper is dropped at the very end (right before the new
            # firmware boots) to keep the running system stable.
            self._wipe_pre()
            self._backup()
            self._upload()
            self._verify_package()
            # Big, slot-isolated image first; the shared boot/fip chunks go
            # last so the "new kernel + old rootfs" window is only seconds.
            self._write_rootfs()
            self._write_fip()
            self._write_boot()
            # Apply the packaged configuration while the ZIP is still on the
            # device, then drop the upload.  A factory wipe removes everything
            # (including the ZIP), so it runs after the upload cleanup; when a
            # configuration was applied, only the auxiliary data is wiped.
            if self.apply_config:
                self._apply_config()
            self._cleanup_upload()
            if self.wipe_userdata:
                if self.apply_config:
                    self._wipe_remaining()
                else:
                    self._wipe_full()
            self._switch_slot()
            self._reboot()
            version = self._wait()
            version = self._postcheck(version) or version
            self._result.ok = True
            self._result.version = version
            self._result.message = tr("烧录成功")
            self._p((99, 100), 1.0, tr("完成"))
        except FlashError as exc:
            self._result.ok = False
            self._result.message = str(exc)
            self._logmsg(tr('[{0}] 失败: {1}').format(self.device.ip, exc))
        except SSHError as exc:
            self._result.ok = False
            self._result.message = tr('SSH 错误: {0}').format(exc)
            self._logmsg(tr('[{0}] 失败: {1}').format(self.device.ip, exc))
        except Exception as exc:  # noqa: BLE001 - report every failure in the UI
            self._result.ok = False
            self._result.message = tr('未预期错误: {0}').format(exc)
            self._logmsg(tr('[{0}] 失败: {1}').format(self.device.ip, exc))
        finally:
            if self._session:
                self._session.close()
            self._result.elapsed = time.monotonic() - started
        return self._result