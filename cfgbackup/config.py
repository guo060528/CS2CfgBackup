"""Configuration loading, app paths and small filesystem helpers."""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

APP_NAME = "CS2 配置备份助手"
APP_VERSION = "1.0.0"

DEFAULT_CONFIG: dict[str, Any] = {
    "steam_root": "",
    "game_cfg_dir": "",
    "fivee_cfg_dir": "",
    "pwa_cfg_dir": "",
    "backup_dir": "",
    "options": {
        "open_browser": True,
    },
}


def app_dir() -> Path:
    """Directory beside the exe (frozen) or the project root (source)."""

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def config_path() -> Path:
    return app_dir() / "config.json"


def _merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in extra.items():
        if key == "options" and isinstance(value, dict):
            merged["options"].update(value)
        else:
            merged[key] = value
    return merged


def load_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    cfg_path = Path(path) if path is not None else config_path()
    config = copy.deepcopy(DEFAULT_CONFIG)
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                config = _merge(config, raw)
        except (OSError, ValueError):
            pass
    return config


def save_config(config: dict[str, Any], path: str | os.PathLike[str] | None = None) -> Path:
    cfg_path = Path(path) if path is not None else config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix="config-", suffix=".tmp", dir=cfg_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, cfg_path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return cfg_path


def backup_dir(config: dict[str, Any] | None = None) -> Path:
    configured = str((config or {}).get("backup_dir") or "").strip()
    return Path(configured).expanduser() if configured else app_dir() / "backups"


def normalize_dir(value: str | os.PathLike[str] | None) -> str:
    if not value:
        return ""
    text = str(value).strip().strip('"')
    if not text:
        return ""
    try:
        return str(Path(text).expanduser().resolve())
    except OSError:
        return text


def is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False
