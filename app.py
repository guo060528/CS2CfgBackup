"""Local web app for backing up and restoring CS2 cfg files."""

from __future__ import annotations

import argparse
import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any

from flask import Flask, abort, jsonify, render_template, request, send_file

from cfgbackup import __version__
from cfgbackup.backup import (
    create_backup,
    delete_backup,
    list_backups,
    resolve_backup,
    restore_backup,
)
from cfgbackup.config import (
    APP_NAME,
    APP_VERSION,
    app_dir,
    backup_dir,
    config_path,
    load_config,
    normalize_dir,
    save_config,
)
from cfgbackup.discovery import scan_sources

BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
CSRF_TOKEN = secrets.token_urlsafe(32)
CONFIG_PATH = config_path()

LOG_DIR = app_dir() / "data"
LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s in %(module)s: %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "app.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger(__name__)


def _host_name() -> str:
    host = request.host or ""
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end > 0 else host
    return host.rsplit(":", 1)[0]


@app.before_request
def _guard_request() -> Any:
    if _host_name() not in {"127.0.0.1", "localhost", "::1"}:
        abort(403)
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.path.startswith("/api/"):
        if request.headers.get("X-CSRF-Token") != CSRF_TOKEN:
            return jsonify({"ok": False, "error": "CSRF 校验失败，请刷新页面后重试"}), 403
    return None


@app.after_request
def _security_headers(response: Any) -> Any:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; "
        "connect-src 'self'; frame-ancestors 'none'"
    )
    return response


@app.get("/")
def index() -> str:
    return render_template(
        "index.html",
        csrf_token=CSRF_TOKEN,
        version=APP_VERSION,
        app_name=APP_NAME,
    )


@app.get("/api/health")
def health() -> Any:
    return jsonify({"ok": True, "app": APP_NAME, "version": __version__})


def _state() -> dict[str, Any]:
    config = load_config(CONFIG_PATH)
    scan = scan_sources(config)
    backups = list_backups(backup_dir(config))
    return {
        "ok": True,
        "version": __version__,
        "env": scan["env"],
        "sources": scan["sources"],
        "stats": scan["stats"],
        "backups": backups,
        "paths": {
            "backup_dir": str(backup_dir(config)),
            "config_path": str(CONFIG_PATH),
        },
        "config": {
            "steam_root": config.get("steam_root", ""),
            "game_cfg_dir": config.get("game_cfg_dir", ""),
            "fivee_cfg_dir": config.get("fivee_cfg_dir", ""),
            "pwa_cfg_dir": config.get("pwa_cfg_dir", ""),
            "backup_dir": config.get("backup_dir", ""),
        },
    }


@app.get("/api/state")
def api_state() -> Any:
    try:
        return jsonify(_state())
    except Exception as exc:  # pragma: no cover - defensive boundary
        log.exception("state failed")
        return jsonify({"ok": False, "error": f"扫描失败: {exc}"}), 500


@app.post("/api/scan")
def api_scan() -> Any:
    try:
        return jsonify(_state())
    except Exception as exc:  # pragma: no cover
        log.exception("scan failed")
        return jsonify({"ok": False, "error": f"扫描失败: {exc}"}), 500


@app.post("/api/backup")
def api_backup() -> Any:
    payload = request.get_json(silent=True) or {}
    ids = payload.get("ids")
    if not isinstance(ids, list) or not ids:
        return jsonify({"ok": False, "error": "请先选择要备份的 cfg 文件"}), 400
    try:
        config = load_config(CONFIG_PATH)
        result = create_backup(
            config,
            [str(value) for value in ids],
            backup_dir(config),
        )
    except (OSError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    log.info("backup created: %s", result["backup"]["name"])
    return jsonify({"ok": True, **result})


@app.post("/api/restore")
def api_restore() -> Any:
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or "")
    mode = str(payload.get("mode") or "portable")
    try:
        config = load_config(CONFIG_PATH)
        result = restore_backup(
            config,
            backup_dir(config),
            name,
            mode,
        )
    except (OSError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    log.info("restore %s mode=%s restored=%s", name, mode, len(result.get("restored", [])))
    return jsonify(result)


@app.post("/api/backups/delete")
def api_delete_backup() -> Any:
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name") or "")
    try:
        delete_backup(backup_dir(load_config(CONFIG_PATH)), name)
    except (OSError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    log.info("backup deleted: %s", name)
    return jsonify({"ok": True})


@app.get("/api/download/<path:name>")
def api_download(name: str) -> Any:
    try:
        path = resolve_backup(backup_dir(load_config(CONFIG_PATH)), name)
    except (OSError, ValueError):
        abort(404)
    return send_file(path, as_attachment=True, download_name=path.name)


@app.post("/api/settings")
def api_settings() -> Any:
    payload = request.get_json(silent=True) or {}
    config = load_config(CONFIG_PATH)
    for key in ("steam_root", "game_cfg_dir", "fivee_cfg_dir", "pwa_cfg_dir", "backup_dir"):
        if key in payload:
            config[key] = normalize_dir(payload.get(key))
    try:
        save_config(config, CONFIG_PATH)
    except OSError as exc:
        return jsonify({"ok": False, "error": f"保存设置失败: {exc}"}), 500
    return jsonify({"ok": True, "state": _state()})


@app.post("/api/open")
def api_open() -> Any:
    payload = request.get_json(silent=True) or {}
    if payload.get("target") != "backups":
        return jsonify({"ok": False, "error": "不支持的打开目标"}), 400
    target = backup_dir(load_config(CONFIG_PATH))
    target.mkdir(parents=True, exist_ok=True)
    try:
        if os.name == "nt":
            os.startfile(str(target))  # type: ignore[attr-defined]
        else:
            webbrowser.open(target.as_uri())
    except OSError as exc:
        return jsonify({"ok": False, "error": f"无法打开文件夹: {exc}"}), 500
    return jsonify({"ok": True})


@app.post("/api/reveal")
def api_reveal() -> Any:
    payload = request.get_json(silent=True) or {}
    source_id = str(payload.get("id") or "")
    scan = scan_sources(load_config(CONFIG_PATH))
    source = next((item for item in scan["sources"] if item["id"] == source_id), None)
    if source is None:
        return jsonify({"ok": False, "error": "文件不存在或扫描结果已变化"}), 404
    path = Path(source["path"])
    if not path.exists():
        return jsonify({"ok": False, "error": "文件已经不存在"}), 404
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            webbrowser.open(path.parent.as_uri())
    except OSError as exc:
        return jsonify({"ok": False, "error": f"无法打开文件夹: {exc}"}), 500
    return jsonify({"ok": True})


@app.errorhandler(404)
def _not_found(_error: Any) -> Any:
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "接口不存在"}), 404
    return "Not found", 404


@app.errorhandler(403)
def _forbidden(_error: Any) -> Any:
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "请求被拒绝"}), 403
    return "Forbidden", 403


def _free_port(host: str, start: int) -> int:
    for port in range(start, start + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((host, port))
            except OSError:
                continue
            return port
    raise OSError("没有找到可用端口")


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    host = args.host
    if host not in {"127.0.0.1", "localhost", "::1"}:
        print("为了安全，只允许监听本机回环地址，已改为 127.0.0.1")
        host = "127.0.0.1"
    port = _free_port(host, args.port)
    url = f"http://{host}:{port}/"
    log.info("Starting %s %s at %s", APP_NAME, __version__, url)
    print(f"{APP_NAME} {__version__}")
    print(f"Open: {url}")
    print("Close this window to stop the server.")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
