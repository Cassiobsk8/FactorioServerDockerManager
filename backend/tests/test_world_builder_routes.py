from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.app import app
from backend.services import world_builder_service
from backend.services.world_builder_service import (
    PREVIEWS_DIR,
    WorldConfig,
    _compute_config_hash,
    validate_factorio_binary,
)
from backend.services.world_config import WorldConfig as WorldConfigDataclass
from backend.routes import world_builder_routes


class DummyWorldConfig(WorldConfigDataclass):
    pass


ELF_MAGIC = b"\x7fELF" + b"\x00" * 100


def _write_fake_elf(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(ELF_MAGIC)


@pytest.fixture
def client(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_routes, "PREVIEWS_DIR", previews_dir)

    saves_dir = tmp_path / "saves"
    saves_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", saves_dir)

    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", install_dir)

    factorio_bin = install_dir / "bin" / "x64" / "factorio"
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        for arg in cmd:
            if arg.startswith("--create="):
                target = Path(arg.split("=", 1)[1])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("zip")
                break
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "preview.png").write_text("png")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    yield app.test_client()


def test_options_returns_planets(client):
    response = client.get("/api/world-builder/options?planet=nauvis")
    assert response.status_code == 200
    payload = response.get_json()
    assert "nauvis" in payload["planets"]
    assert "presets" not in payload


