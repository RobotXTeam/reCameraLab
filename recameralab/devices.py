"""LAN discovery and device probing for reCamera units."""
from __future__ import annotations

from .i18n import tr

import concurrent.futures as futures
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

import requests

from .ssh import DeviceSession, SSHError


@dataclass
class Device:
    ip: str
    user: str = "recamera"
    password: str = "recamera"
    mac: str = ""
    model: str = ""
    version: str = ""
    sn: str = ""
    online: bool = False
    source: str = "lan"          # lan | usb | manual
    last_seen: float = 0.0
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return self.ip

    def to_dict(self) -> dict:
        return {
            "ip": self.ip,
            "user": self.user,
            "password": self.password,
            "mac": self.mac,
            "model": self.model,
            "version": self.version,
            "sn": self.sn,
            "source": self.source,
            "last_seen": self.last_seen,
            "extra": self.extra,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Device":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


# --------------------------------------------------------------------- network
def _run(cmd: list[str], timeout: float = 8.0) -> str:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout
        ).stdout
    except Exception:
        return ""


def _read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return ""


@dataclass(frozen=True)
class LocalInterface:
    """One IPv4 address on a local network interface."""

    name: str
    ip: str
    prefix: int
    kind: str = "ethernet"       # wifi | ethernet | usb | virtual
    state: str = "unknown"
    mac: str = ""

    @property
    def key(self) -> str:
        return f"{self.name}|{self.ip}"

    @property
    def kind_label(self) -> str:
        return {
            "wifi": "Wi-Fi",
            "ethernet": tr("有线网口"),
            "usb": tr("USB 网口"),
            "virtual": tr("虚拟网卡"),
        }.get(self.kind, tr("网卡"))

    @property
    def short_label(self) -> str:
        return f"{self.kind_label} ({self.name})"

    @property
    def label(self) -> str:
        suffix = ""
        if self.state in ("down", "notpresent", "lowerlayerdown"):
            suffix = tr("（未连接）")
        return f"{self.short_label} {self.ip}/{self.prefix}{suffix}"

    @property
    def is_physical(self) -> bool:
        return self.kind != "virtual"


def _iface_kind(name: str) -> str:
    base = f"/sys/class/net/{name}"
    if os.path.exists(f"{base}/wireless") or os.path.exists(f"{base}/phy80211"):
        return "wifi"
    device = os.path.realpath(f"{base}/device") if os.path.exists(f"{base}/device") else ""
    if "usb" in device.lower() or name.startswith(("enx", "usb", "rndis")):
        return "usb"
    if name.startswith(("wl", "wlan")):
        return "wifi"
    if name.startswith(("en", "eth")):
        return "ethernet"
    return "virtual"


def _iface_kind_cross_platform(name: str) -> str:
    low = name.lower()
    if any(k in low for k in ("wi-fi", "wifi", "wlan", "wireless", "无线")):
        return "wifi"
    if any(k in low for k in ("usb", "rndis", "ncm", "enx")):
        return "usb"
    if any(k in low for k in (
            "vmware", "virtualbox", "vethernet", "hyper-v", "utun", "tun",
            "tap", "vpn", "zerotier", "tailscale", "docker", "bridge")):
        return "virtual"
    if any(k in low for k in ("ethernet", "以太", "local area connection")):
        return "ethernet"
    if low.startswith(("en", "eth")):
        return "ethernet"
    return "virtual"


def _local_interfaces_psutil(psutil_mod=None) -> list[LocalInterface]:
    """Cross-platform interface enumeration for Windows and macOS.

    Windows and macOS do not ship iproute2; psutil is bundled with the
    desktop builds so the same discovery workflow works on all three OSes.
    """
    if psutil_mod is None:
        import psutil as psutil_mod
    try:
        addrs = psutil_mod.net_if_addrs()
        stats = psutil_mod.net_if_stats()
    except Exception:
        return []
    link_family = getattr(psutil_mod, "AF_LINK", object())
    result: list[LocalInterface] = []
    for name, entries in addrs.items():
        kind = _iface_kind_cross_platform(name)
        mac = ""
        for entry in entries:
            if getattr(entry, "family", None) == link_family and entry.address:
                mac = str(entry.address).replace("-", ":").lower()
                break
        for entry in entries:
            if getattr(entry, "family", None) != socket.AF_INET:
                continue
            ip = str(entry.address or "")
            netmask = str(getattr(entry, "netmask", "") or "")
            if not ip or ip.startswith(("127.", "169.254.")):
                continue
            if not netmask:
                continue
            try:
                prefix = ipaddress.IPv4Network(f"0.0.0.0/{netmask}").prefixlen
            except ValueError:
                continue
            if prefix >= 31:
                continue
            up = bool(getattr(stats.get(name), "isup", True))
            result.append(LocalInterface(
                name=name, ip=ip, prefix=prefix, kind=kind,
                state="up" if up else "down", mac=mac))
    order = {"ethernet": 0, "usb": 1, "wifi": 2, "virtual": 3}
    result.sort(key=lambda i: (order.get(i.kind, 9), i.name, i.ip))
    return result


