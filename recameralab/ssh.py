"""SSH / SFTP transport for reCamera devices.

Only password authentication is used: the factory images expose the
``recamera`` account with password authentication and no pre-installed keys.
"""
from __future__ import annotations

from .i18n import tr

import logging
import os
import shlex
import socket
import time
from pathlib import Path
from typing import Callable, Optional

import paramiko

# A reboot drops the transport; paramiko logs that traceback at ERROR level
# through the root logger, which pollutes the CLI/UI log with noise.
logging.getLogger("paramiko").setLevel(logging.CRITICAL)


class SSHError(RuntimeError):
    pass


PROGRESS = Callable[[int, int], None]  # (done_bytes, total_bytes)


class DeviceSession:
    """A single SSH connection to one reCamera device."""

    def __init__(
        self,
        host: str,
        user: str = "recamera",
        password: str = "recamera",
        port: int = 22,
        timeout: float = 15.0,
    ) -> None:
        self.host = host
        self.user = user
        self.password = password
        self.port = port
        self.timeout = timeout
        self.client: Optional[paramiko.SSHClient] = None
        self.sftp: Optional[paramiko.SFTPClient] = None

    # ------------------------------------------------------------------ conn
    def connect(self) -> "DeviceSession":
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                hostname=self.host,
                port=self.port,
                username=self.user,
                password=self.password,
                timeout=self.timeout,
                banner_timeout=self.timeout,
                auth_timeout=self.timeout,
                allow_agent=False,
                look_for_keys=False,
            )
        except paramiko.AuthenticationException as exc:
            raise SSHError(tr("用户名或密码错误")) from exc
        except (socket.timeout, OSError) as exc:
            raise SSHError(tr('无法连接设备 {0}: {1}').format(self.host, exc)) from exc
        except paramiko.SSHException as exc:
            raise SSHError(tr('SSH 协商失败: {0}').format(exc)) from exc
        self.client = client
        try:
            self.sftp = client.open_sftp()
        except paramiko.SSHException:
            self.sftp = None
        return self

    def close(self) -> None:
        try:
            if self.sftp:
                self.sftp.close()
        except Exception:
            pass
        try:
            if self.client:
                self.client.close()
        except Exception:
            pass
        self.sftp = None
        self.client = None

    def __enter__(self) -> "DeviceSession":
        return self.connect()

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ exec
    def exec(
        self,
        cmd: str,
        timeout: float = 120.0,
        check: bool = False,
    ) -> tuple[int, str, str]:
        """Run a command as the login user."""
        if not self.client:
            raise SSHError(tr("SSH 未连接"))
        stdin, stdout, stderr = self.client.exec_command(cmd, timeout=timeout)
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        rc = stdout.channel.recv_exit_status()
        if check and rc != 0:
            raise SSHError(tr('命令失败 ({0}): {1}\n{2}').format(rc, cmd, err.strip() or out.strip()))
        return rc, out, err

    def sudo(
        self,
        cmd: str,
        timeout: float = 600.0,
        check: bool = False,
    ) -> tuple[int, str, str]:
        """Run a command through ``sudo -S`` using the login password."""
        if not self.client:
            raise SSHError(tr("SSH 未连接"))
        full = "sudo -S -p '' sh -c " + shlex.quote(cmd)
        stdin, stdout, stderr = self.client.exec_command(full, timeout=timeout)
        try:
            stdin.write(self.password + "\n")
            stdin.flush()
        except Exception:
            pass
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        rc = stdout.channel.recv_exit_status()
        if check and rc != 0:
            raise SSHError(tr('sudo 命令失败 ({0}): {1}\n{2}').format(rc, cmd, err.strip() or out.strip()))
        return rc, out, err

    def has_sudo(self) -> bool:
        try:
            rc, out, _ = self.sudo("id -u", timeout=20)
            return rc == 0 and out.strip() == "0"
        except Exception:
            return False

    def sudo_stream(
        self,
        cmd: str,
        on_stderr: Optional[Callable[[bytes], None]] = None,
        timeout: float = 900.0,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> tuple[int, str, str]:
        """Run a root command and stream its stderr chunks as they arrive.

        ``dd status=progress`` writes to stderr, so this lets the UI show
        byte-level progress while a multi-hundred-MB image is written.
        """
        if not self.client:
            raise SSHError(tr("SSH 未连接"))
        full = "sudo -S -p '' sh -c " + shlex.quote(cmd)
        stdin, stdout, stderr = self.client.exec_command(full, timeout=timeout)
        try:
            stdin.write(self.password + "\n")
            stdin.flush()
        except Exception:
            pass
        ch = stdout.channel
        ch.settimeout(1.0)
        out_parts: list[str] = []
        err_parts: list[bytes] = []
        while True:
            if cancel and cancel():
                try:
                    ch.close()
                except Exception:
                    pass
                raise SSHError(tr("用户已取消"))
            progressed = False
            try:
                if ch.recv_ready():
                    data = ch.recv(65536)
                    if data:
                        out_parts.append(data.decode("utf-8", "replace"))
                        progressed = True
                if ch.recv_stderr_ready():
                    data = ch.recv_stderr(65536)
                    if data:
                        if on_stderr:
                            on_stderr(data)
                        err_parts.append(data)
                        progressed = True
            except socket.timeout:
                pass
            if ch.exit_status_ready() and not ch.recv_ready() and not ch.recv_stderr_ready():
                break
            if not progressed:
                time.sleep(0.05)
        rc = ch.recv_exit_status()
        return rc, "".join(out_parts), b"".join(err_parts).decode("utf-8", "replace")

    # ------------------------------------------------------------------- sftp
    def upload(
        self,
        local: str | Path,
        remote: str,
        progress: Optional[PROGRESS] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> None:
        if not self.sftp:
            raise SSHError(tr("SFTP 不可用"))
        local = str(local)
        total = os.path.getsize(local)

        def _cb(done: int, _total: int) -> None:
            if cancel and cancel():
                raise SSHError(tr("用户已取消"))
            if progress:
                progress(done, total)

        self.sftp.put(local, remote, callback=_cb, confirm=True)

    def upload_stream(
        self,
        local: str | Path,
        remote: str,
        progress: Optional[PROGRESS] = None,
        cancel: Optional[Callable[[], bool]] = None,
        timeout: float = 3600.0,
    ) -> int:
        """Upload through an SSH exec channel (``cat > remote``).

        Paramiko's SFTP client is ACK-bound and much slower on these small
        SoCs; a raw exec channel sustains several times the throughput.
        """
        if not self.client:
            raise SSHError(tr("SSH 未连接"))
        local = str(local)
        total = os.path.getsize(local)
        cmd = "cat > " + shlex.quote(remote)
        stdin, stdout, stderr = self.client.exec_command(cmd, timeout=timeout)
        written = 0
        try:
            with open(local, "rb") as fh:
                while True:
                    if cancel and cancel():
                        raise SSHError(tr("用户已取消"))
                    chunk = fh.read(256 * 1024)
                    if not chunk:
                        break
                    stdin.write(chunk)
                    stdin.flush()
                    written += len(chunk)
                    if progress:
                        progress(written, total)
        finally:
            try:
                stdin.channel.shutdown_write()
            except Exception:
                pass
        rc = stdout.channel.recv_exit_status()
        err = stderr.read().decode("utf-8", "replace")
        if rc != 0:
            raise SSHError(tr('上传失败 ({0}): {1}').format(rc, err.strip()))
        if progress:
            progress(total, total)
        return written

    def download(
        self,
        remote: str,
        local: str | Path,
        progress: Optional[PROGRESS] = None,
        cancel: Optional[Callable[[], bool]] = None,
        total_size: Optional[int] = None,
    ) -> None:
        if not self.sftp:
            raise SSHError(tr("SFTP 不可用"))
        local = str(local)
        if total_size is None:
            try:
                total_size = self.sftp.stat(remote).st_size
            except Exception:
                total_size = 0

        def _cb(done: int, _total: int) -> None:
            if cancel and cancel():
                raise SSHError(tr("用户已取消"))
            if progress:
                progress(done, total_size or _total)

        self.sftp.get(remote, local, callback=_cb)

    def download_command(
        self,
        cmd: str,
        local: str | Path,
        total_size: int = 0,
        progress: Optional[PROGRESS] = None,
        cancel: Optional[Callable[[], bool]] = None,
        timeout: float = 900.0,
    ) -> int:
        """Stream the stdout of a root command into a local file.

        Used to dump raw eMMC partitions without staging them on the device.
        """
        if not self.client:
            raise SSHError(tr("SSH 未连接"))
        full = "sudo -S -p '' sh -c " + shlex.quote(cmd)
        stdin, stdout, stderr = self.client.exec_command(full, timeout=timeout)
        try:
            stdin.write(self.password + "\n")
            stdin.flush()
        except Exception:
            pass
        written = 0
        local = str(local)
        last_emit = 0.0
        with open(local, "wb") as fh:
            while True:
                if cancel and cancel():
                    raise SSHError(tr("用户已取消"))
                chunk = stdout.channel.recv(262144)
                if not chunk:
                    break
                fh.write(chunk)
                written += len(chunk)
                now = time.monotonic()
                if progress and (now - last_emit > 0.15):
                    progress(written, total_size or written)
                    last_emit = now
        if progress:
            progress(written, total_size or written)
        rc = stdout.channel.recv_exit_status()
        err = stderr.read().decode("utf-8", "replace")
        if rc != 0:
            raise SSHError(tr('设备读取失败 ({0}): {1}').format(rc, err.strip()))
        return written

    # ------------------------------------------------------------------- misc
    def read_file(self, path: str) -> str:
        rc, out, err = self.exec(f"cat {shlex.quote(path)} 2>/dev/null", timeout=20)
        return out if rc == 0 else ""

    def file_sha256(self, path: str, timeout: float = 900.0) -> str:
        rc, out, err = self.exec(
            f"sha256sum {shlex.quote(path)} 2>/dev/null", timeout=timeout
        )
        if rc != 0 or not out.strip():
            raise SSHError(tr('设备端校验失败: {0}').format(err.strip()))
        return out.split()[0]

    def file_md5_of_device(self, dev: str, size: int, timeout: float = 900.0) -> str:
        rc, out, err = self.sudo(
            f"head -c {int(size)} {shlex.quote(dev)} | md5sum", timeout=timeout
        )
        if rc != 0 or not out.strip():
            raise SSHError(tr('读取 {0} 校验失败: {1}').format(dev, err.strip()))
        return out.split()[0]