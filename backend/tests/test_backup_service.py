from __future__ import annotations

import json
import zipfile

import pytest

from backend.services import backup_service, save_service, settings_service
from backend.services.backup_service import BackupError, BackupNotFoundError


class FakeServer:
    def __init__(self, status="stopped"):
        self.status = status
        self.calls = []

    def get_status(self):
        return self.status

    def stop_server(self):
        self.calls.append("stop")
        self.status = "stopped"

    def start_server(self):
        self.calls.append("start")
        self.status = "running"


@pytest.fixture
def env(tmp_path, monkeypatch):
    saves = tmp_path / "saves"
    saves.mkdir()
    config = tmp_path / "config"
    config.mkdir()
    monkeypatch.setattr(save_service, "SAVE_DIR", saves)
    monkeypatch.setattr(save_service, "ACTIVE_SAVE_PATH", tmp_path / "active_save.json")
    monkeypatch.setattr(settings_service, "APP_SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(backup_service, "BACKUPS_DIR", tmp_path / "backups")
    monkeypatch.setattr(backup_service, "SERVER_SETTINGS_PATH", config / "server-settings.json")
    monkeypatch.setattr(backup_service, "ADMINLIST_PATH", config / "server-adminlist.json")
    monkeypatch.setattr(backup_service, "WHITELIST_PATH", config / "server-whitelist.json")
    monkeypatch.setattr(backup_service, "BANLIST_PATH", config / "server-banlist.json")
    monkeypatch.setattr(backup_service, "get_factorio_version", lambda: "2.0.77")
    server = FakeServer()
    monkeypatch.setattr(backup_service, "FactorioService", lambda: server)
    rcon_calls = []
    monkeypatch.setattr(backup_service, "save_via_rcon", lambda: rcon_calls.append(1) or True)

    (saves / "World.zip").write_bytes(b"world-v1")
    save_service.select_save("World.zip")
    (config / "server-settings.json").write_text('{"name": "v1"}', encoding="utf-8")
    (config / "server-adminlist.json").write_text('{"admins": ["a"]}', encoding="utf-8")
    return {"saves": saves, "config": config, "server": server, "rcon": rcon_calls, "tmp": tmp_path}


def test_create_backup_contains_save_config_and_manifest(env):
    backup = backup_service.create_backup()
    assert backup["kind"] == "manual"
    assert backup["save_name"] == "World.zip"
    assert backup["config_files"] == ["server-adminlist.json", "server-settings.json"]
    assert backup["factorio_version"] == "2.0.77"
    with zipfile.ZipFile(env["tmp"] / "backups" / backup["id"]) as archive:
        names = set(archive.namelist())
        assert names == {
            "manifest.json",
            "save/World.zip",
            "config/server-settings.json",
            "config/server-adminlist.json",
        }
        assert archive.read("save/World.zip") == b"world-v1"
    assert env["rcon"] == [], "no RCON save while the server is stopped"


def test_create_backup_saves_over_rcon_when_running(env):
    env["server"].status = "running"
    backup = backup_service.create_backup()
    assert env["rcon"] == [1]
    assert backup["rcon_saved"] is True


def test_create_backup_without_save_fails(env):
    (env["tmp"] / "active_save.json").unlink()
    with pytest.raises(BackupError):
        backup_service.create_backup()
    with pytest.raises(BackupError):
        backup_service.create_backup(save_name="Missing.zip")


def test_list_is_newest_first_and_skips_corrupt_files(env):
    first = backup_service.create_backup()
    second = backup_service.create_backup()
    (env["tmp"] / "backups" / "junk.zip").write_bytes(b"not a zip")
    ids = [item["id"] for item in backup_service.list_backups()]
    assert ids == [second["id"], first["id"]]


def test_restore_brings_back_save_and_exact_config_set(env):
    backup = backup_service.create_backup()
    # Change everything after the backup, including turning the whitelist on.
    (env["saves"] / "World.zip").write_bytes(b"world-v2")
    (env["config"] / "server-settings.json").write_text('{"name": "v2"}', encoding="utf-8")
    (env["config"] / "server-whitelist.json").write_text("[]", encoding="utf-8")
    (env["saves"] / "Other.zip").write_bytes(b"other")
    save_service.select_save("Other.zip")

    result = backup_service.restore_backup(backup["id"])

    assert result["save_name"] == "World.zip"
    assert result["restarted"] is False
    assert (env["saves"] / "World.zip").read_bytes() == b"world-v1"
    assert json.loads((env["config"] / "server-settings.json").read_text()) == {"name": "v1"}
    assert not (env["config"] / "server-whitelist.json").exists(), "whitelist was off at backup time"
    assert save_service.get_active_save() == "World.zip"

    # The state before the restore was kept as a pre_restore backup.
    safety = next(item for item in backup_service.list_backups() if item["id"] == result["safety_backup"])
    assert safety["kind"] == "pre_restore"
    assert safety["save_name"] == "Other.zip"
    assert "server-whitelist.json" in safety["config_files"]


def test_restore_restarts_a_running_server(env):
    backup = backup_service.create_backup()
    env["server"].status = "running"
    env["rcon"].clear()
    result = backup_service.restore_backup(backup["id"])
    assert result["restarted"] is True
    assert env["server"].calls == ["stop", "start"]
    assert env["rcon"] == [], "pre_restore backup does not ask a stopped server to save"


@pytest.mark.parametrize("bad_id", ["../settings.json", "..", "a/b.zip", "", "x.txt"])
def test_rejects_bad_ids(env, bad_id):
    with pytest.raises(BackupNotFoundError):
        backup_service.restore_backup(bad_id)
    with pytest.raises(BackupNotFoundError):
        backup_service.delete_backup(bad_id)


def test_restore_rejects_path_in_manifest(env):
    path = env["tmp"] / "backups" / "evil.zip"
    path.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"save_name": "../../etc/x.zip", "config_files": []}))
        archive.writestr("save/../../etc/x.zip", b"x")
    with pytest.raises(BackupError):
        backup_service.restore_backup("evil.zip")


def test_delete(env):
    backup = backup_service.create_backup()
    backup_service.delete_backup(backup["id"])
    assert backup_service.list_backups() == []


def test_retention_only_removes_old_scheduled(env):
    manual = backup_service.create_backup()
    scheduled = [backup_service.create_backup(kind="scheduled") for _ in range(4)]
    removed = backup_service.apply_retention(2)
    assert removed == [scheduled[1]["id"], scheduled[0]["id"]]
    remaining = {item["id"] for item in backup_service.list_backups()}
    assert remaining == {manual["id"], scheduled[2]["id"], scheduled[3]["id"]}


def test_scheduled_backup_runs_when_due(env):
    settings_service.save_app_settings(
        {"backup_schedule_enabled": "true", "backup_interval_hours": "6", "backup_keep": "2"}
    )
    running = lambda: True  # noqa: E731
    first = backup_service.run_scheduled_backup_if_due(is_running=running)
    assert first["kind"] == "scheduled"
    assert backup_service.run_scheduled_backup_if_due(now=first["created_ts"] + 60, is_running=running) is None
    later = backup_service.run_scheduled_backup_if_due(now=first["created_ts"] + 6 * 3600, is_running=running)
    assert later is not None


def test_scheduled_backup_skips_when_disabled_or_stopped(env):
    assert backup_service.run_scheduled_backup_if_due(is_running=lambda: True) is None
    settings_service.save_app_settings({"backup_schedule_enabled": "true"})
    assert backup_service.run_scheduled_backup_if_due(is_running=lambda: False) is None
    assert backup_service.list_backups() == []
