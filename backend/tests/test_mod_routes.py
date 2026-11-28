from __future__ import annotations

import io
import json

import pytest

from backend.app import app
from backend.services import mod_service
from test_mod_service import mod_zip_bytes


@pytest.fixture
def client(tmp_path, monkeypatch):
    install = tmp_path / "factorio"
    (install / "data" / "base").mkdir(parents=True)
    (install / "data" / "base" / "info.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(mod_service, "INSTALL_DIR", install)
    monkeypatch.setattr(mod_service, "get_factorio_version", lambda: "2.0.77")
    monkeypatch.setattr(mod_service, "load_factorio_services", lambda: {})
    monkeypatch.setattr(mod_service, "_mark_changed", lambda: None)
    return app.test_client()


def test_list(client):
    data = client.get("/api/mods").get_json()
    assert data["mods"] == []
    assert data["account_configured"] is False


def test_upload_toggle_delete(client):
    res = client.post(
        "/api/mods/upload",
        data={"mod_file": (io.BytesIO(mod_zip_bytes("local-mod", "0.1.0")), "local-mod_0.1.0.zip")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 201
    assert client.post("/api/mods/local-mod/enabled", json={"enabled": False}).status_code == 200
    assert client.get("/api/mods").get_json()["mods"][0]["enabled"] is False
    assert client.post("/api/mods/local-mod/enabled", json={"enabled": "no"}).status_code == 400
    assert client.delete("/api/mods/local-mod").status_code == 200
    assert client.delete("/api/mods/local-mod").status_code == 404


def test_install_without_account_is_400_with_reason(client):
    res = client.post("/api/mods/install", json={"name": "fancy"})
    assert res.status_code == 400
    assert res.get_json()["reason"] == "account"


def test_install_requires_name(client):
    assert client.post("/api/mods/install", json={}).status_code == 400


def test_upload_requires_zip(client):
    res = client.post(
        "/api/mods/upload",
        data={"mod_file": (io.BytesIO(b"x"), "notes.txt")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 400


def test_portal_routes(client, tmp_path, monkeypatch):
    from backend.services import mod_portal_service
    from test_mod_portal_service import Http

    monkeypatch.setattr(mod_portal_service, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(mod_service, "_http_get_json", Http())
    mod_portal_service.reset_cache()

    data = client.get("/api/mods/portal?sort=downloads&page_size=2").get_json()
    assert [item["name"] for item in data["results"]] == ["flib", "RateCalculator"]
    assert data["page_count"] == 3
    assert client.get("/api/mods/portal?q=rate%20calculator").get_json()["results"][0]["name"] == "RateCalculator"
    assert client.get("/api/mods/portal?sort=stars").status_code == 400
    assert client.get("/api/mods/portal?page=0").status_code == 400
    assert client.post("/api/mods/portal/refresh").get_json()["mods"] == 5

    monkeypatch.setattr(mod_service, "get_portal_mod", lambda name: {"name": name, "title": name, "releases": []})
    details = client.get("/api/mods/portal/flib").get_json()
    assert details["name"] == "flib" and details["compatible_release"] is None
    mod_portal_service.reset_cache()
