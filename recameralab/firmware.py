"""Firmware packages: local import, validation, export indexing, GitHub sync."""
from __future__ import annotations

from .i18n import tr

import hashlib
import json
import re
import threading
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Optional

import requests

from .config import FIRMWARE_DIR, LIBRARY_FILE, load_json, save_json

IMAGE_NAMES = ("fip.bin", "boot.emmc", "rootfs_ext4.emmc")
UNKNOWN_VERSION = "未知"
CONFIG_NAME = "userdata_config.tar.gz"
VERSION_RE = re.compile(r"(\d+\.\d+\.\d+)")

# GitHub 固件列表的最小适配版本。烧录器靠源固件里的 sudo 提权、fw_setenv 切槽、
# sscma-supervisor 暂停应用；这些工具自 0.0.4（2024-09-19）起才齐全（实测 rootfs：
# 0.0.1–0.0.3 无 sudo，0.0.4 起 sudo/fw_setenv/fw_printenv/S93sscma-supervisor 均在）。
# 低于此版本的官方包不适配，列表里直接隐藏。改阈值即改这里。
MIN_GITHUB_VERSION = "0.0.4"


def _version_tuple(v: str):
    m = VERSION_RE.search(v or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


class FirmwareError(RuntimeError):
    pass


@dataclass
class FirmwareImage:
    name: str
    size: int
    md5: str = ""


@dataclass
class FirmwarePackage:
    id: str
    name: str
    path: str
    version: str
    kind: str                 # ota | full | export
    source: str               # local | github | export
    size: int
    sha256: str = ""
    images: dict = field(default_factory=dict)  # name -> {size, md5}
    added_at: float = 0.0
    notes: str = ""

    # ------------------------------------------------------------------ io
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "FirmwarePackage":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})

    @property
    def exists(self) -> bool:
        return Path(self.path).is_file()

    @property
    def has_config(self) -> bool:
        return CONFIG_NAME in (self.images or {})

    def image(self, name: str) -> FirmwareImage:
        raw = self.images.get(name)
        if not raw:
            raise FirmwareError(tr('固件包缺少 {0}').format(name))
        return FirmwareImage(**raw)


# ------------------------------------------------------------------ parsing
def _version_from_name(name: str) -> str:
    m = VERSION_RE.search(name)
    return m.group(1) if m else UNKNOWN_VERSION


def _sha256_file(path: Path, progress: Optional[Callable[[int, int], None]] = None) -> str:
    h = hashlib.sha256()
    total = path.stat().st_size
    done = 0
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
            done += len(chunk)
            if progress and done % (8 * 1024 * 1024) < 1024 * 1024:
                progress(done, total)
    if progress:
        progress(total, total)
    return h.hexdigest()


def _md5_zip_entry(zf: zipfile.ZipFile, name: str) -> str:
    h = hashlib.md5()
    with zf.open(name) as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def inspect_package(path: str | Path, source: str = "local") -> FirmwarePackage:
    """Validate a firmware zip and return its metadata.

    Accepts both the OTA package (``md5sum.txt`` + three images) and the
    factory full-image zip (``META/`` + three images, hashes computed locally).
    """
    p = Path(path)
    if not p.is_file():
        raise FirmwareError(tr('文件不存在: {0}').format(p))
    if not zipfile.is_zipfile(p):
        raise FirmwareError(tr("不是有效的 ZIP 固件包"))
    try:
        zf = zipfile.ZipFile(p)
    except zipfile.BadZipFile as exc:
        raise FirmwareError(tr('固件包损坏: {0}').format(exc)) from exc

    names = set(zf.namelist())
    missing = [n for n in IMAGE_NAMES if n not in names]
    if missing:
        raise FirmwareError(tr("固件包缺少镜像: ") + ", ".join(missing))

    md5_map: dict[str, str] = {}
    if "md5sum.txt" in names:
        kind = "ota"
        text = zf.read("md5sum.txt").decode("utf-8", "replace")
        known_images = set(IMAGE_NAMES) | {CONFIG_NAME}
        for line in text.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] in known_images:
                md5_map[parts[1]] = parts[0].lower()
    else:
        # Factory full-image zips carry META/ and no md5sum.txt; hashes are
        # computed locally so they can still be flashed by this tool.
        kind = "full"

    images: dict[str, dict] = {}
    optional = [CONFIG_NAME] if CONFIG_NAME in names else []
    for name in (*IMAGE_NAMES, *optional):
        info = zf.getinfo(name)
        md5 = md5_map.get(name, "")
        if not md5:
            md5 = _md5_zip_entry(zf, name)
        images[name] = {"name": name, "size": info.file_size, "md5": md5}

    pkg = FirmwarePackage(
        id=uuid.uuid4().hex[:12],
        name=p.name,
        path=str(p.resolve()),
        version=_version_from_name(p.name),
        kind=kind,
        source=source,
        size=p.stat().st_size,
        images=images,
        added_at=time.time(),
    )
    return pkg


_SHA_LOCK = threading.Lock()


