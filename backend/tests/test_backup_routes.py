from __future__ import annotations

import pytest

from backend.app import app
from backend.services import backup_service, save_service, settings_service


@pytest.fixture
def client(tmp_path, monkeypatch):
    saves = tmp_path / "saves"
    saves.mkdir()
    (saves / "World.zip").write_bytes(b"world")
    monkeypatch.setattr(save_service, "SAVE_DIR", saves)
    monkeypatch.setattr(save_service, "ACTIVE_SAVE_PATH", tmp_path / "active_save.json")
    monkeypatch.setattr(settings_service, "APP_SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(backup_service, "BACKUPS_DIR", tmp_path / "backups")
    for name in ("SERVER_SETTINGS_PATH", "ADMINLIST_PATH", "WHITELIST_PATH", "BANLIST_PATH"):
        monkeypatch.setattr(backup_service, name, tmp_path / "config" / f"{name}.json")
    monkeypatch.setattr(backup_service, "_server_running", lambda: False)
    save_service.select_save("World.zip")
    return app.test_client()


def test_create_list_download_delete(client):
    res = client.post("/api/backups", json={})
    assert res.status_code == 201
    backup_id = res.get_json()["id"]

    listing = client.get("/api/backups").get_json()
    assert [item["id"] for item in listing["backups"]] == [backup_id]
    assert listing["schedule"] == {"enabled": False, "interval_hours": 6, "keep": 10}

    res = client.get(f"/api/backups/{backup_id}/download")
    assert res.status_code == 200
    assert res.headers["Content-Disposition"].startswith("attachment")

    assert client.delete(f"/api/backups/{backup_id}").status_code == 200
    assert client.get("/api/backups").get_json()["backups"] == []


def test_create_with_unknown_save_is_400(client):
    assert client.post("/api/backups", json={"save_name": "Nope.zip"}).status_code == 400


def test_unknown_backup_is_404(client):
    assert client.post("/api/backups/missing.zip/restore").status_code == 404
    assert client.delete("/api/backups/missing.zip").status_code == 404
    assert client.get("/api/backups/missing.zip/download").status_code == 404


def test_restore_route(client, monkeypatch):
    backup_id = client.post("/api/backups", json={}).get_json()["id"]
    monkeypatch.setattr(backup_service, "FactorioService", lambda: type("S", (), {"get_status": lambda self: "stopped"})())
    res = client.post(f"/api/backups/{backup_id}/restore")
    assert res.status_code == 200
    assert res.get_json()["save_name"] == "World.zip"


def test_schedule_roundtrip_and_validation(client):
    res = client.post("/api/backups/schedule", json={"enabled": True, "interval_hours": 12, "keep": 5})
    assert res.get_json() == {"enabled": True, "interval_hours": 12, "keep": 5}
    assert client.get("/api/backups/schedule").get_json()["interval_hours"] == 12
    for payload in ({"enabled": "yes"}, {"interval_hours": 0}, {"keep": 101}, {"keep": True}, {"interval_hours": "6"}):
        assert client.post("/api/backups/schedule", json=payload).status_code == 400, payload
