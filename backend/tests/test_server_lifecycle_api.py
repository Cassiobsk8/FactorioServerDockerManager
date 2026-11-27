from __future__ import annotations

import json

import pytest

from backend.app import app
from backend.services import settings_service


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_service, "APP_SETTINGS_PATH", tmp_path / "settings.json")
    return app.test_client()


def test_defaults(client):
    res = client.get("/api/server-lifecycle")
    assert res.status_code == 200
    assert res.get_json() == {"auto_start": False, "auto_restart_on_crash": False, "stop_timeout": 30}


def test_save_and_reload(client, tmp_path):
    res = client.post(
        "/api/server-lifecycle",
        json={"auto_start": True, "auto_restart_on_crash": True, "stop_timeout": 45},
    )
    assert res.status_code == 200
    assert res.get_json() == {"auto_start": True, "auto_restart_on_crash": True, "stop_timeout": 45}
    stored = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert stored["auto_start"] == "true"
    assert stored["stop_timeout"] == "45"
    assert client.get("/api/server-lifecycle").get_json()["stop_timeout"] == 45


@pytest.mark.parametrize(
    "payload",
    [
        {"auto_start": "yes"},
        {"stop_timeout": 1},
        {"stop_timeout": 10_000},
        {"stop_timeout": "abc"},
    ],
)
def test_rejects_invalid(client, payload):
    assert client.post("/api/server-lifecycle", json=payload).status_code == 400


def test_status_exposes_last_exit(client):
    data = client.get("/status").get_json()
    assert "last_exit" in data
