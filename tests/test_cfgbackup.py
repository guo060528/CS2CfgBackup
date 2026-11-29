"""Tests for discovery, portable backups, restore safety and HTTP guards."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from cfgbackup.backup import (  # noqa: E402
    _safe_relative,
    create_backup,
    delete_backup,
    list_backups,
    read_manifest,
    resolve_backup,
    restore_backup,
)
from cfgbackup.config import load_config, save_config  # noqa: E402
from cfgbackup.discovery import classify_file, scan_sources  # noqa: E402

ACCOUNT_ID = 39734273
STEAMID64 = 76561198000000001
OTHER_ACCOUNT_ID = 222222222


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_env(base: Path, name: str, account_id: int = ACCOUNT_ID) -> dict:
    """Create a fake Steam + CS2 + 5E + Perfect World layout."""

    root = base / f"steam_{name}"
    game = (
        root
        / "steamapps"
        / "common"
        / "Counter-Strike Global Offensive"
        / "game"
        / "csgo"
        / "cfg"
    )
    game.mkdir(parents=True, exist_ok=True)
    (root / "steamapps").mkdir(parents=True, exist_ok=True)

    write_text(game / "autoexec.cfg", "autoexec\n")
    write_text(game / "cs2_user_convars_0_slot0.vcfg", "convars\n")
    write_text(game / "cs2_user_keys_0_slot0.vcfg", "keys\n")
    write_text(game / "cs2_video.txt", "video\n")
    write_text(game / "cs2_machine_convars.vcfg", "machine\n")
    write_text(game / "trustedlaunch.cfg", "trusted\n")
    write_text(game / "gamemode_casual.cfg", "gamemode\n")
    write_text(game / "backup.cfg.bak", "cache\n")
    write_text(game / "5e_economy.cfg", "5e economy\n")
    write_text(game / "pwa_userconfig76561198000000001.cfg", "pwa user\n")
    write_text(game / "gamestate_integration_pwa.cfg", "pwa gsi\n")
    write_text(game / "custom" / "extra.cfg", "extra\n")

    steamid64 = str(account_id + 76561197960265728)
    login = root / "config" / "loginusers.vdf"
    write_text(
        login,
        '"users"\n{\n'
        f'    "{steamid64}"\n    {{\n'
        '        "AccountName" "tester"\n'
        '        "PersonaName" "Tester"\n'
        '        "MostRecent" "1"\n'
        "    }\n}\n",
    )
    library = root / "steamapps" / "libraryfolders.vdf"
    escaped = str(root).replace("\\", "\\\\")
    write_text(
        library,
        '"libraryfolders"\n{\n    "0"\n    {\n'
        f'        "path" "{escaped}"\n'
        "    }\n}\n",
    )

    userdata = root / "userdata" / str(account_id) / "730"
    write_text(userdata / "local" / "cfg" / "cs2_user_keys_0_slot0.vcfg", "user keys\n")
    write_text(userdata / "remote" / "cfg" / "cs2_user_convars_0_slot0.vcfg", "user convars\n")
    write_text(userdata / "remote" / "730_remote.vcfg", "remote\n")

    fivee = base / f"fivee_{name}" / "cfg"
    write_text(fivee / "5e_user_cfg_76561198000000001.cfg", "5e user\n")

    pwa = base / f"pwa_{name}" / "cfg"
    write_text(pwa / "pwa_keybind76561198000000001.cfg", "pwa keybind\n")

    return {
        "config": {
            "steam_root": str(root),
            "game_cfg_dir": str(game),
            "fivee_cfg_dir": str(fivee),
            "pwa_cfg_dir": str(pwa),
            "backup_dir": str(base / f"backups_{name}"),
        },
        "root": root,
        "game": game,
        "userdata": userdata,
        "fivee": fivee,
        "pwa": pwa,
        "backup_dir": base / f"backups_{name}",
    }


class ConfigTests(unittest.TestCase):
    def test_config_round_trip_and_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            save_config({"backup_dir": str(Path(tmp) / "my backups")}, path)
            config = load_config(path)
            self.assertEqual(config["backup_dir"], str(Path(tmp) / "my backups"))
            self.assertTrue(config["options"]["open_browser"])
            self.assertEqual(load_config(Path(tmp) / "missing.json")["steam_root"], "")


class DiscoveryTests(unittest.TestCase):
    def test_scan_classifies_all_sources_and_platforms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = make_env(Path(tmp), "one")
            scan = scan_sources(env["config"])
            stats = scan["stats"]
            self.assertEqual(stats["count"], 17)
            self.assertEqual(stats["portable_count"], 12)
            self.assertEqual(stats["machine_count"], 2)
            self.assertEqual(stats["system_count"], 2)
            self.assertEqual(stats["cache_count"], 1)
            self.assertEqual(stats["recommended_count"], 12)
            self.assertEqual(stats["platforms"]["CS2"], 9)
            self.assertEqual(stats["platforms"]["Steam账号"], 3)
            self.assertEqual(stats["platforms"]["5E"], 2)
            self.assertEqual(stats["platforms"]["完美平台"], 3)

            by_path = {item["path"]: item for item in scan["sources"]}
            self.assertEqual(by_path[str(env["game"] / "autoexec.cfg")]["scope"], "portable")
            self.assertEqual(by_path[str(env["game"] / "cs2_video.txt")]["scope"], "machine")
            self.assertEqual(by_path[str(env["game"] / "trustedlaunch.cfg")]["scope"], "system")
            self.assertEqual(by_path[str(env["game"] / "backup.cfg.bak")]["scope"], "cache")
            self.assertEqual(by_path[str(env["game"] / "5e_economy.cfg")]["platform"], "5E")
            self.assertEqual(
                by_path[str(env["game"] / "pwa_userconfig76561198000000001.cfg")]["platform"],
                "完美平台",
            )
            self.assertEqual(by_path[str(env["game"] / "autoexec.cfg")]["account_id"], 0)
            self.assertEqual(
                by_path[str(env["userdata"] / "local" / "cfg" / "cs2_user_keys_0_slot0.vcfg")][
                    "relative"
                ],
                "local/cfg/cs2_user_keys_0_slot0.vcfg",
            )
            self.assertEqual(
                by_path[str(env["userdata"] / "local" / "cfg" / "cs2_user_keys_0_slot0.vcfg")][
                    "account_id"
                ],
                ACCOUNT_ID,
            )
            self.assertEqual(scan["env"]["platforms"]["steam_accounts"], 1)
            self.assertTrue(scan["env"]["platforms"]["cs2"])
            self.assertTrue(scan["env"]["platforms"]["fivee"])
            self.assertTrue(scan["env"]["platforms"]["pwa"])

    def test_classify_file_notes_and_defaults(self) -> None:
        portable = classify_file("autoexec.cfg", "CS2")
        self.assertTrue(portable["default_selected"])
        self.assertEqual(portable["scope"], "portable")
        machine = classify_file("cs2_video.txt", "CS2")
        self.assertFalse(machine["default_selected"])
        self.assertIn("分辨率", machine["note"])
        platform = classify_file("5e_economy.cfg", "5E")
        self.assertTrue(platform["default_selected"])
        self.assertIn("平台", platform["note"])


class BackupRestoreTests(unittest.TestCase):
    def test_backup_manifest_checksums_and_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = make_env(Path(tmp), "one")
            scan = scan_sources(env["config"])
            all_ids = [item["id"] for item in scan["sources"]]
            created = create_backup(env["config"], all_ids, env["backup_dir"])
            self.assertEqual(created["backup"]["count"], 17)
            zip_path = env["backup_dir"] / created["backup"]["name"]
            self.assertTrue(zip_path.is_file())
            manifest = read_manifest(zip_path)
            self.assertEqual(manifest["format"], "cs2-cfg-backup")
            self.assertEqual(len(manifest["entries"]), 17)
            with zipfile.ZipFile(zip_path) as archive:
                for entry in manifest["entries"]:
                    data = archive.read(entry["archive"])
                    self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])
            self.assertEqual(list_backups(env["backup_dir"])[0]["count"], 17)

            autoexec = env["game"] / "autoexec.cfg"
            video = env["game"] / "cs2_video.txt"
            trusted = env["game"] / "trustedlaunch.cfg"
            autoexec.write_text("changed\n", encoding="utf-8")
            video.write_text("changed video\n", encoding="utf-8")
            trusted.write_text("changed trusted\n", encoding="utf-8")
            result = restore_backup(
                env["config"], env["backup_dir"], created["backup"]["name"], "portable"
            )
            self.assertTrue(result["ok"], result["errors"])
            self.assertEqual(autoexec.read_text(encoding="utf-8"), "autoexec\n")
            self.assertEqual(video.read_text(encoding="utf-8"), "changed video\n")
            self.assertEqual(trusted.read_text(encoding="utf-8"), "changed trusted\n")
            self.assertIsNotNone(result["safety_backup"])
            self.assertTrue(result["safety_backup"]["is_safety"])

            result = restore_backup(
                env["config"], env["backup_dir"], created["backup"]["name"], "all"
            )
            self.assertTrue(result["ok"], result["errors"])
            self.assertEqual(video.read_text(encoding="utf-8"), "video\n")
            self.assertEqual(trusted.read_text(encoding="utf-8"), "changed trusted\n")

    def test_restore_to_second_fake_computer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = make_env(Path(tmp), "first")
            second = make_env(Path(tmp), "second")
            scan = scan_sources(first["config"])
            ids = [item["id"] for item in scan["sources"] if item["scope"] == "portable"]
            created = create_backup(first["config"], ids, first["backup_dir"])
            (second["game"] / "autoexec.cfg").write_text("second changed\n", encoding="utf-8")
            result = restore_backup(
                second["config"], first["backup_dir"], created["backup"]["name"], "portable"
            )
            self.assertTrue(result["ok"], result["errors"])
            self.assertEqual(
                (second["game"] / "autoexec.cfg").read_text(encoding="utf-8"), "autoexec\n"
            )
            self.assertEqual(
                (
                    second["userdata"]
                    / "local"
                    / "cfg"
                    / "cs2_user_keys_0_slot0.vcfg"
                ).read_text(encoding="utf-8"),
                "user keys\n",
            )
            self.assertEqual(
                (second["fivee"] / "5e_user_cfg_76561198000000001.cfg").read_text(
                    encoding="utf-8"
                ),
                "5e user\n",
            )
            self.assertEqual(
                (second["pwa"] / "pwa_keybind76561198000000001.cfg").read_text(encoding="utf-8"),
                "pwa keybind\n",
            )

    def test_missing_steam_account_is_not_restored_to_wrong_account(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = make_env(Path(tmp), "first")
            scan = scan_sources(first["config"])
            userdata_entry = next(
                item
                for item in scan["sources"]
                if item["kind"] == "userdata" and item["name"] == "cs2_user_keys_0_slot0.vcfg"
            )
            created = create_backup(first["config"], [userdata_entry["id"]], first["backup_dir"])
            second = make_env(Path(tmp), "second", OTHER_ACCOUNT_ID)
            wrong_target = (
                second["userdata"] / "local" / "cfg" / "cs2_user_keys_0_slot0.vcfg"
            )
            wrong_target.unlink()
            result = restore_backup(
                second["config"], first["backup_dir"], created["backup"]["name"], "portable"
            )
            self.assertFalse(result["ok"])
            self.assertEqual(result["restored"], [])
            self.assertTrue(any("Steam 账号" in error for error in result["errors"]))
            self.assertFalse(wrong_target.exists())

    def test_path_traversal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = make_env(Path(tmp), "one")
            env["backup_dir"].mkdir(parents=True, exist_ok=True)
            zip_path = env["backup_dir"] / "evil.zip"
            payload = b"evil"
            manifest = {
                "format": "cs2-cfg-backup",
                "version": 1,
                "entries": [
                    {
                        "name": "evil.cfg",
                        "kind": "game",
                        "platform": "CS2",
                        "relative": "../evil.cfg",
                        "account_id": 0,
                        "scope": "portable",
                        "archive": "files/0001_evil.cfg",
                        "sha256": hashlib.sha256(payload).hexdigest(),
                    }
                ],
            }
            with zipfile.ZipFile(zip_path, "w") as archive:
                archive.writestr("manifest.json", json.dumps(manifest))
                archive.writestr("files/0001_evil.cfg", payload)
            result = restore_backup(env["config"], env["backup_dir"], "evil.zip", "portable")
            self.assertFalse(result["ok"])
            self.assertFalse((env["game"].parent / "evil.cfg").exists())
            for bad in ("../evil.cfg", "/abs/evil.cfg", "C:/evil.cfg", "a/../../evil.cfg"):
                with self.assertRaises(ValueError):
                    _safe_relative(bad)

    def test_malformed_manifest_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = make_env(Path(tmp), "one")
            env["backup_dir"].mkdir(parents=True, exist_ok=True)
            bad_version = env["backup_dir"] / "bad-version.zip"
            with zipfile.ZipFile(bad_version, "w") as archive:
                archive.writestr(
                    "manifest.json",
                    json.dumps({"format": "cs2-cfg-backup", "version": "x", "entries": []}),
                )
            with self.assertRaises(ValueError):
                read_manifest(bad_version)
            bad_entries = env["backup_dir"] / "bad-entries.zip"
            with zipfile.ZipFile(bad_entries, "w") as archive:
                archive.writestr(
                    "manifest.json",
                    json.dumps({"format": "cs2-cfg-backup", "version": 1, "entries": ["x"]}),
                )
            with self.assertRaises(ValueError):
                read_manifest(bad_entries)

    def test_backup_name_traversal_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = make_env(Path(tmp), "one")
            env["backup_dir"].mkdir(parents=True, exist_ok=True)
            with self.assertRaises(ValueError):
                resolve_backup(env["backup_dir"], "../config.json")
            with self.assertRaises(ValueError):
                delete_backup(env["backup_dir"], "../config.json")
            scan = scan_sources(env["config"])
            created = create_backup(
                env["config"],
                [item["id"] for item in scan["sources"] if item["scope"] == "portable"],
                env["backup_dir"],
            )
            delete_backup(env["backup_dir"], created["backup"]["name"])
            self.assertEqual(list_backups(env["backup_dir"]), [])


class FlaskGuardTests(unittest.TestCase):
    def test_health_csrf_and_host_guards(self) -> None:
        import app as app_module

        with tempfile.TemporaryDirectory() as tmp:
            old_config = app_module.CONFIG_PATH
            app_module.CONFIG_PATH = Path(tmp) / "config.json"
            try:
                client = app_module.app.test_client()
                self.assertEqual(client.get("/api/health").status_code, 200)
                self.assertEqual(client.get("/").status_code, 200)
                self.assertEqual(client.post("/api/backup", json={"ids": []}).status_code, 403)
                self.assertEqual(
                    client.post(
                        "/api/backup",
                        json={"ids": []},
                        headers={"X-CSRF-Token": app_module.CSRF_TOKEN},
                    ).status_code,
                    400,
                )
                self.assertEqual(
                    client.get(
                        "/api/health", headers={"Host": "evil.example"}
                    ).status_code,
                    403,
                )
            finally:
                app_module.CONFIG_PATH = old_config


if __name__ == "__main__":
    unittest.main(verbosity=2)