def local_interfaces() -> list[LocalInterface]:
    """Return usable local IPv4 interfaces, one entry per address.

    Loopback, Docker/bridge, Tailscale and /31-or-narrower links are skipped;
    everything else (including VPN adapters) is returned so the UI can offer
    an explicit choice.  Callers may filter with ``is_physical``.
    """
    if sys.platform == "darwin" or sys.platform.startswith("win"):
        return _local_interfaces_psutil()
    out = _run(["ip", "-4", "-o", "addr", "show"])
    seen: set[str] = set()
    result: list[LocalInterface] = []
    for line in out.splitlines():
        m = re.match(r"\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)", line)
        if not m:
            continue
        iface, ip, prefix = m.group(1), m.group(2), int(m.group(3))
        if iface == "lo" or ip.startswith("127."):
            continue
        if prefix >= 31:
            continue
        if iface.startswith(("docker", "br-", "veth", "virbr")):
            continue
        if ip.startswith(("172.17.", "172.18.")):
            continue
        if iface.startswith("tailscale") or ip.startswith("100."):
            continue
        key = f"{iface}|{ip}"
        if key in seen:
            continue
        seen.add(key)
        result.append(LocalInterface(
            name=iface,
            ip=ip,
            prefix=prefix,
            kind=_iface_kind(iface),
            state=_read_text(f"/sys/class/net/{iface}/operstate") or "unknown",
            mac=_read_text(f"/sys/class/net/{iface}/address"),
        ))
    order = {"ethernet": 0, "usb": 1, "wifi": 2, "virtual": 3}
    result.sort(key=lambda i: (order.get(i.kind, 9), i.name, i.ip))
    return result


def scan_targets(ifaces: Iterable[LocalInterface]) -> list[str]:
    """Build the list of host addresses to probe.

    Every interface contributes its own /24 (the local address's /24 when the
    configured prefix is broader), which keeps a scan bounded and practical.
    """
    targets: set[str] = set()
    for iface in ifaces:
        net24 = ipaddress.ip_network(f"{iface.ip}/24", strict=False)
        for host in net24.hosts():
            targets.add(str(host))
        targets.add(iface.ip)
    return sorted(targets, key=lambda s: ipaddress.ip_address(s))


