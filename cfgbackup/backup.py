"""Create, inspect and restore portable CS2 config backup archives."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from .config import APP_NAME, APP_VERSION, is_within
from .discovery import discover_environment, scan_sources

_FORMAT = "cs2-cfg-backup"
_VERSION = 1
_SAFE_NAME_RE = re.compile(r"[^0-9A-Za-z._\-一-鿿]+")


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_name(name: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", Path(name).name).strip("._")
    return cleaned or "config.cfg"


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _write_zip(
    zip_path: Path,
    entries: list[dict[str, Any]],
    label: str,
) -> dict[str, Any]:
    manifest_entries: list[dict[str, Any]] = []
    payloads: list[tuple[str, bytes]] = []
    for index, entry in enumerate(entries, start=1):
        source = Path(entry["path"])
        data = source.read_bytes()
        archive_name = f"files/{index:04d}_{_safe_name(entry['name'])}"
        manifest_entries.append(
            {
                "name": entry["name"],
                "source": str(source),
                "kind": entry["kind"],
                "platform": entry["platform"],
                "relative": entry["relative"],
                "account_id": int(entry.get("account_id") or 0),
                "scope": entry["scope"],
                "scope_label": entry.get("scope_label", ""),
                "note": entry.get("note", ""),
                "size": len(data),
                "mtime": int(entry.get("mtime") or source.stat().st_mtime),
                "sha256": _sha256(data),
                "archive": archive_name,
            }
        )
        payloads.append((archive_name, data))

    created_at = _now_iso()
    manifest = {
        "format": _FORMAT,
        "version": _VERSION,
        "app": APP_NAME,
        "app_version": APP_VERSION,
        "label": label,
        "created_at": created_at,
        "machine": platform.node(),
        "entry_count": len(manifest_entries),
        "entries": manifest_entries,
    }
    readme = (
        "CS2 配置备份\n"
        "============\n\n"
        f"创建时间：{created_at}\n"
        f"文件数量：{len(manifest_entries)}\n"
        f"备份类型：{label}\n\n"
        "恢复方法：\n"
        "1. 打开 CS2 配置备份助手\n"
        "2. 进入“备份历史”，选择这个 zip\n"
        "3. 点击“恢复”，选择“仅便携配置”或“包含机器相关配置”\n\n"
        "说明：\n"
        "- “推荐备份”中的文件会默认恢复。\n"
        "- “机器相关”文件包含分辨率、显卡等信息，换机恢复可能不兼容。\n"
        "- “系统默认”和“缓存副本”不会在恢复时写入。\n"
        "- 恢复前程序会自动为将被覆盖的文件再生成一份 pre-restore 备份。\n"
    )

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".backup-", suffix=".zip", dir=zip_path.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp_name, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            archive.writestr("README.txt", readme)
            for archive_name, data in payloads:
                archive.writestr(archive_name, data)
        os.replace(tmp_name, zip_path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return manifest


def _summary(zip_path: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    entries = manifest.get("entries", [])
    platforms: dict[str, int] = {}
    scopes: dict[str, int] = {}
    for entry in entries:
        platform_name = str(entry.get("platform") or "")
        scope = str(entry.get("scope") or "")
        platforms[platform_name] = platforms.get(platform_name, 0) + 1
        scopes[scope] = scopes.get(scope, 0) + 1
    try:
        size = zip_path.stat().st_size
    except OSError:
        size = 0
    return {
        "name": zip_path.name,
        "size": size,
        "count": len(entries),
        "created_at": manifest.get("created_at", ""),
        "label": manifest.get("label", ""),
        "machine": manifest.get("machine", ""),
        "platforms": platforms,
        "scopes": scopes,
        "is_safety": str(manifest.get("label", "")).startswith("pre-restore"),
    }


def read_manifest(zip_path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(zip_path, "r") as archive:
            try:
                raw = archive.read("manifest.json")
            except KeyError as exc:
                raise ValueError("备份缺少 manifest.json") from exc
    except zipfile.BadZipFile as exc:
        raise ValueError("备份文件不是有效的 zip") from exc
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("备份 manifest.json 无法解析") from exc
    if not isinstance(manifest, dict):
        raise ValueError("备份 manifest.json 格式无效")
    if manifest.get("format") != _FORMAT:
        raise ValueError("不是本程序生成的配置备份")
    try:
        version = int(manifest.get("version", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError("备份版本号无效") from exc
    if version != _VERSION:
        raise ValueError("备份版本不受支持")
    entries = manifest.get("entries")
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise ValueError("备份 manifest 缺少文件列表")
    return manifest


def create_backup(
    config: dict[str, Any],
    ids: list[str],
    backup_dir: Path,
    label: str = "manual",
) -> dict[str, Any]:
    scan = scan_sources(config)
    wanted = set(str(value) for value in ids)
    entries = [source for source in scan["sources"] if source["id"] in wanted]
    if not entries:
        raise ValueError("没有选择可备份的 cfg 文件")

    stamp = _stamp()
    zip_path = backup_dir / f"CS2CfgBackup_{stamp}.zip"
    counter = 2
    while zip_path.exists():
        zip_path = backup_dir / f"CS2CfgBackup_{stamp}_{counter}.zip"
        counter += 1
    manifest = _write_zip(zip_path, entries, label)
    return {
        "backup": _summary(zip_path, manifest),
        "manifest": manifest,
    }


def list_backups(backup_dir: Path) -> list[dict[str, Any]]:
    if not backup_dir.is_dir():
        return []
    result: list[dict[str, Any]] = []
    for path in backup_dir.glob("*.zip"):
        try:
            manifest = read_manifest(path)
            result.append(_summary(path, manifest))
        except (OSError, ValueError, zipfile.BadZipFile):
            continue
    result.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return result


def resolve_backup(backup_dir: Path, name: str) -> Path:
    if not name or Path(name).name != name or not name.lower().endswith(".zip"):
        raise ValueError("备份文件名无效")
    path = backup_dir / name
    if not path.exists() or not path.is_file():
        raise FileNotFoundError("备份文件不存在")
    if not is_within(path, backup_dir):
        raise ValueError("备份路径越界")
    return path


def delete_backup(backup_dir: Path, name: str) -> None:
    path = resolve_backup(backup_dir, name)
    path.unlink()


def _safe_relative(value: str) -> PurePosixPath:
    relative = PurePosixPath(str(value))
    if relative.is_absolute() or not relative.parts:
        raise ValueError("备份中的相对路径无效")
    if any(part in ("", ".", "..") for part in relative.parts):
        raise ValueError("备份中的相对路径包含越界片段")
    if "\\" in str(value) or ":" in str(value):
        raise ValueError("备份中的相对路径包含非法字符")
    return relative


def _target_for(
    entry: dict[str, Any],
    env: dict[str, Any],
) -> tuple[Path, Path]:
    relative = _safe_relative(str(entry.get("relative") or entry.get("name") or ""))
    kind = str(entry.get("kind") or "")
    if kind == "game":
        root_value = env.get("game_cfg_dir") or ""
        if not root_value:
            raise FileNotFoundError("没有找到 CS2 的 game/csgo/cfg 目录")
        root = Path(root_value)
    elif kind == "userdata":
        accounts = env.get("accounts", [])
        if not accounts:
            raise FileNotFoundError("没有找到 Steam 账号 userdata/730 目录")
        account_id = int(entry.get("account_id") or 0)
        selected = next(
            (account for account in accounts if int(account["account_id"]) == account_id),
            None,
        )
        if selected is None:
            raise FileNotFoundError(
                f"当前电脑没有备份对应的 Steam 账号 ({account_id})，"
                "请先登录该账号并启动一次 CS2，或在 Steam 中切换账号后重试"
            )
        root = Path(selected["app_dir"])
    elif kind == "fivee":
        root_value = env.get("fivee_cfg_dir") or ""
        if not root_value:
            raise FileNotFoundError("没有找到 5E 平台配置目录")
        root = Path(root_value)
        root.mkdir(parents=True, exist_ok=True)
    elif kind == "pwa":
        root_value = env.get("pwa_cfg_dir") or ""
        if not root_value:
            raise FileNotFoundError("没有找到完美平台配置目录")
        root = Path(root_value)
        root.mkdir(parents=True, exist_ok=True)
    else:
        raise ValueError("备份中的文件来源类型无效")

    target = root.joinpath(*relative.parts)
    if not is_within(target, root):
        raise ValueError("恢复目标路径越界")
    return target, root


def restore_backup(
    config: dict[str, Any],
    backup_dir: Path,
    name: str,
    mode: str = "portable",
) -> dict[str, Any]:
    if mode not in ("portable", "all"):
        raise ValueError("恢复方式必须是 portable 或 all")
    zip_path = resolve_backup(backup_dir, name)
    manifest = read_manifest(zip_path)
    env = discover_environment(config)

    allowed_scopes = {"portable"} if mode == "portable" else {"portable", "machine"}
    entries = [
        entry for entry in manifest.get("entries", []) if entry.get("scope") in allowed_scopes
    ]
    if not entries:
        return {
            "ok": False,
            "restored": [],
            "errors": ["这个备份里没有符合当前恢复方式的文件"],
            "safety_backup": None,
        }

    pending: list[dict[str, Any]] = []
    errors: list[str] = []
    existing: list[dict[str, Any]] = []
    seen_targets: set[str] = set()
    with zipfile.ZipFile(zip_path, "r") as archive:
        for entry in entries:
            try:
                target, _root = _target_for(entry, env)
                target_key = os.path.normcase(str(target.resolve()))
                if target_key in seen_targets:
                    raise ValueError("备份中有多个文件指向同一恢复目标")
                seen_targets.add(target_key)
                archive_name = str(entry.get("archive") or "")
                if (
                    not archive_name
                    or archive_name.startswith("/")
                    or "\\" in archive_name
                    or ":" in archive_name
                    or ".." in Path(archive_name).parts
                ):
                    raise ValueError("备份中的归档路径无效")
                data = archive.read(archive_name)
                if _sha256(data) != str(entry.get("sha256") or ""):
                    raise ValueError("文件校验失败，备份可能已损坏")
                pending.append({"entry": entry, "target": target, "data": data})
                if target.exists() and target.is_file():
                    existing.append(
                        {
                            "name": target.name,
                            "path": str(target),
                            "kind": entry.get("kind", ""),
                            "platform": entry.get("platform", ""),
                            "relative": entry.get("relative", target.name),
                            "account_id": entry.get("account_id", 0),
                            "scope": entry.get("scope", "portable"),
                            "scope_label": entry.get("scope_label", ""),
                            "note": "恢复前自动备份",
                        }
                    )
            except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
                errors.append(f"{entry.get('name', '未知文件')}: {exc}")

    if not pending:
        return {
            "ok": False,
            "restored": [],
            "errors": errors or ["没有可恢复的文件"],
            "safety_backup": None,
        }

    safety = None
    if existing:
        safety_name = f"CS2CfgBackup_pre-restore_{_stamp()}.zip"
        safety_path = backup_dir / safety_name
        counter = 2
        while safety_path.exists():
            safety_path = backup_dir / f"CS2CfgBackup_pre-restore_{_stamp()}_{counter}.zip"
            counter += 1
        try:
            safety_manifest = _write_zip(safety_path, existing, "pre-restore")
            safety = _summary(safety_path, safety_manifest)
        except OSError as exc:
            return {
                "ok": False,
                "restored": [],
                "errors": [f"恢复前自动备份失败，已停止恢复：{exc}"],
                "safety_backup": None,
            }

    restored: list[str] = []
    for item in pending:
        entry = item["entry"]
        target = item["target"]
        try:
            mtime = int(entry.get("mtime") or 0)
        except (TypeError, ValueError):
            mtime = 0
        try:
            _atomic_write(target, item["data"])
            if mtime > 0:
                try:
                    os.utime(target, (mtime, mtime))
                except OSError:
                    pass
            restored.append(str(target))
        except OSError as exc:
            errors.append(f"{entry.get('name', '未知文件')}: 写入失败: {exc}")

    return {
        "ok": not errors,
        "restored": restored,
        "errors": errors,
        "safety_backup": safety,
        "mode": mode,
    }
