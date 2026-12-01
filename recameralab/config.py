"""Application paths and persisted settings."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "reCameraLab"
APP_VERSION = "1.0.2"


def _platform_data_dir() -> Path:
    """Per-user application data directory for the current platform."""
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or str(
            Path.home() / "AppData" / "Roaming")
        return Path(base) / "reCameraLab"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "reCameraLab"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "reCameraLab"


def _default_base_dir() -> Path:
    """Keep the developer's existing data dir, use per-user data otherwise."""
    env = os.environ.get("RECAMERALAB_HOME")
    if env:
        return Path(env)
    # Installed (frozen) builds always use the user data directory, even if a
    # source checkout happens to exist at the legacy developer path.
    if getattr(sys, "frozen", False):
        return _platform_data_dir()
    legacy = Path.home() / "work" / "reCameraLab"
    if legacy.is_dir():
        return legacy
    return _platform_data_dir()


BASE_DIR = _default_base_dir()
CONFIG_DIR = BASE_DIR / "config"
FIRMWARE_DIR = BASE_DIR / "firmware"
CACHE_DIR = BASE_DIR / "cache"
LOG_DIR = BASE_DIR / "logs"
BACKUP_DIR = BASE_DIR / "device-backups"

for _p in (CONFIG_DIR, FIRMWARE_DIR, CACHE_DIR, LOG_DIR, BACKUP_DIR):
    _p.mkdir(parents=True, exist_ok=True)

SETTINGS_FILE = CONFIG_DIR / "settings.json"
LIBRARY_FILE = CONFIG_DIR / "library.json"
DEVICES_FILE = CONFIG_DIR / "devices.json"
EXPORT_CREDENTIALS_FILE = CONFIG_DIR / "export-credentials.json"


@dataclass
class Settings:
    default_user: str = "recamera"
    default_password: str = "recamera"
    language: str = "en"  # en | zh | ko
    scan_workers: int = 96
    ssh_timeout: float = 15.0
    command_timeout: float = 900.0
    concurrency: int = 3
    wipe_userdata: bool = False
    keep_device_backup: bool = True
    github_repo: str = "Seeed-Studio/reCamera-OS"
    github_token: str = ""
    proxy: str = ""
    last_scan_subnets: list[str] = field(default_factory=list)
    scan_ifaces: list[str] = field(default_factory=list)  # LocalInterface.key values

    @classmethod
    def load(cls) -> "Settings":
        from .i18n import normalize

        try:
            data = json.loads(SETTINGS_FILE.read_text("utf-8"))
            known = {f for f in cls.__dataclass_fields__}
            settings = cls(**{k: v for k, v in data.items() if k in known})
        except Exception:
            settings = cls()
        settings.language = normalize(settings.language)
        return settings

    def save(self) -> None:
        SETTINGS_FILE.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2), "utf-8"
        )
        try:
            os.chmod(SETTINGS_FILE, 0o600)
        except OSError:
            pass


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except Exception:
        return default


def save_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass

def save_export_credentials(package_id: str, user: str, password: str) -> None:
    """Remember the login used to export a device (0600, local only).

    Used by the flasher's post-reboot check when the exported configuration
    carries its own credential store.
    """
    if not package_id:
        return
    data = load_json(EXPORT_CREDENTIALS_FILE, {})
    if not isinstance(data, dict):
        data = {}
    data[package_id] = {"user": user, "password": password}
    save_json(EXPORT_CREDENTIALS_FILE, data)


def load_export_credentials(package_id: str) -> list[tuple[str, str]]:
    data = load_json(EXPORT_CREDENTIALS_FILE, {})
    if not isinstance(data, dict):
        return []
    item = data.get(package_id)
    if not isinstance(item, dict):
        return []
    user = str(item.get("user") or "")
    password = str(item.get("password") or "")
    if not user or not password:
        return []
    return [(user, password)]