def tcp_open(ip: str, port: int, timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


# ----------------------------------------------------------------------- http
def _session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False  # never send LAN probes through the system proxy
    return s


def http_device_info(ip: str, timeout: float = 2.5) -> Optional[dict]:
    """Return device info from the supervisor HTTP API, if this is a reCamera.

    The returned dict carries a private ``_detect`` key recording which probe
    identified the unit: ``supervisor-api``, ``version-api`` or ``web-page``.
    """
    s = _session()
    base = f"http://{ip}"
    info: dict = {}
    try:
        r = s.get(f"{base}/api/deviceMgr/queryDeviceInfo", timeout=timeout)
        if r.ok:
            try:
                payload = r.json()
                data = payload.get("data")
                if isinstance(data, dict) and data.get("osName"):
                    info.update(data)
                    info["_detect"] = "supervisor-api"
            except ValueError:
                pass
    except requests.RequestException:
        pass

    if not info:
        try:
            r = s.get(f"{base}/api/version", timeout=timeout)
            if r.ok:
                try:
                    payload = r.json()
                    data = payload.get("data")
                    version = ""
                    if isinstance(data, str):
                        version = data
                    elif isinstance(data, dict):
                        version = str(data.get("version") or data.get("osVersion") or "")
                    if version:
                        info["osVersion"] = version
                        info["_detect"] = "version-api"
                except ValueError:
                    pass
        except requests.RequestException:
            pass

    if not info:
        # Fall back to identifying the web page itself.
        try:
            r = s.get(f"{base}/", timeout=timeout)
            body = r.text[:4000].lower() if r.ok else ""
            if "recamera" in body:
                info["osName"] = "reCamera OS"
                info["_detect"] = "web-page"
        except requests.RequestException:
            return None

    return info or None


# ----------------------------------------------------------------------- scan
ProgressCb = Callable[[int, int], None]


def discover(
    extra_ips: Iterable[str] = (),
    workers: int = 96,
    progress: Optional[ProgressCb] = None,
    cancel: Optional[Callable[[], bool]] = None,
    timeout: float = 0.35,
    ifaces: Optional[Iterable[LocalInterface]] = None,
    default_user: str = "recamera",
    default_password: str = "recamera",
) -> list[Device]:
    """Scan the chosen local /24s for reCamera devices.

    A host is considered a reCamera when it answers on port 80 with the
    supervisor API, the version API, or the reCamera web page. Port 22 alone
    is not enough.  ``ifaces`` restricts the scan to the given interfaces;
    when omitted every usable local interface is scanned.  Newly found devices
    are created with ``default_user`` / ``default_password`` so the configured
    default credentials are honoured by subsequent SSH operations.
    """
    chosen = list(ifaces) if ifaces is not None else local_interfaces()
    targets = set(scan_targets(chosen))
    for ip in extra_ips:
        targets.add(ip)
    if ifaces is None:
        # A full scan always includes the USB-NCM gadget address; an explicit
        # interface selection is honoured strictly (the USB interface's own
        # /24 already covers 192.168.42.1 when it is selected).
        targets.add("192.168.42.1")

    ordered = sorted(targets, key=lambda s: ipaddress.ip_address(s))
    total = len(ordered)
    found: dict[str, Device] = {}
    done = 0

    def probe(ip: str) -> Optional[Device]:
        if cancel and cancel():
            return None
        has_80 = tcp_open(ip, 80, timeout)
        if not has_80:
            return None
        info = http_device_info(ip, timeout=4.5)
        if not info:
            return None
        version = str(info.get("osVersion") or info.get("version") or "")
        dev = Device(
            ip=ip,
            user=default_user,
            password=default_password,
            mac=str(info.get("mac") or ""),
            model=str(info.get("type") or info.get("model") or ""),
            version=version,
            sn=str(info.get("sn") or ""),
            online=True,
            source="usb" if ip.startswith("192.168.42.") else "lan",
            last_seen=time.time(),
            extra={
                "osName": info.get("osName", ""),
                "detect": info.pop("_detect", ""),
            },
        )
        return dev

    with futures.ThreadPoolExecutor(max_workers=max(8, workers)) as pool:
        futs = {pool.submit(probe, ip): ip for ip in ordered}
        for fut in futures.as_completed(futs):
            done += 1
            if progress and (done % 5 == 0 or done == total):
                progress(done, total)
            try:
                dev = fut.result()
            except Exception:
                dev = None
            if dev:
                found[dev.ip] = dev
    return sorted(found.values(), key=lambda d: ipaddress.ip_address(d.ip))


# ---------------------------------------------------------------------- probe
def ssh_probe(
    device: Device,
    timeout: float = 15.0,
    password: Optional[str] = None,
) -> dict:
    """Collect authoritative device details over SSH (requires root via sudo)."""
    pw = password if password is not None else device.password
    result: dict = {}
    with DeviceSession(device.ip, device.user, pw, timeout=timeout) as sess:
        result["hostname"] = sess.exec("hostname", timeout=10)[1].strip()
        result["issue"] = sess.read_file("/etc/issue").strip()
        result["kernel"] = sess.exec("uname -r", timeout=10)[1].strip()
        model = sess.read_file("/proc/device-tree/model").strip("\x00 \n")
        if model:
            result["model"] = model
        prov = sess.read_file("/etc/firmware-provenance.json").strip()
        if prov:
            try:
                result["provenance"] = json.loads(prov)
            except ValueError:
                result["provenance"] = {}
        rc, out, _ = sess.exec(
            "curl -s -m 4 http://127.0.0.1/api/version", timeout=12
        )
        if rc == 0 and out.strip():
            try:
                payload = json.loads(out)
                if payload.get("code") == 0:
                    result["api_version"] = str(payload.get("data"))
            except ValueError:
                pass
        rc, out, _ = sess.exec("mountpoint -n /", timeout=10)
        if rc == 0:
            result["root_device"] = out.split()[0]
        rc, out, _ = sess.sudo("fw_printenv use_part_b boot_cnt 2>/dev/null", timeout=20)
        if rc == 0:
            for line in out.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    result.setdefault("bootenv", {})[k] = v
        rc, out, _ = sess.exec("df -k /userdata | tail -1", timeout=10)
        if rc == 0 and out.strip():
            parts = out.split()
            if len(parts) >= 4:
                result["userdata_free_kb"] = int(parts[3])
                result["userdata_total_kb"] = int(parts[1])
        rc, out, _ = sess.exec("ls /dev/mmcblk0p1 /dev/mmcblk0boot0 2>/dev/null", timeout=10)
        result["emmc_parts"] = out.split()
    return result


def quick_version(ip: str, timeout: float = 4.0) -> str:
    info = http_device_info(ip, timeout=timeout)
    if not info:
        return ""
    return str(info.get("osVersion") or info.get("version") or "")


def refresh_statuses(
    devices: Iterable[Device],
    workers: int = 16,
    timeout: float = 3.0,
) -> dict[str, Optional[dict]]:
    """Probe known device IPs without scanning the whole subnet.

    Returns ``{ip: info-or-None}``; None means the unit did not answer.
    """
    items = list(devices)
    if not items:
        return {}

    def probe(dev: Device) -> tuple[str, Optional[dict]]:
        try:
            if tcp_open(dev.ip, 80, timeout=0.6):
                info = http_device_info(dev.ip, timeout=timeout)
                if info:
                    return dev.ip, info
            # The supervisor HTTP service can be down while SSH (and thus
            # flashing) still works — keep such units usable.
            if tcp_open(dev.ip, 22, timeout=0.6):
                return dev.ip, {"_online": "ssh"}
        except Exception:
            pass
        return dev.ip, None

    result: dict[str, Optional[dict]] = {}
    max_workers = max(2, min(workers, len(items)))
    with futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        for ip, info in pool.map(probe, items):
            result[ip] = info
    return result


def http_version_uptime(ip: str, timeout: float = 3.5) -> tuple[str, int]:
    """Return (osVersion, supervisor uptime in ms; -1 when not reported)."""
    s = _session()
    try:
        r = s.get(f"http://{ip}/api/version", timeout=timeout)
        if r.ok:
            payload = r.json()
            data = payload.get("data")
            version = data if isinstance(data, str) else str((data or {}).get("version", ""))
            uptime = int(payload["uptime"]) if "uptime" in payload else -1
            if version:
                return version, uptime
    except (requests.RequestException, ValueError, TypeError, KeyError):
        pass
    # Firmware without /api/version still reports osVersion via device info.
    info = http_device_info(ip, timeout=timeout)
    if info:
        version = str(info.get("osVersion") or info.get("version") or "")
        if version:
            return version, -1
    return "", -1


def wait_until_online(
    ip: str,
    timeout: float = 240.0,
    require_version: Optional[str] = None,
    cancel: Optional[Callable[[], bool]] = None,
) -> tuple[bool, str]:
    """Wait for a device to come back after a reboot.

    Returns (ok, version). A matching version must be observed stably for a
    short window so a first-boot provisioning reboot is not mistaken for the
    final state.
    """
    deadline = time.monotonic() + timeout
    stable_since: Optional[float] = None
    ssh_since: Optional[float] = None
    last_version = ""
    while time.monotonic() < deadline:
        if cancel and cancel():
            return False, last_version
        ssh_up = tcp_open(ip, 22, 0.6)
        online = tcp_open(ip, 80, 0.6) or ssh_up
        if online:
            version, uptime_ms = http_version_uptime(ip)
            if version:
                last_version = version
                match = require_version is None or version == require_version
                # A first boot after a factory reset can reboot once for
                # provisioning; require a settled supervisor (>= 25 s uptime)
                # plus a stable version window before declaring success. Older
                # firmware does not report uptime, so fall back to a longer
                # stable window there.
                settled = uptime_ms >= 25000 if uptime_ms >= 0 else True
                window = 6 if uptime_ms >= 0 else 15
                if match and settled:
                    if stable_since is None:
                        stable_since = time.monotonic()
                    elif time.monotonic() - stable_since >= window:
                        return True, version
                else:
                    stable_since = None
            else:
                stable_since = None
            if not version:
                # Firmware without a version API still counts as online once
                # SSH has been reachable for a while; the post-flash check
                # validates the boot slot and /etc/issue instead.
                if ssh_up:
                    if ssh_since is None:
                        ssh_since = time.monotonic()
                    elif time.monotonic() - ssh_since >= 20:
                        return True, ""
                else:
                    ssh_since = None
        else:
            stable_since = None
            ssh_since = None
        time.sleep(2.5)
    return False, last_version