def package_sha256(pkg: FirmwarePackage, progress=None) -> str:
    """Compute the package SHA256 once, serialising concurrent flash workers."""
    if not pkg.sha256:
        with _SHA_LOCK:
            if not pkg.sha256:
                pkg.sha256 = _sha256_file(Path(pkg.path), progress)
    return pkg.sha256


# ------------------------------------------------------------------ library
class FirmwareLibrary:
    def __init__(self) -> None:
        self.packages: list[FirmwarePackage] = []
        self.load()

    def load(self) -> None:
        raw = load_json(LIBRARY_FILE, [])
        self.packages = []
        healthy = []
        changed = False
        for item in raw:
            try:
                pkg = FirmwarePackage.from_dict(item)
            except Exception:
                changed = True
                continue
            if pkg.exists:
                self.packages.append(pkg)
                healthy.append(pkg.to_dict())
            else:
                changed = True
        if changed:
            save_json(LIBRARY_FILE, healthy)

    def save(self) -> None:
        save_json(LIBRARY_FILE, [p.to_dict() for p in self.packages])

    def add(self, pkg: FirmwarePackage) -> FirmwarePackage:
        for existing in self.packages:
            if existing.path == pkg.path:
                return existing
        self.packages.append(pkg)
        self.save()
        return pkg

    def remove(self, pkg: FirmwarePackage, delete_file: bool = False) -> None:
        self.packages = [p for p in self.packages if p.id != pkg.id]
        self.save()
        if delete_file:
            try:
                Path(pkg.path).unlink()
            except OSError:
                pass

    def by_id(self, ident: str) -> Optional[FirmwarePackage]:
        return next((p for p in self.packages if p.id == ident), None)


def import_to_library(path: str | Path, library: FirmwareLibrary, source: str = "local") -> FirmwarePackage:
    pkg = inspect_package(path, source=source)
    return library.add(pkg)


# ------------------------------------------------------------------- github
class GitHubClient:
    API = "https://api.github.com"

    def __init__(self, repo: str, token: str = "", proxy: str = "", timeout: float = 20.0):
        self.repo = repo
        self.token = token
        self.proxies = {"http": proxy, "https": proxy} if proxy else None
        self.timeout = timeout

    def _headers(self) -> dict:
        h = {"Accept": "application/vnd.github+json", "User-Agent": "reCameraLab"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def releases(self, limit: int = 30) -> list[dict]:
        url = f"{self.API}/repos/{self.repo}/releases?per_page={limit}"
        r = requests.get(
            url, headers=self._headers(), proxies=self.proxies, timeout=self.timeout
        )
        if r.status_code != 200:
            raise FirmwareError(tr('GitHub 请求失败: HTTP {0}').format(r.status_code))
        out = []
        for rel in r.json():
            # The firmware list is for production deployment: never offer
            # drafts or pre-releases, even if they carry OTA assets.
            if rel.get("draft") or rel.get("prerelease"):
                continue
            assets = []
            for a in rel.get("assets", []):
                name = a.get("name", "")
                if name.endswith(".zip"):
                    assets.append(
                        {
                            "name": name,
                            "size": a.get("size", 0),
                            "url": a.get("browser_download_url", ""),
                            "is_ota": "_ota" in name,
                        }
                    )
            if not assets:
                continue
            ota = next((a for a in assets if a["is_ota"]), assets[0])
            vt = _version_tuple(_version_from_name(ota["name"]))
            min_vt = _version_tuple(MIN_GITHUB_VERSION)
            if vt is not None and min_vt is not None and vt < min_vt:
                continue  # 低于最小适配版本（缺 sudo 等），不显示
            out.append(
                {
                    "tag": rel.get("tag_name", ""),
                    "name": rel.get("name", ""),
                    "published": rel.get("published_at", ""),
                    "prerelease": bool(rel.get("prerelease")),
                    "assets": assets,
                }
            )
        return out

    def download(
        self,
        url: str,
        dest: Path,
        progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        headers = {"User-Agent": "reCameraLab"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            with requests.get(
                url,
                headers=headers,
                proxies=self.proxies,
                stream=True,
                timeout=self.timeout,
                allow_redirects=True,
            ) as r:
                if r.status_code != 200:
                    raise FirmwareError(tr('下载失败: HTTP {0}').format(r.status_code))
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                with open(tmp, "wb") as fh:
                    for chunk in r.iter_content(1024 * 512):
                        if cancel and cancel():
                            raise FirmwareError(tr("用户已取消"))
                        if not chunk:
                            continue
                        fh.write(chunk)
                        done += len(chunk)
                        if progress and total:
                            progress(done, total)
            tmp.replace(dest)
        except Exception:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        return dest

    def download_asset(
        self, asset: dict, progress=None, cancel=None
    ) -> Path:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", asset["name"])
        dest = FIRMWARE_DIR / safe
        if dest.exists() and dest.stat().st_size == asset.get("size"):
            return dest
        return self.download(asset["url"], dest, progress=progress, cancel=cancel)