def test_preview_generates_and_returns_png(client):
    response = client.post(
        "/api/world-builder/preview",
        json={"world_name": "RouteWorld", "planet": "nauvis"},
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "ready"
    assert payload["preview_hash"] in payload["preview_url"]
    assert payload["preview_url"] == f"/api/world-builder/preview-image/{payload['preview_hash']}.png"


def test_preview_validates_input(client):
    response = client.post(
        "/api/world-builder/preview",
        json={"world_name": "", "planet": "nauvis"},
    )
    assert response.status_code == 400


def test_create_world_returns_201_on_success(client):
    preview_response = client.post(
        "/api/world-builder/preview",
        json={"world_name": "RouteWorld", "planet": "nauvis"},
    )
    assert preview_response.status_code == 200
    preview_payload = preview_response.get_json()

    response = client.post(
        "/api/world-builder/create",
        json={
            "world_name": "RouteWorld",
            "planet": "nauvis",
            "preview_hash": preview_payload["preview_hash"],
        },
    )
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["status"] == "created"
    assert payload["save_file"] == "RouteWorld.zip"


def test_create_world_returns_409_when_save_exists(client):
    config = DummyWorldConfig(world_name="Exists", planet="nauvis")
    config_hash = _compute_config_hash(config)
    saves_dir = world_builder_service.SAVE_DIR
    (saves_dir / "Exists.zip").write_text("x")
    (world_builder_service.PREVIEWS_DIR / f"{config_hash}.png").write_text("png")

    response = client.post(
        "/api/world-builder/create",
        json={
            "world_name": "Exists",
            "planet": "nauvis",
            "preview_hash": config_hash,
        },
    )
    assert response.status_code == 409


def test_preview_image_serves_png(client):
    (world_builder_service.PREVIEWS_DIR / "abc123.png").write_text("png")

    response = client.get("/api/world-builder/preview-image/abc123")
    assert response.status_code == 200
    assert response.content_type == "image/png"


def test_preview_image_serves_png_with_extension(client):
    (world_builder_service.PREVIEWS_DIR / "abc123.png").write_text("png")

    response = client.get("/api/world-builder/preview-image/abc123.png")
    assert response.status_code == 200
    assert response.content_type == "image/png"


def test_preview_image_returns_404_when_missing(client):
    response = client.get("/api/world-builder/preview-image/doesnotexist")
    assert response.status_code == 404


def test_preview_image_returns_404_when_missing_with_extension(client):
    response = client.get("/api/world-builder/preview-image/doesnotexist.png")
    assert response.status_code == 404


def test_preview_with_autoplace_controls(client):
    response = client.post(
        "/api/world-builder/preview",
        json={
            "world_name": "RouteWorld",
            "planet": "nauvis",
            "settings": {
                "autoplace_controls": {
                    "coal": {"frequency": 2, "size": 1, "richness": 3}
                }
            }
        },
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "ready"
    assert payload["preview_hash"] in payload["preview_url"]


def test_create_world_with_autoplace_controls(client):
    preview_response = client.post(
        "/api/world-builder/preview",
        json={
            "world_name": "RouteWorld",
            "planet": "nauvis",
            "settings": {
                "autoplace_controls": {
                    "coal": {"frequency": 2, "size": 1, "richness": 3}
                }
            }
        },
    )
    assert preview_response.status_code == 200
    preview_payload = preview_response.get_json()

    response = client.post(
        "/api/world-builder/create",
        json={
            "world_name": "RouteWorld",
            "planet": "nauvis",
            "settings": {
                "autoplace_controls": {
                    "coal": {"frequency": 2, "size": 1, "richness": 3}
                }
            },
            "preview_hash": preview_payload["preview_hash"],
        },
    )
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["status"] == "created"
    assert payload["save_file"] == "RouteWorld.zip"


def test_preview_image_info_log_excludes_file_listing(client, caplog):
    (world_builder_service.PREVIEWS_DIR / "abc123.png").write_text("png")

    with caplog.at_level("INFO"):
        client.get("/api/world-builder/preview-image/abc123")

    info_messages = [record.getMessage() for record in caplog.records if record.levelname == "INFO"]
    diagnostic_messages = [msg for msg in info_messages if "DIAGNOSTIC preview-image route" in msg]
    assert len(diagnostic_messages) == 1
    assert "files=" not in diagnostic_messages[0]
    assert "preview_hash=abc123" in diagnostic_messages[0]
    assert "normalized_hash=abc123" in diagnostic_messages[0]
    assert "exists=True" in diagnostic_messages[0]
    assert "PREVIEWS_DIR=" not in diagnostic_messages[0]
    assert "expected=" not in diagnostic_messages[0]


def test_preview_image_debug_log_includes_file_listing(client, caplog):
    (world_builder_service.PREVIEWS_DIR / "abc123.png").write_text("png")

    with caplog.at_level("DEBUG"):
        client.get("/api/world-builder/preview-image/abc123")

    debug_messages = [record.getMessage() for record in caplog.records if record.levelname == "DEBUG"]
    file_listing_messages = [msg for msg in debug_messages if "DIAGNOSTIC preview-image route files:" in msg]
    assert len(file_listing_messages) == 1
    assert "abc123.png" in file_listing_messages[0]


def test_status_returns_valid_for_elf_binary(client, tmp_path, monkeypatch):
    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", install_dir)
    _write_fake_elf(install_dir / "bin" / "x64" / "factorio")

    response = client.get("/api/world-builder/status")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["valid"] is True
    assert payload["reason"] == "ok"


def test_status_returns_invalid_for_python_script(client, tmp_path, monkeypatch):
    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", install_dir)
    factorio_bin = install_dir / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    factorio_bin.write_text("#!/usr/bin/env python3\n")

    response = client.get("/api/world-builder/status")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["valid"] is False
    assert payload["reason"] == "placeholder"
    assert "indisponível" in payload.get("message", "")


def test_status_returns_invalid_when_binary_missing(client, tmp_path, monkeypatch):
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "missing")

    response = client.get("/api/world-builder/status")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["valid"] is False
    assert payload["reason"] == "not_installed"
    assert payload["message"] is not None


def test_config_hash_returns_hash(client):
    response = client.post(
        "/api/world-builder/config-hash",
        json={"world_name": "RouteWorld", "planet": "nauvis"},
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert "config_hash" in payload
    assert len(payload["config_hash"]) == 64


def test_config_hash_changes_with_seed(client):
    response1 = client.post(
        "/api/world-builder/config-hash",
        json={"world_name": "RouteWorld", "seed": "123", "random_seed": False, "planet": "nauvis"},
    )
    response2 = client.post(
        "/api/world-builder/config-hash",
        json={"world_name": "RouteWorld", "seed": "456", "random_seed": False, "planet": "nauvis"},
    )
    assert response1.get_json()["config_hash"] != response2.get_json()["config_hash"]


def test_config_hash_changes_with_world_name(client):
    response1 = client.post(
        "/api/world-builder/config-hash",
        json={"world_name": "WorldA", "planet": "nauvis"},
    )
    response2 = client.post(
        "/api/world-builder/config-hash",
        json={"world_name": "WorldB", "planet": "nauvis"},
    )
    assert response1.get_json()["config_hash"] != response2.get_json()["config_hash"]


def test_config_hash_changes_with_planet(client):
    response1 = client.post(
        "/api/world-builder/config-hash",
        json={"world_name": "RouteWorld", "planet": "nauvis"},
    )
    response2 = client.post(
        "/api/world-builder/config-hash",
        json={"world_name": "RouteWorld", "planet": "vulcanus"},
    )
    assert response1.get_json()["config_hash"] != response2.get_json()["config_hash"]


def test_config_hash_changes_with_random_seed_flag(client):
    response1 = client.post(
        "/api/world-builder/config-hash",
        json={"world_name": "RouteWorld", "seed": "123", "random_seed": True, "planet": "nauvis"},
    )
    response2 = client.post(
        "/api/world-builder/config-hash",
        json={"world_name": "RouteWorld", "seed": "123", "random_seed": False, "planet": "nauvis"},
    )
    assert response1.get_json()["config_hash"] != response2.get_json()["config_hash"]


def test_config_hash_independent_fields(client):
    base = {"world_name": "World", "planet": "nauvis"}

    response_base = client.post("/api/world-builder/config-hash", json=base)
    response_seed = client.post("/api/world-builder/config-hash", json={**base, "seed": "123", "random_seed": False})
    response_name = client.post("/api/world-builder/config-hash", json={**base, "world_name": "Other"})
    response_planet = client.post("/api/world-builder/config-hash", json={**base, "planet": "vulcanus"})

    hashes = {
        "base": response_base.get_json()["config_hash"],
        "seed": response_seed.get_json()["config_hash"],
        "name": response_name.get_json()["config_hash"],
        "planet": response_planet.get_json()["config_hash"],
    }

    assert len(set(hashes.values())) == 4


def test_config_hash_changes_with_autoplace_controls(client):
    base = {"world_name": "World", "planet": "nauvis"}

    response_base = client.post("/api/world-builder/config-hash", json=base)
    response_with_settings = client.post(
        "/api/world-builder/config-hash",
        json={
            **base,
            "settings": {
                "autoplace_controls": {
                    "coal": {"frequency": 2, "size": 1, "richness": 1}
                }
            }
        },
    )

    assert response_base.get_json()["config_hash"] != response_with_settings.get_json()["config_hash"]


def test_config_engine_returns_resource_autoplace_controls(client):
    response = client.get("/api/world-builder/config-engine?source_file=map-gen-settings.json")
    assert response.status_code == 200
    payload = response.get_json()
    assert "fields" in payload

    resource_fields = [f for f in payload["fields"] if f["category"] == "Resources"]
    assert len(resource_fields) > 0

    autoplace_fields = [f for f in resource_fields if f["id"].startswith("autoplace_controls.")]
    assert len(autoplace_fields) > 0

    for field in autoplace_fields:
        assert "frequency" in field["default"]
        assert "size" in field["default"]
        if field.get("default", {}).get("richness") is not None:
            assert "richness" in field["default"]


def test_config_hash_consistent_across_requests(client):
    config = {"world_name": "PersistentWorld", "seed": "999", "random_seed": False, "planet": "nauvis"}

    hash1 = client.post("/api/world-builder/config-hash", json=config).get_json()["config_hash"]
    hash2 = client.post("/api/world-builder/config-hash", json=config).get_json()["config_hash"]

    assert hash1 == hash2


def test_config_hash_consistent_with_preview_hash(client):
    preview_response = client.post(
        "/api/world-builder/preview",
        json={"world_name": "RouteWorld", "seed": "123", "random_seed": False, "planet": "nauvis"},
    )
    preview_payload = preview_response.get_json()

    hash_response = client.post(
        "/api/world-builder/config-hash",
        json={"world_name": "RouteWorld", "seed": "123", "random_seed": False, "planet": "nauvis"},
    )
    hash_payload = hash_response.get_json()

    assert preview_payload["preview_hash"] == hash_payload["config_hash"]





def _capture_generate_preview(monkeypatch):
    captured = {}

    def fake_generate_preview(config):
        captured["config"] = config
        return {"preview_url": "/x.png", "preview_hash": "h", "status": "ready", "generated_at": "now"}

    monkeypatch.setattr(world_builder_routes, "generate_preview", fake_generate_preview)
    return captured


def test_preview_route_sends_sanitized_config(client, monkeypatch):
    captured = _capture_generate_preview(monkeypatch)
    response = client.post("/api/world-builder/preview", json={
        "world_name": "W",
        "seed": "12",
        "random_seed": False,
        "settings": {"autoplace_controls": {"bogus": {"size": 1}, "coal": {"size": 99}}},
        "map_settings": {"difficulty_settings": {"technology_price_multiplier": 0}},
    })
    assert response.status_code == 200
    config = captured["config"]
    assert config.settings["autoplace_controls"] == {"coal": {"size": 6.0}}
    assert config.map_settings["difficulty_settings"]["technology_price_multiplier"] == 0.001
    assert config.seed == "12"


def test_preview_route_rejects_invalid_seed(client, monkeypatch):
    captured = _capture_generate_preview(monkeypatch)
    response = client.post("/api/world-builder/preview", json={"world_name": "W", "seed": "abc", "random_seed": False})
    assert response.status_code == 400
    assert response.get_json()["error"] == "validation_failed"
    assert "config" not in captured


def test_create_route_rejects_invalid_seed(client):
    response = client.post("/api/world-builder/create", json={
        "world_name": "W", "seed": "-5", "random_seed": False, "preview_hash": "x",
    })
    assert response.status_code == 400


def test_config_hash_matches_sanitized_config(client):
    payload = {
        "world_name": "W",
        "settings": {"autoplace_controls": {"coal": {"size": 99}}},
    }
    sanitized = {
        "world_name": "W",
        "settings": {"autoplace_controls": {"coal": {"size": 6.0}}},
    }
    first = client.post("/api/world-builder/config-hash", json=payload).get_json()["config_hash"]
    second = client.post("/api/world-builder/config-hash", json=sanitized).get_json()["config_hash"]
    assert first == second


def test_routes_tolerate_non_dict_settings(client, monkeypatch):
    captured = _capture_generate_preview(monkeypatch)
    response = client.post("/api/world-builder/preview", json={"world_name": "W", "settings": "x", "map_settings": [1]})
    assert response.status_code == 200
    assert captured["config"].settings == {}
    assert captured["config"].map_settings == {}
