"""Discover CS2, Steam account, 5E and Perfect World config files.

Everything here is read-only.  The scanner never follows junctions or
symlinks, and it only returns regular files with cfg-like suffixes.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path
from typing import Any, Iterable

from .config import normalize_dir

STEAM_ID64_BASE = 76561197960265728
_ALLOWED_SUFFIXES = {".cfg", ".vcfg", ".txt", ".bak"}
_TXT_NAMES = {
    "cs2_video.txt",
    "cs2_loadout_favorites.txt",
    "cs2_preferred_items.txt",
    "cs2_shuffle_slots.txt",
}
_CACHE_MARKERS = ("_lastclouded", ".last_used", ".bak")
_SYSTEM_NAMES = {
    "boot.vcfg",
    "machine_convars_default.vcfg",
    "user_keys_default.vcfg",
    "user_keys_dev_default.vcfg",
    "perftest.cfg",
    "trustedlaunch.cfg",
}
_SYSTEM_PREFIXES = ("gamemode_", "server")
_MACHINE_NAMES = {"cs2_machine_convars.vcfg", "cs2_video.txt"}
_PLATFORM_ORDER = {"CS2": 0, "Steam账号": 1, "5E": 2, "完美平台": 3}
_SCOPE_ORDER = {"portable": 0, "machine": 1, "system": 2, "cache": 3}
_SCOPE_LABELS = {
    "portable": "推荐备份",
    "machine": "机器相关",
    "system": "系统默认",
    "cache": "缓存副本",
}
_KIND_LABELS = {
    "game": "游戏 cfg",
    "userdata": "Steam 账号",
    "fivee": "5E 平台",
    "pwa": "完美平台",
}


def _registry_value(root: int, key: str, value: str) -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg
    except ImportError:
        return ""
    try:
        with winreg.OpenKey(root, key) as handle:
            data, _ = winreg.QueryValueEx(handle, value)
        return str(data or "")
    except OSError:
        return ""


def detect_steam_root(config: dict[str, Any]) -> str:
    explicit = normalize_dir(config.get("steam_root"))
    if explicit and Path(explicit).exists():
        return explicit

    if os.name == "nt":
        import winreg

        candidates = [
            _registry_value(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            _registry_value(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\WOW6432Node\Valve\Steam",
                "InstallPath",
            ),
            _registry_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ]
    else:
        candidates = []

    candidates.extend(
        [
            r"C:\Program Files (x86)\Steam",
            r"D:\Program Files (x86)\Steam",
            r"D:\Steam",
            r"E:\Steam",
        ]
    )
    for candidate in candidates:
        path = Path(candidate) if candidate else None
        if path and (path / "steamapps").exists():
            return normalize_dir(path)
    return explicit


def _library_paths(steam_root: str) -> list[str]:
    paths: list[str] = []
    root = Path(steam_root) if steam_root else None
    if root:
        paths.append(str(root))
        library_file = root / "steamapps" / "libraryfolders.vdf"
        if library_file.exists():
            try:
                text = library_file.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            for raw in re.findall(r'"path"\s+"((?:[^"\\]|\\.)*)"', text):
                value = raw.replace("\\\\", "\\").strip()
                if value:
                    paths.append(value)
    seen: set[str] = set()
    result: list[str] = []
    for value in paths:
        key = os.path.normcase(os.path.normpath(value))
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result


def _game_cfg_dirs(config: dict[str, Any], steam_root: str) -> list[str]:
    explicit = normalize_dir(config.get("game_cfg_dir"))
    if explicit and Path(explicit).is_dir():
        return [explicit]

    dirs: list[str] = []
    for library in _library_paths(steam_root):
        base = Path(library) / "steamapps" / "common" / "Counter-Strike Global Offensive"
        for candidate in (
            base / "game" / "csgo" / "cfg",
            base / "csgo" / "cfg",
        ):
            if candidate.is_dir():
                dirs.append(normalize_dir(candidate))
    seen: set[str] = set()
    result: list[str] = []
    for value in dirs:
        key = os.path.normcase(os.path.normpath(value))
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result


def _parse_login_users(steam_root: str) -> dict[int, dict[str, Any]]:
    users: dict[int, dict[str, Any]] = {}
    path = Path(steam_root) / "config" / "loginusers.vdf" if steam_root else None
    if not path or not path.exists():
        return users
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return users
    for match in re.finditer(r'"(7656119\d{10})"\s*\{(.*?)\n\s*\}', text, re.S):
        steamid64 = match.group(1)
        block = match.group(2)
        try:
            account_id = int(steamid64) - STEAM_ID64_BASE
        except ValueError:
            continue
        persona = re.search(r'"PersonaName"\s+"((?:[^"\\]|\\.)*)"', block)
        account = re.search(r'"AccountName"\s+"((?:[^"\\]|\\.)*)"', block)
        most_recent = re.search(r'"MostRecent"\s+"1"', block)
        users[account_id] = {
            "account_id": account_id,
            "steamid64": steamid64,
            "persona": (persona.group(1) if persona else "").replace('\\"', '"'),
            "account_name": (account.group(1) if account else "").replace('\\"', '"'),
            "most_recent": bool(most_recent),
        }
    return users


def _accounts(steam_root: str) -> list[dict[str, Any]]:
    userdata = Path(steam_root) / "userdata" if steam_root else None
    if not userdata or not userdata.is_dir():
        return []
    login = _parse_login_users(steam_root)
    accounts: list[dict[str, Any]] = []
    try:
        children = list(userdata.iterdir())
    except OSError:
        return []
    for child in children:
        if not child.is_dir() or not child.name.isdigit():
            continue
        account_id = int(child.name)
        if account_id <= 0:
            continue
        app_dir = child / "730"
        if not app_dir.is_dir():
            continue
        info = login.get(account_id, {})
        accounts.append(
            {
                "account_id": account_id,
                "steamid64": info.get("steamid64", str(account_id + STEAM_ID64_BASE)),
                "persona": info.get("persona", ""),
                "account_name": info.get("account_name", ""),
                "most_recent": bool(info.get("most_recent")),
                "path": str(child),
                "app_dir": str(app_dir),
            }
        )
    accounts.sort(key=lambda item: (not item["most_recent"], -item["account_id"]))
    return accounts


def _appdata() -> Path:
    value = os.environ.get("APPDATA")
    return Path(value) if value else Path.home() / "AppData" / "Roaming"


def _fivee_cfg_dir(config: dict[str, Any]) -> str:
    explicit = normalize_dir(config.get("fivee_cfg_dir"))
    if explicit:
        return explicit
    base = _appdata()
    for candidate in (base / "5E对战平台" / "cfg", base / "5EClient" / "cfg"):
        if candidate.is_dir():
            return normalize_dir(candidate)
    return normalize_dir(base / "5E对战平台" / "cfg")


def _pwa_cfg_dir(config: dict[str, Any]) -> str:
    explicit = normalize_dir(config.get("pwa_cfg_dir"))
    if explicit:
        return explicit
    candidate = _appdata() / "perfectworldarena" / "cfg"
    return normalize_dir(candidate) if candidate.is_dir() else ""


def _is_reparse(path: Path) -> bool:
    try:
        attrs = getattr(path.stat(follow_symlinks=False), "st_file_attributes", 0)
        return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except (OSError, AttributeError):
        return path.is_symlink()


def _walk_files(root: Path) -> Iterable[Path]:
    if not root.is_dir() or _is_reparse(root):
        return
    for current, dirs, files in os.walk(root, followlinks=False):
        current_path = Path(current)
        dirs[:] = [name for name in dirs if not _is_reparse(current_path / name)]
        for name in files:
            path = current_path / name
            if not _is_reparse(path):
                yield path


def _steamid_from_name(name: str) -> int:
    match = re.search(r"(7656119\d{10})", name)
    if not match:
        return 0
    try:
        return int(match.group(1)) - STEAM_ID64_BASE
    except ValueError:
        return 0


def _platform_for(name: str, base: str) -> str:
    lower = name.lower()
    if lower.startswith("pwa_") or "gamestate_integration_pwa" in lower:
        return "完美平台"
    if lower.startswith("5e_") or lower.startswith("f5e") or "gamestate_integration_5e" in lower:
        return "5E"
    return base


def classify_file(name: str, platform: str) -> dict[str, Any]:
    lower = name.lower()
    scope = "portable"
    note = ""
    if any(lower.endswith(marker) for marker in _CACHE_MARKERS):
        scope = "cache"
        note = "Steam 云同步或自动备份副本，换机时通常不需要恢复。"
    elif lower in _SYSTEM_NAMES or lower.startswith(_SYSTEM_PREFIXES):
        scope = "system"
        note = "游戏默认或安全相关配置，不建议用备份覆盖。"
    elif lower in _MACHINE_NAMES:
        scope = "machine"
        note = "包含分辨率、显卡或机器硬件信息，换机恢复可能不兼容。"
    elif platform in ("5E", "完美平台"):
        note = "平台专用配置，建议和游戏 cfg 一起备份。"
    elif lower.endswith(".cfg"):
        note = "自定义或游戏 cfg。"

    return {
        "scope": scope,
        "scope_label": _SCOPE_LABELS[scope],
        "default_selected": scope == "portable",
        "note": note,
    }


def _entry(
    path: Path,
    root: Path,
    kind: str,
    base_platform: str,
    account_id: int = 0,
) -> dict[str, Any] | None:
    name = path.name
    suffix = path.suffix.lower()
    if suffix not in _ALLOWED_SUFFIXES:
        return None
    if suffix == ".txt" and name.lower() not in _TXT_NAMES:
        return None
    try:
        stat_result = path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(stat_result.st_mode):
        return None

    platform = _platform_for(name, base_platform)
    classification = classify_file(name, platform)
    try:
        relative = path.relative_to(root).as_posix()
    except ValueError:
        relative = name
    source_id = hashlib.sha1(str(path).lower().encode("utf-8")).hexdigest()[:16]
    entry_account = account_id or _steamid_from_name(name)
    return {
        "id": source_id,
        "name": name,
        "path": str(path),
        "kind": kind,
        "kind_label": _KIND_LABELS.get(kind, kind),
        "platform": platform,
        "relative": relative,
        "account_id": entry_account,
        "size": stat_result.st_size,
        "mtime": int(stat_result.st_mtime),
        **classification,
    }


def _scan_tree(
    root: Path,
    kind: str,
    base_platform: str,
    account_id: int = 0,
    suffix_filter: set[str] | None = None,
    relative_root: Path | None = None,
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for path in _walk_files(root):
        if suffix_filter and path.suffix.lower() not in suffix_filter:
            continue
        entry = _entry(path, relative_root or root, kind, base_platform, account_id)
        if entry:
            result.append(entry)
    return result


def discover_environment(config: dict[str, Any]) -> dict[str, Any]:
    steam_root = detect_steam_root(config)
    game_cfg_dirs = _game_cfg_dirs(config, steam_root)
    accounts = _accounts(steam_root)
    fivee = _fivee_cfg_dir(config)
    pwa = _pwa_cfg_dir(config)
    warnings: list[str] = []
    if not steam_root:
        warnings.append("没有找到 Steam 根目录，请在设置中手动指定。")
    if not game_cfg_dirs:
        warnings.append("没有找到 CS2 的 game/csgo/cfg 目录。")
    if not accounts:
        warnings.append("没有找到 Steam 账号 userdata/730 目录。")
    if not Path(fivee).is_dir():
        warnings.append("没有找到 5E 平台配置目录，5E 相关文件可能不完整。")
    return {
        "steam_root": steam_root,
        "game_cfg_dirs": game_cfg_dirs,
        "game_cfg_dir": game_cfg_dirs[0] if game_cfg_dirs else "",
        "userdata_root": str(Path(steam_root) / "userdata") if steam_root else "",
        "accounts": accounts,
        "fivee_cfg_dir": fivee,
        "fivee_exists": Path(fivee).is_dir(),
        "pwa_cfg_dir": pwa,
        "pwa_exists": bool(pwa) and Path(pwa).is_dir(),
        "platforms": {
            "cs2": bool(game_cfg_dirs),
            "steam_accounts": len(accounts),
            "fivee": Path(fivee).is_dir(),
            "pwa": bool(pwa) and Path(pwa).is_dir(),
        },
        "warnings": warnings,
    }


def scan_sources(config: dict[str, Any]) -> dict[str, Any]:
    env = discover_environment(config)
    sources: list[dict[str, Any]] = []

    for directory in env["game_cfg_dirs"]:
        sources.extend(_scan_tree(Path(directory), "game", "CS2"))

    for account in env["accounts"]:
        app_dir = Path(account["app_dir"])
        account_id = int(account["account_id"])
        sources.extend(
            _scan_tree(
                app_dir / "local" / "cfg",
                "userdata",
                "Steam账号",
                account_id,
                relative_root=app_dir,
            )
        )
        sources.extend(
            _scan_tree(
                app_dir / "remote" / "cfg",
                "userdata",
                "Steam账号",
                account_id,
                relative_root=app_dir,
            )
        )
        remote = app_dir / "remote"
        if remote.is_dir():
            for path in remote.iterdir():
                if path.is_file() and path.suffix.lower() == ".vcfg":
                    entry = _entry(path, app_dir, "userdata", "Steam账号", account_id)
                    if entry:
                        sources.append(entry)

    if env["fivee_exists"]:
        sources.extend(_scan_tree(Path(env["fivee_cfg_dir"]), "fivee", "5E"))

    if env["pwa_exists"]:
        sources.extend(_scan_tree(Path(env["pwa_cfg_dir"]), "pwa", "完美平台"))

    # De-duplicate by id (the same file can be reached from two roots).
    by_id: dict[str, dict[str, Any]] = {}
    for source in sources:
        by_id[source["id"]] = source
    sources = list(by_id.values())
    sources.sort(
        key=lambda item: (
            _PLATFORM_ORDER.get(item["platform"], 9),
            _SCOPE_ORDER.get(item["scope"], 9),
            item["kind"],
            item["name"].lower(),
            item["path"].lower(),
        )
    )

    platforms = {"CS2": 0, "Steam账号": 0, "5E": 0, "完美平台": 0}
    scopes = {"portable": 0, "machine": 0, "system": 0, "cache": 0}
    for source in sources:
        platforms[source["platform"]] = platforms.get(source["platform"], 0) + 1
        scopes[source["scope"]] = scopes.get(source["scope"], 0) + 1
    selected = [item for item in sources if item["default_selected"]]
    env["platforms"]["fivee"] = env["platforms"]["fivee"] or platforms["5E"] > 0
    env["platforms"]["pwa"] = env["platforms"]["pwa"] or platforms["完美平台"] > 0
    return {
        "sources": sources,
        "stats": {
            "count": len(sources),
            "size": sum(item["size"] for item in sources),
            "recommended_count": len(selected),
            "recommended_size": sum(item["size"] for item in selected),
            "portable_count": scopes["portable"],
            "machine_count": scopes["machine"],
            "system_count": scopes["system"],
            "cache_count": scopes["cache"],
            "platforms": platforms,
        },
        "env": env,
    }
