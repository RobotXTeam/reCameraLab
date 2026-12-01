"""Application paths and persisted settings."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "reCameraLab"
APP_VERSION = "1.0.1"

BASE_DIR = Path(os.environ.get("RECAMERALAB_HOME", Path.home() / "work" / "reCameraLab"))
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


@dataclass
class Settings:
    default_user: str = "recamera"
    default_password: str = "recamera"
    scan_workers: int = 96
    ssh_timeout: float = 15.0
    command_timeout: float = 900.0
    concurrency: int = 3
    wipe_userdata: bool = True
    keep_device_backup: bool = True
    github_repo: str = "Seeed-Studio/reCamera-OS"
    github_token: str = ""
    proxy: str = ""
    last_scan_subnets: list[str] = field(default_factory=list)
    scan_ifaces: list[str] = field(default_factory=list)  # LocalInterface.key values

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads(SETTINGS_FILE.read_text("utf-8"))
            known = {f for f in cls.__dataclass_fields__}
            return cls(**{k: v for k, v in data.items() if k in known})
        except Exception:
            return cls()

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