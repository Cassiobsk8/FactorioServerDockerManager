from __future__ import annotations

import json
import logging
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

import pytest

from backend.config import BASE_DIR, SAVE_DIR
from backend.services import world_builder_service
from backend.services.world_builder_service import (
    _cleanup_tempdir,
    _compute_config_hash,
    _get_map_gen_settings_defaults,
    _get_map_settings_defaults,
    _move_generated_file,
    _run_factorio,
    _write_map_gen_settings,
    _write_map_settings,
    clear_preview_cache,
    create_world,
    generate_preview,
    list_planets,
    PREVIEWS_DIR,
    WorldConfig,
    validate_factorio_binary,
)
from backend.services.world_config import WorldConfig as WorldConfigDataclass


class DummyWorldConfig(WorldConfigDataclass):
    pass


ELF_MAGIC = b"\x7fELF" + b"\x00" * 100


def _write_fake_elf(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(ELF_MAGIC)


def test_list_planets_returns_default_planets():
    assert list_planets() == ["nauvis", "vulcanus", "fulgora", "gleba", "aquilo"]

def test_compute_config_hash_is_deterministic():
    config = DummyWorldConfig(world_name="Mundo", planet="nauvis")
    first = _compute_config_hash(config)
    second = _compute_config_hash(config)
    assert first == second
    assert len(first) == 64


def test_compute_config_hash_differs_on_seed():
    config_a = DummyWorldConfig(world_name="Mundo", seed="1", random_seed=False)
    config_b = DummyWorldConfig(world_name="Mundo", seed="2", random_seed=False)
    assert _compute_config_hash(config_a) != _compute_config_hash(config_b)


def test_validate_requires_world_name():
    config = DummyWorldConfig(world_name="")
    assert "world_name is required" in config.validate()

    config = DummyWorldConfig(world_name="   ")
    assert "world_name is required" in config.validate()


def test_validate_rejects_unknown_planet():
    config = DummyWorldConfig(world_name="ok", planet="mars")
    errors = config.validate()
    assert any("unsupported planet" in e for e in errors)


def test_generate_preview_creates_file_and_returns_url(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "preview.png").write_text("png")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    result = generate_preview(config)

    assert result["status"] == "ready"
    assert result["preview_hash"] in result["preview_url"]
    assert (previews_dir / f"{result['preview_hash']}.png").exists()


def test_generate_preview_returns_existing_without_regen(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    (tmp_path / "factorio" / "bin" / "x64").mkdir(parents=True, exist_ok=True)
    _write_fake_elf(tmp_path / "factorio" / "bin" / "x64" / "factorio")

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    config_hash = _compute_config_hash(config)
    (previews_dir / f"{config_hash}.png").write_text("png")

    run_called = False

    def mock_run(*args, **kwargs):
        nonlocal run_called
        run_called = True
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    result = generate_preview(config)
    assert result["status"] == "ready"
    assert not run_called


def test_create_world_creates_save_and_returns_metadata(tmp_path, monkeypatch):
    saves_dir = tmp_path / "saves"
    saves_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", saves_dir)
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        for arg in cmd:
            if arg.startswith("--create="):
                target = Path(arg.split("=", 1)[1])
                target.write_text("zip")
                break
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "preview.png").write_text("png")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="NewWorld", planet="nauvis")
    preview = generate_preview(config)
    result = create_world(config, preview["preview_hash"])

    assert result["status"] == "created"
    assert result["save_file"] == "NewWorld.zip"
    assert (saves_dir / "NewWorld.zip").exists()


def test_create_world_conflicts_on_existing_save(tmp_path, monkeypatch):
    saves_dir = tmp_path / "saves"
    saves_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", saves_dir)
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    (saves_dir / "Exists.zip").write_text("x")

    config = DummyWorldConfig(world_name="Exists", planet="nauvis")
    config_hash = _compute_config_hash(config)
    (previews_dir / f"{config_hash}.png").write_text("png")

    with pytest.raises(FileExistsError, match="Save already exists"):
        create_world(config, config_hash)


def test_create_world_rejects_mismatched_preview_hash(tmp_path, monkeypatch):
    saves_dir = tmp_path / "saves"
    saves_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", saves_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    (tmp_path / "factorio" / "bin" / "x64").mkdir(parents=True, exist_ok=True)
    _write_fake_elf(tmp_path / "factorio" / "bin" / "x64" / "factorio")

    config = DummyWorldConfig(world_name="Mundo", planet="nauvis")
    with pytest.raises(ValueError, match="Preview hash does not match"):
        create_world(config, preview_hash="bad-hash")


def test_validate_factorio_binary_accepts_elf_magic(tmp_path, monkeypatch):
    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    _write_fake_elf(factorio_bin)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    result = validate_factorio_binary()
    assert result["valid"] is True
    assert result["reason"] == "ok"


def test_validate_factorio_binary_rejects_python_script(tmp_path, monkeypatch):
    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    factorio_bin.write_text("#!/usr/bin/env python3\n")

    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    result = validate_factorio_binary()
    assert result["valid"] is False
    assert result["reason"] == "placeholder"
    assert "indisponível" in result.get("message", "")


def test_validate_factorio_binary_rejects_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "missing")

    result = validate_factorio_binary()
    assert result["valid"] is False
    assert result["reason"] == "not_installed"
    assert result["message"] is not None


def test_validate_factorio_binary_returns_controlled_state_for_read_error(tmp_path, monkeypatch):
    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    def mock_open(*args, **kwargs):
        raise OSError("Permission denied")

    monkeypatch.setattr("builtins.open", mock_open)

    result = validate_factorio_binary()
    assert result["valid"] is False
    assert result["reason"] == "placeholder"
    assert "readable" in result.get("message", "")


def test_generate_preview_uses_official_parameters(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    captured_cmd = []

    def mock_run(cmd, **kwargs):
        captured_cmd.extend(cmd)
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "preview.png").write_text("png")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(
        world_name="TestWorld",
        seed="12345",
        random_seed=False,
        planet="nauvis",
    )
    generate_preview(config)

    assert captured_cmd[0] == str(factorio_bin)
    assert "--generate-map-preview" in captured_cmd
    assert "preview.png" in captured_cmd
    assert any(arg.startswith("--map-gen-seed=") for arg in captured_cmd)
    assert "--map-preview-size" in captured_cmd
    assert "2048" in captured_cmd
    assert any(arg.startswith("--map-preview-planet=") for arg in captured_cmd)


def test_generate_preview_with_custom_settings(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    captured_cmd = []

    def mock_run(cmd, **kwargs):
        captured_cmd.extend(cmd)
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "preview.png").write_text("png")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(
        world_name="TestWorld",
        seed="42",
        random_seed=False,
        planet="vulcanus",
        settings={"water": 0.5},
        map_settings={"difficulty_settings": {"recipe_difficulty": 2}},
    )
    generate_preview(config)

    assert "--generate-map-preview" in captured_cmd
    assert any(arg.startswith("--map-gen-settings=") for arg in captured_cmd)
    assert any(arg.startswith("--map-settings=") for arg in captured_cmd)
    assert any(arg.startswith("--map-preview-planet=") for arg in captured_cmd)
    assert any(arg.startswith("--map-gen-seed=") for arg in captured_cmd)


def test_create_world_uses_official_parameters(tmp_path, monkeypatch):
    saves_dir = tmp_path / "saves"
    saves_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", saves_dir)
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    captured_cmd = []

    def mock_run(cmd, **kwargs):
        captured_cmd.extend(cmd)
        for arg in cmd:
            if arg.startswith("--create="):
                target = Path(arg.split("=", 1)[1])
                target.write_text("zip")
                break
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "preview.png").write_text("png")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(
        world_name="NewWorld",
        seed="999",
        random_seed=False,
        planet="nauvis",
    )
    preview = generate_preview(config)
    create_world(config, preview["preview_hash"])

    assert any(arg.startswith("--create=") for arg in captured_cmd)
    assert "--map-gen-seed=999" in captured_cmd
    assert any(arg.startswith("--map-gen-settings=") for arg in captured_cmd)


def test_generate_preview_handles_executable_error(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        raise subprocess.CalledProcessError(
            returncode=1,
            cmd=cmd,
            stderr="Some Factorio error",
        )

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    with pytest.raises(RuntimeError, match="Failed to generate preview"):
        generate_preview(config)


def test_generate_preview_diagnostics_on_missing_png(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "factorio-current.log").write_text("log")
        (cwd / "map-gen-settings.json").write_text("{}")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    with pytest.raises(RuntimeError) as exc_info:
        generate_preview(config)

    message = str(exc_info.value)
    assert "preview.png existe: False" in message
    assert "PNGs encontrados: nenhum" in message
    assert "factorio-current.log" in message
    assert "map-gen-settings.json" in message
    assert "Comando:" in message
    assert "cwd:" in message
    assert "return code:" in message


def test_generate_preview_reports_factorio_process_failure(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    _write_fake_elf(factorio_bin)

    def mock_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="Factorio failure", stderr="noise expression failed")

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    with pytest.raises(RuntimeError, match="Factorio falhou ao gerar preview") as exc_info:
        generate_preview(DummyWorldConfig(world_name="TestWorld", planet="nauvis"))

    assert "return code: 1" in str(exc_info.value)
    assert "noise expression failed" in str(exc_info.value)


def test_generate_preview_diagnostics_lists_any_png(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "other.png").write_text("png")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    with pytest.raises(RuntimeError) as exc_info:
        generate_preview(config)

    message = str(exc_info.value)
    assert "PNGs encontrados: ['other.png']" in message
    assert "other.png" in message


def test_generate_preview_diagnostics_on_process_error(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "factorio-current.log").write_text("log")
        raise subprocess.CalledProcessError(
            returncode=1,
            cmd=cmd,
            stderr="Some Factorio error",
        )

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    with pytest.raises(RuntimeError) as exc_info:
        generate_preview(config)

    message = str(exc_info.value)
    assert "Failed to generate preview" in message
    assert "Comando:" in message
    assert "cwd:" in message
    assert "stderr: Some Factorio error" in message
    assert "return code: 1" in message
    assert "factorio-current.log" in message
    assert "arquivos no diretório temporário:" in message
    saves_dir = tmp_path / "saves"
    saves_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", saves_dir)
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        raise subprocess.CalledProcessError(
            returncode=1,
            cmd=cmd,
            stderr="Some Factorio error",
        )

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    config_hash = _compute_config_hash(config)
    (previews_dir / f"{config_hash}.png").write_text("png")

    with pytest.raises(RuntimeError, match="Failed to create world"):
        create_world(config, config_hash)


def test_generate_preview_handles_permission_error(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "preview.png").write_text("png")
        os.chmod(cwd, stat.S_IRUSR)
        raise PermissionError("Permission denied")

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    with pytest.raises(PermissionError):
        generate_preview(config)


def test_generate_preview_handles_missing_binary(tmp_path, monkeypatch):
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "missing")

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    with pytest.raises(RuntimeError, match="Factorio installation is not complete"):
        generate_preview(config)


def test_generate_preview_cleans_tempdir_on_success(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    original_mkdtemp = tempfile.mkdtemp
    created_dirs = []

    def tracking_mkdtemp(*args, **kwargs):
        result = original_mkdtemp(*args, **kwargs)
        created_dirs.append(Path(result))
        return result

    monkeypatch.setattr(tempfile, "mkdtemp", tracking_mkdtemp)

    def mock_run(cmd, **kwargs):
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "preview.png").write_text("png")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    generate_preview(config)

    assert len(created_dirs) == 1
    assert not created_dirs[0].exists()


def test_generate_preview_cleans_tempdir_on_failure(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    original_mkdtemp = tempfile.mkdtemp
    created_dirs = []

    def tracking_mkdtemp(*args, **kwargs):
        result = original_mkdtemp(*args, **kwargs)
        created_dirs.append(Path(result))
        return result

    monkeypatch.setattr(tempfile, "mkdtemp", tracking_mkdtemp)

    def mock_run(cmd, **kwargs):
        raise subprocess.CalledProcessError(
            returncode=1,
            cmd=cmd,
            stderr="Some Factorio error",
        )

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    with pytest.raises(RuntimeError, match="Failed to generate preview"):
        generate_preview(config)

    assert len(created_dirs) == 1
    assert not created_dirs[0].exists()


def test_create_world_cleans_tempdir_on_success(tmp_path, monkeypatch):
    saves_dir = tmp_path / "saves"
    saves_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", saves_dir)
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    original_mkdtemp = tempfile.mkdtemp
    created_dirs = []

    def tracking_mkdtemp(*args, **kwargs):
        result = original_mkdtemp(*args, **kwargs)
        created_dirs.append(Path(result))
        return result

    monkeypatch.setattr(tempfile, "mkdtemp", tracking_mkdtemp)

    def mock_run(cmd, **kwargs):
        for arg in cmd:
            if arg.startswith("--create="):
                target = Path(arg.split("=", 1)[1])
                target.write_text("zip")
                break
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "preview.png").write_text("png")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="NewWorld", planet="nauvis")
    preview = generate_preview(config)
    create_world(config, preview["preview_hash"])

    assert len(created_dirs) >= 1
    for d in created_dirs:
        assert not d.exists()


def test_create_world_cleans_tempdir_on_failure(tmp_path, monkeypatch):
    saves_dir = tmp_path / "saves"
    saves_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", saves_dir)
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    original_mkdtemp = tempfile.mkdtemp
    created_dirs = []

    def tracking_mkdtemp(*args, **kwargs):
        result = original_mkdtemp(*args, **kwargs)
        created_dirs.append(Path(result))
        return result

    monkeypatch.setattr(tempfile, "mkdtemp", tracking_mkdtemp)

    def mock_run(cmd, **kwargs):
        raise subprocess.CalledProcessError(
            returncode=1,
            cmd=cmd,
            stderr="Some Factorio error",
        )

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    config_hash = _compute_config_hash(config)
    (previews_dir / f"{config_hash}.png").write_text("png")

    with pytest.raises(RuntimeError, match="Failed to create world"):
        create_world(config, config_hash)

    assert len(created_dirs) == 1
    assert not created_dirs[0].exists()


def test_cleanup_tempdir_removes_directory(tmp_path):
    target = tmp_path / "to-remove"
    target.mkdir()
    (target / "file.txt").write_text("x")
    assert target.exists()

    _cleanup_tempdir(target)

    assert not target.exists()


def test_cleanup_tempdir_handles_missing_directory(tmp_path):
    target = tmp_path / "does-not-exist"
    _cleanup_tempdir(target)


def test_cleanup_tempdir_handles_permission_error(tmp_path, monkeypatch):
    target = tmp_path / "readonly"
    target.mkdir()
    (target / "file.txt").write_text("x")
    target.chmod(stat.S_IRUSR)

    def mock_rmtree(path, *args, **kwargs):
        raise PermissionError("Permission denied")

    monkeypatch.setattr(shutil, "rmtree", mock_rmtree)

    _cleanup_tempdir(target)


def test_generate_preview_handles_timeout(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 300)

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    with pytest.raises(RuntimeError, match="timed out"):
        generate_preview(config)


def test_create_world_handles_timeout(tmp_path, monkeypatch):
    saves_dir = tmp_path / "saves"
    saves_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", saves_dir)
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    def mock_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 300)

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="TestWorld", planet="nauvis")
    config_hash = _compute_config_hash(config)
    (previews_dir / f"{config_hash}.png").write_text("png")

    with pytest.raises(RuntimeError, match="timed out"):
        create_world(config, config_hash)


def test_write_map_gen_settings_creates_file(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        seed="123",
        random_seed=False,
        planet="nauvis",
        settings={"autoplace_controls": {"water": {"size": 0.5}}},
    )
    result = _write_map_gen_settings(config, tmp_path)

    assert result is not None
    assert result.exists()
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["seed"] == 123
    assert data["autoplace_controls"]["water"]["size"] == 0.5
    assert "planet" not in data


def test_write_map_gen_settings_returns_defaults_when_empty(tmp_path):
    config = DummyWorldConfig(world_name="Test")
    result = _write_map_gen_settings(config, tmp_path)

    assert result is not None
    assert result.exists()
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["width"] == 0
    assert data["height"] == 0
    assert data["starting_area"] == 1
    assert data["peaceful_mode"] is False
    assert data["autoplace_controls"]["coal"] == {"frequency": 1, "size": 1, "richness": 1}
    assert data["autoplace_controls"]["water"] == {"frequency": 1, "size": 1, "richness": 1}
    assert data["autoplace_controls"]["enemy-base"] == {"frequency": 1, "size": 1, "richness": 1}
    assert data["cliff_settings"]["name"] == "cliff"
    assert data["property_expression_names"]["control:moisture:frequency"] == "1"
    assert data["starting_points"] == [{"x": 0, "y": 0}]
    assert data["seed"] is None
    assert "_seed_comment" in data
    assert "_comment_width+height" in data
    assert "_starting_area_comment" in data
    assert "_property_expression_names_comment" in data
    assert "no_enemies_mode" not in data
    assert "default_enable_all_autoplace_controls" not in data
    assert "planet" not in data


def test_write_map_gen_settings_with_autoplace_controls(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        seed="123",
        random_seed=False,
        planet="nauvis",
        settings={
            "autoplace_controls": {
                "coal": {"frequency": 2, "size": 3, "richness": 4},
            }
        },
    )
    result = _write_map_gen_settings(config, tmp_path)

    assert result is not None
    assert result.exists()
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["coal"]["frequency"] == 2
    assert data["autoplace_controls"]["coal"]["size"] == 3
    assert data["autoplace_controls"]["coal"]["richness"] == 4
    assert data["autoplace_controls"]["enemy-base"] == {"frequency": 1, "size": 1, "richness": 1}
    assert data["seed"] == 123
    assert "planet" not in data


def test_write_map_gen_settings_completes_partial_autoplace_controls(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"coal": {"frequency": 2}}},
    )

    result = _write_map_gen_settings(config, tmp_path)

    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["coal"] == {
        "frequency": 2,
        "size": 1,
        "richness": 1,
    }


def test_write_map_gen_settings_keeps_water_inside_autoplace_controls(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"water": {"frequency": 1, "size": 0, "richness": 1}}},
    )

    result = _write_map_gen_settings(config, tmp_path)

    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["water"] == {"frequency": 1, "size": 0, "richness": 1}


def test_write_map_gen_settings_does_not_convert_water_sliders(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"water": {"frequency": 2, "size": 3, "richness": 4}}},
    )

    result = _write_map_gen_settings(config, tmp_path)

    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["water"] == {"frequency": 2, "size": 3, "richness": 4}


def test_write_map_gen_settings_supports_extra_official_fields(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={
            "no_enemies_mode": True,
            "default_enable_all_autoplace_controls": False,
            "territory_settings": {
                "enabled": True,
                "force": 2,
                "chunk_padding": 5,
            },
        },
    )

    result = _write_map_gen_settings(config, tmp_path)

    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["no_enemies_mode"] is True
    assert data["default_enable_all_autoplace_controls"] is False
    assert data["territory_settings"]["enabled"] is True
    assert data["territory_settings"]["force"] == 2
    assert data["territory_settings"]["chunk_padding"] == 5


def test_write_map_gen_settings_deep_merges_nested_objects(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={
            "cliff_settings": {"richness": 5},
            "property_expression_names": {"control:moisture:frequency": "2"},
        },
    )

    result = _write_map_gen_settings(config, tmp_path)

    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["cliff_settings"]["name"] == "cliff"
    assert data["cliff_settings"]["cliff_elevation_0"] == 10
    assert data["cliff_settings"]["richness"] == 5
    assert data["property_expression_names"]["control:moisture:bias"] == "0"
    assert data["property_expression_names"]["control:moisture:frequency"] == "2"


def test_write_map_gen_settings_does_not_affect_non_cliff_controls(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"coal": {"richness": 5}, "iron-ore": {"frequency": 2}}},
    )
    result = _write_map_gen_settings(config, tmp_path)

    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["coal"]["richness"] == 5
    assert data["autoplace_controls"]["iron-ore"]["frequency"] == 2


def test_write_map_gen_settings_keeps_cliff_controls_in_autoplace(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"nauvis_cliff": {"frequency": 1, "size": 0, "richness": 3}}},
    )
    result = _write_map_gen_settings(config, tmp_path)

    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["nauvis_cliff"] == {"frequency": 1, "size": 0, "richness": 3}
    assert data["cliff_settings"]["richness"] == 1


def test_write_map_gen_settings_cliff_size_zero_disables_cliffs(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"nauvis_cliff": {"frequency": 2, "size": 0, "richness": 3}}},
    )
    result = _write_map_gen_settings(config, tmp_path)

    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["nauvis_cliff"]["size"] == 0
    assert data["autoplace_controls"]["nauvis_cliff"]["frequency"] == 2
    assert data["autoplace_controls"]["nauvis_cliff"]["richness"] == 3


def test_write_map_settings_creates_file(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        map_settings={"difficulty_settings": {"technology_price_multiplier": 2}},
    )
    result = _write_map_settings(config, tmp_path)

    assert result is not None
    assert result.exists()
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["difficulty_settings"]["technology_price_multiplier"] == 2
    assert data["difficulty_settings"]["spoil_time_modifier"] == 1
    assert data["pollution"]["enabled"] is True
    assert data["enemy_evolution"]["enabled"] is True
    assert data["max_failed_behavior_count"] == 3


def test_write_map_settings_returns_defaults_when_empty(tmp_path):
    config = DummyWorldConfig(world_name="Test")
    result = _write_map_settings(config, tmp_path)

    assert result is not None
    assert result.exists()
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["difficulty_settings"]["technology_price_multiplier"] == 1
    assert data["pollution"]["diffusion_ratio"] == 0.02
    assert data["enemy_evolution"]["time_factor"] == 0.000004
    assert data["enemy_expansion"]["max_expansion_distance"] == 7
    assert data["unit_group"]["min_group_gathering_time"] == 3600
    assert data["steering"]["default"]["radius"] == 1.2
    assert data["path_finder"]["fwd2bwd_ratio"] == 5
    assert data["asteroids"]["spawning_rate"] == 1
    assert data["max_failed_behavior_count"] == 3


def test_write_map_settings_uses_fallback_when_defaults_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(world_builder_service, "is_server_installed", lambda: False)
    monkeypatch.setattr(world_builder_service, "_factorio_paths_logged", True)

    config = DummyWorldConfig(world_name="Test")
    result = _write_map_settings(config, tmp_path)

    assert result is not None
    assert result.exists()
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["difficulty_settings"]["technology_price_multiplier"] == 1
    assert data["pollution"]["enabled"] is True
    assert data["pollution"]["diffusion_ratio"] == 0.02
    assert data["enemy_evolution"]["enabled"] is True
    assert data["enemy_evolution"]["time_factor"] == 0.000004
    assert data["enemy_expansion"]["max_expansion_distance"] == 7
    assert data["unit_group"]["min_group_gathering_time"] == 3600
    assert data["path_finder"]["fwd2bwd_ratio"] == 5
    assert data["asteroids"]["spawning_rate"] == 1
    assert data["max_failed_behavior_count"] == 3


def test_write_map_settings_merges_user_settings_into_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(world_builder_service, "is_server_installed", lambda: False)
    monkeypatch.setattr(world_builder_service, "_factorio_paths_logged", True)

    config = DummyWorldConfig(
        world_name="Test",
        map_settings={"difficulty_settings": {"technology_price_multiplier": 2}},
    )
    result = _write_map_settings(config, tmp_path)

    assert result is not None
    assert result.exists()
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["difficulty_settings"]["technology_price_multiplier"] == 2
    assert data["difficulty_settings"]["spoil_time_modifier"] == 1
    assert data["pollution"]["enabled"] is True
    assert data["enemy_evolution"]["enabled"] is True
    assert data["max_failed_behavior_count"] == 3


def test_preview_and_create_use_same_map_settings(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", tmp_path / "saves")
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")

    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)

    fake_module_file = tmp_path / "backend" / "services" / "world_builder_service.py"
    fake_module_file.parent.mkdir(parents=True, exist_ok=True)
    fake_module_file.write_text("")
    monkeypatch.setattr(world_builder_service, "__file__", str(fake_module_file))

    captured_map_settings_contents = []

    original_write_map_settings = world_builder_service._write_map_settings

    def capturing_write_map_settings(config, directory):
        path = original_write_map_settings(config, directory)
        if path and path.exists():
            captured_map_settings_contents.append(path.read_text(encoding="utf-8"))
        return path

    monkeypatch.setattr(
        world_builder_service,
        "_write_map_settings",
        capturing_write_map_settings,
    )

    def mock_run(cmd, **kwargs):
        for arg in cmd:
            if arg.startswith("--create="):
                target = Path(arg.split("=", 1)[1])
                target.write_text("zip")
                break
        cwd = Path(kwargs.get("cwd", "."))
        (cwd / "preview.png").write_text("png")
        return None

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)

    config = DummyWorldConfig(world_name="SameSettings", planet="nauvis")
    preview = generate_preview(config)
    create_world(config, preview["preview_hash"])

    assert len(captured_map_settings_contents) == 2
    preview_settings = json.loads(captured_map_settings_contents[0])
    create_settings = json.loads(captured_map_settings_contents[1])
    assert preview_settings == create_settings
    assert "pollution" in preview_settings
    assert "pollution" in create_settings


def test_run_factorio_captures_execution_details(tmp_path):
    factorio_bin = tmp_path / "factorio" / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    factorio_bin.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    factorio_bin.chmod(0o755)

    exec_info = _run_factorio([str(factorio_bin)], tmp_path)

    assert exec_info["return_code"] == 0
    assert "ok" in exec_info["stdout"]
    assert exec_info["elapsed_seconds"] >= 0
    assert len(exec_info["command"]) == 1





def test_clear_preview_cache_removes_files(tmp_path, monkeypatch):
    previews_dir = tmp_path / "previews"
    previews_dir.mkdir(parents=True, exist_ok=True)
    (previews_dir / "old1.png").write_text("png1", encoding="utf-8")
    (previews_dir / "old2.png").write_text("png2", encoding="utf-8")
    subdir = previews_dir / "sub"
    subdir.mkdir(parents=True, exist_ok=True)
    (subdir / "nested.txt").write_text("nested", encoding="utf-8")

    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)

    result = world_builder_service.clear_preview_cache()

    assert result["status"] == "cleared"
    assert result["removed"] == 3
    assert not previews_dir.exists() or not any(previews_dir.iterdir())


def test_clear_preview_cache_handles_missing_directory(tmp_path, monkeypatch):
    previews_dir = tmp_path / "missing_previews"
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)

    result = world_builder_service.clear_preview_cache()

    assert result["status"] == "cleared"
    assert result["removed"] == 0
    assert result["previews_dir"] == str(previews_dir)


def test_official_defaults_skipped_when_server_not_installed(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", tmp_path / "factorio")
    monkeypatch.setattr(world_builder_service, "is_server_installed", lambda: False)
    monkeypatch.setattr(world_builder_service, "_factorio_paths_logged", False)

    caplog.set_level(logging.INFO, logger="fsm.world_builder")

    map_gen = _get_map_gen_settings_defaults()
    map_settings = _get_map_settings_defaults()

    assert map_gen == {}
    assert map_settings == {}
    assert "Factorio installation not found." in caplog.text
    assert "Official defaults not loaded." in caplog.text
    assert "Failed to load official defaults" not in caplog.text


def test_official_defaults_loaded_when_server_installed(tmp_path, monkeypatch, caplog):
    install_dir = tmp_path / "factorio"
    install_dir.mkdir(parents=True, exist_ok=True)
    data_dir = install_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    bin_dir = install_dir / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    factorio_bin = bin_dir / "factorio"
    factorio_bin.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    factorio_bin.chmod(0o755)

    map_gen_path = data_dir / "map-gen-settings.example.json"
    map_gen_path.write_text(json.dumps({"autoplace_controls": {"coal": {"frequency": 1}}}, indent=2), encoding="utf-8")
    map_settings_path = data_dir / "map-settings.example.json"
    map_settings_path.write_text(json.dumps({"difficulty_settings": {"technology_price_multiplier": 1}}, indent=2), encoding="utf-8")

    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", install_dir)
    monkeypatch.setattr(world_builder_service, "_MAP_GEN_SETTINGS_DEFAULTS_PATH", map_gen_path)
    monkeypatch.setattr(world_builder_service, "_MAP_SETTINGS_DEFAULTS_PATH", map_settings_path)
    monkeypatch.setattr(world_builder_service, "is_server_installed", lambda: True)
    monkeypatch.setattr(world_builder_service, "_factorio_paths_logged", False)

    caplog.set_level(logging.INFO, logger="fsm.world_builder")

    map_gen = _get_map_gen_settings_defaults()
    map_settings = _get_map_settings_defaults()

    assert map_gen == {"autoplace_controls": {"coal": {"frequency": 1}}}
    assert map_settings == {"difficulty_settings": {"technology_price_multiplier": 1}}
    assert "Factorio installation found." in caplog.text
    assert "map-gen-settings.example.json loaded." in caplog.text
    assert "map-settings.example.json loaded." in caplog.text


def test_official_defaults_error_when_installation_incomplete(tmp_path, monkeypatch, caplog):
    install_dir = tmp_path / "factorio"
    install_dir.mkdir(parents=True, exist_ok=True)
    data_dir = install_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    bin_dir = install_dir / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    factorio_bin = bin_dir / "factorio"
    factorio_bin.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    factorio_bin.chmod(0o755)

    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", install_dir)
    monkeypatch.setattr(world_builder_service, "_MAP_GEN_SETTINGS_DEFAULTS_PATH", data_dir / "missing.json")
    monkeypatch.setattr(world_builder_service, "_MAP_SETTINGS_DEFAULTS_PATH", data_dir / "missing.json")
    monkeypatch.setattr(world_builder_service, "is_server_installed", lambda: True)
    monkeypatch.setattr(world_builder_service, "_factorio_paths_logged", False)

    caplog.set_level(logging.ERROR, logger="fsm.world_builder")

    map_gen = _get_map_gen_settings_defaults()
    map_settings = _get_map_settings_defaults()

    assert map_gen == {}
    assert map_settings == {}
    assert "Factorio installation detected, but official example files could not be found." in caplog.text


def test_move_generated_file_same_filesystem(tmp_path):
    src = tmp_path / "src" / "file.txt"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("content")
    dst = tmp_path / "dst" / "file.txt"

    _move_generated_file(src, dst)

    assert not src.exists()
    assert dst.exists()
    assert dst.read_text() == "content"


def test_move_generated_file_cross_filesystem(tmp_path, monkeypatch):
    src = tmp_path / "src" / "file.txt"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("content")
    dst = tmp_path / "dst" / "file.txt"

    def mock_move(s, d):
        raise OSError(18, "Invalid cross-device link")

    monkeypatch.setattr(shutil, "move", mock_move)

    with pytest.raises(OSError, match="Invalid cross-device link"):
        _move_generated_file(src, dst)


def test_move_generated_file_creates_destination_dir(tmp_path):
    src = tmp_path / "src" / "file.txt"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("content")
    dst = tmp_path / "deep" / "nested" / "dir" / "file.txt"

    _move_generated_file(src, dst)

    assert not src.exists()
    assert dst.exists()


def test_move_generated_file_missing_source(tmp_path):
    src = tmp_path / "src" / "missing.txt"
    dst = tmp_path / "dst" / "file.txt"

    with pytest.raises(FileNotFoundError):
        _move_generated_file(src, dst)


def test_move_generated_file_failure_during_move(tmp_path, monkeypatch):
    src = tmp_path / "src" / "file.txt"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("content")
    dst = tmp_path / "dst" / "file.txt"

    def mock_move(s, d):
        raise PermissionError("Permission denied")

    monkeypatch.setattr(shutil, "move", mock_move)

    with pytest.raises(PermissionError, match="Permission denied"):
        _move_generated_file(src, dst)


def test_write_map_gen_settings_water_always_has_richness(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"water": {"frequency": 2, "size": 3}}},
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["water"] == {"frequency": 2, "size": 3, "richness": 1}


def test_write_map_gen_settings_trees_always_has_richness(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"trees": {"frequency": 2, "size": 3}}},
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["trees"] == {"frequency": 2, "size": 3, "richness": 1}


def test_write_map_gen_settings_rocks_always_has_richness(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"rocks": {"frequency": 2, "size": 3}}},
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["rocks"] == {"frequency": 2, "size": 3, "richness": 1}


def test_write_map_gen_settings_starting_area_moisture_always_has_richness(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"starting_area_moisture": {"frequency": 2, "size": 3}}},
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["starting_area_moisture"] == {"frequency": 2, "size": 3, "richness": 1}


def test_write_map_gen_settings_disabling_preserves_frequency_and_richness(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"coal": {"frequency": 3, "size": 2, "richness": 4}}},
    )

    config.settings["autoplace_controls"]["coal"]["size"] = 0
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["coal"]["size"] == 0
    assert data["autoplace_controls"]["coal"]["frequency"] == 3
    assert data["autoplace_controls"]["coal"]["richness"] == 4


def test_write_map_gen_settings_cliff_settings_not_modified_by_cliff_controls(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={
            "autoplace_controls": {"nauvis_cliff": {"frequency": 1, "size": 0, "richness": 3}},
            "cliff_settings": {"richness": 5},
        },
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["nauvis_cliff"]["frequency"] == 1
    assert data["autoplace_controls"]["nauvis_cliff"]["size"] == 0
    assert data["autoplace_controls"]["nauvis_cliff"]["richness"] == 3
    assert data["cliff_settings"]["richness"] == 5


def test_write_map_gen_settings_all_resources_have_all_three_keys(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={
            "autoplace_controls": {
                "coal": {"frequency": 1, "size": 1, "richness": 1},
                "iron-ore": {"frequency": 1, "size": 1, "richness": 1},
                "copper-ore": {"frequency": 1, "size": 1, "richness": 1},
                "stone": {"frequency": 1, "size": 1, "richness": 1},
                "uranium-ore": {"frequency": 1, "size": 1, "richness": 1},
                "crude-oil": {"frequency": 1, "size": 1, "richness": 1},
            }
        },
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    for resource in ["coal", "iron-ore", "copper-ore", "stone", "uranium-ore", "crude-oil"]:
        assert set(data["autoplace_controls"][resource].keys()) == {"frequency", "size", "richness"}


def test_write_map_gen_settings_water_has_all_three_keys(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"water": {"frequency": 1, "size": 1, "richness": 1}}},
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert set(data["autoplace_controls"]["water"].keys()) == {"frequency", "size", "richness"}


def test_write_map_gen_settings_trees_has_all_three_keys(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"trees": {"frequency": 1, "size": 1, "richness": 1}}},
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert set(data["autoplace_controls"]["trees"].keys()) == {"frequency", "size", "richness"}


def test_write_map_gen_settings_rocks_has_all_three_keys(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"rocks": {"frequency": 1, "size": 1, "richness": 1}}},
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert set(data["autoplace_controls"]["rocks"].keys()) == {"frequency", "size", "richness"}


def test_write_map_gen_settings_starting_area_moisture_has_all_three_keys(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={"autoplace_controls": {"starting_area_moisture": {"frequency": 1, "size": 1, "richness": 1}}},
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert set(data["autoplace_controls"]["starting_area_moisture"].keys()) == {"frequency", "size", "richness"}


def test_write_map_gen_settings_all_controls_have_all_three_keys(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={
            "autoplace_controls": {
                "water": {"frequency": 1, "size": 1, "richness": 1},
                "trees": {"frequency": 1, "size": 1, "richness": 1},
                "rocks": {"frequency": 1, "size": 1, "richness": 1},
                "starting_area_moisture": {"frequency": 1, "size": 1, "richness": 1},
                "nauvis_cliff": {"frequency": 1, "size": 2, "richness": 1},
                "gleba_cliff": {"frequency": 1, "size": 2, "richness": 1},
                "fulgora_cliff": {"frequency": 1, "size": 2, "richness": 1},
            }
        },
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    for control_id, expected in config.settings["autoplace_controls"].items():
        assert data["autoplace_controls"][control_id] == expected


def test_write_map_gen_settings_independence_between_controls(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={
            "autoplace_controls": {
                "coal": {"frequency": 2, "size": 3, "richness": 4},
                "iron-ore": {"frequency": 5, "size": 6, "richness": 7},
                "water": {"frequency": 8, "size": 0, "richness": 9},
            }
        },
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["coal"] == {"frequency": 2, "size": 3, "richness": 4}
    assert data["autoplace_controls"]["iron-ore"] == {"frequency": 5, "size": 6, "richness": 7}
    assert data["autoplace_controls"]["water"] == {"frequency": 8, "size": 0, "richness": 9}


def test_write_map_gen_settings_preserves_user_values_when_disabling(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={
            "autoplace_controls": {
                "coal": {"frequency": 3, "size": 2, "richness": 5},
            }
        },
    )
    config.settings["autoplace_controls"]["coal"]["size"] = 0
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["coal"] == {"frequency": 3, "size": 0, "richness": 5}


def test_write_map_gen_settings_preserves_user_values_when_reenabling(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={
            "autoplace_controls": {
                "coal": {"frequency": 4, "size": 0, "richness": 6},
            }
        },
    )
    config.settings["autoplace_controls"]["coal"]["size"] = 2
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["coal"] == {"frequency": 4, "size": 2, "richness": 6}


def test_write_map_gen_settings_all_resources_disabled(tmp_path):
    config = DummyWorldConfig(
        world_name="Test",
        settings={
            "autoplace_controls": {
                "coal": {"frequency": 2, "size": 0, "richness": 3},
                "iron-ore": {"frequency": 4, "size": 0, "richness": 5},
                "copper-ore": {"frequency": 6, "size": 0, "richness": 7},
                "stone": {"frequency": 8, "size": 0, "richness": 9},
                "uranium-ore": {"frequency": 10, "size": 0, "richness": 11},
                "crude-oil": {"frequency": 12, "size": 0, "richness": 13},
            }
        },
    )
    result = _write_map_gen_settings(config, tmp_path)
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["autoplace_controls"]["coal"]["size"] == 0
    assert data["autoplace_controls"]["iron-ore"]["size"] == 0
    assert data["autoplace_controls"]["copper-ore"]["size"] == 0
    assert data["autoplace_controls"]["stone"]["size"] == 0
    assert data["autoplace_controls"]["uranium-ore"]["size"] == 0
    assert data["autoplace_controls"]["crude-oil"]["size"] == 0


def _setup_fake_install(tmp_path, monkeypatch, with_mods=True):
    install = tmp_path / "factorio"
    factorio_bin = install / "bin" / "x64" / "factorio"
    factorio_bin.parent.mkdir(parents=True, exist_ok=True)
    _write_fake_elf(factorio_bin)
    if with_mods:
        (install / "mods").mkdir()
    previews_dir = tmp_path / "previews"
    save_dir = tmp_path / "saves"
    save_dir.mkdir()
    monkeypatch.setattr(world_builder_service, "INSTALL_DIR", install)
    monkeypatch.setattr(world_builder_service, "PREVIEWS_DIR", previews_dir)
    monkeypatch.setattr(world_builder_service, "SAVE_DIR", save_dir)
    monkeypatch.setattr(world_builder_service, "is_server_installed", lambda: False)
    return install, factorio_bin, previews_dir, save_dir


def test_preview_uses_isolated_write_data_and_server_mods(tmp_path, monkeypatch):
    install, factorio_bin, _, _ = _setup_fake_install(tmp_path, monkeypatch)
    captured = {}

    def mock_run(cmd, **kwargs):
        cwd = Path(kwargs["cwd"])
        captured["cmd"] = cmd
        captured["cwd"] = cwd
        captured["config_ini"] = (cwd / "config.ini").read_text(encoding="utf-8")
        (cwd / "preview.png").write_text("png")

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)
    generate_preview(DummyWorldConfig(world_name="W", seed="1", random_seed=False))

    cmd = captured["cmd"]
    assert cmd[:3] == [str(factorio_bin), "-c", str(captured["cwd"] / "config.ini")]
    assert f"--mod-directory={install / 'mods'}" in cmd
    assert f"read-data={install / 'data'}" in captured["config_ini"]
    assert f"write-data={captured['cwd']}" in captured["config_ini"]


def test_preview_without_mods_dir_omits_mod_directory(tmp_path, monkeypatch):
    _setup_fake_install(tmp_path, monkeypatch, with_mods=False)
    captured = []

    def mock_run(cmd, **kwargs):
        captured.extend(cmd)
        (Path(kwargs["cwd"]) / "preview.png").write_text("png")

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)
    generate_preview(DummyWorldConfig(world_name="W"))
    assert "-c" in captured
    assert not any(arg.startswith("--mod-directory") for arg in captured)


def test_preview_size_constant_is_used(tmp_path, monkeypatch):
    _setup_fake_install(tmp_path, monkeypatch)
    monkeypatch.setattr(world_builder_service, "PREVIEW_SIZE", 64)
    captured = []

    def mock_run(cmd, **kwargs):
        captured.extend(cmd)
        (Path(kwargs["cwd"]) / "preview.png").write_text("png")

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)
    generate_preview(DummyWorldConfig(world_name="W"))
    index = captured.index("--map-preview-size")
    assert captured[index + 1] == "64"


def test_create_world_uses_isolated_write_data(tmp_path, monkeypatch):
    install, factorio_bin, _, save_dir = _setup_fake_install(tmp_path, monkeypatch)
    captured = {}

    def mock_run(cmd, **kwargs):
        captured["cmd"] = cmd
        create_arg = next(a for a in cmd if a.startswith("--create="))
        Path(create_arg.split("=", 1)[1]).write_text("zip")

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)
    config = DummyWorldConfig(world_name="W")
    create_world(config, world_builder_service._compute_config_hash(config))

    assert captured["cmd"][1] == "-c"
    assert f"--mod-directory={install / 'mods'}" in captured["cmd"]
    assert (save_dir / "W.zip").exists()


def test_create_world_reports_factorio_error_on_nonzero_exit(tmp_path, monkeypatch):
    _setup_fake_install(tmp_path, monkeypatch)

    def mock_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            cmd, 1, stdout="   0.000 Error Util.cpp:81: Technology price multiplier must be >= 0.001.\n", stderr=""
        )

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)
    config = DummyWorldConfig(world_name="W")
    with pytest.raises(RuntimeError) as exc_info:
        create_world(config, world_builder_service._compute_config_hash(config))
    message = str(exc_info.value)
    assert "Factorio did not create the save file" in message
    assert "Erro do Factorio: 0.000 Error Util.cpp:81: Technology price multiplier must be >= 0.001." in message
    assert "return code: 1" in message


def test_preview_failure_summarizes_factorio_error_line(tmp_path, monkeypatch):
    _setup_fake_install(tmp_path, monkeypatch)

    def mock_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            cmd, 1, stdout="0.010 Info x\n   0.000 Error Util.cpp:81: \"bogus\" is not a valid autoplace control name.\n", stderr=""
        )

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)
    with pytest.raises(RuntimeError) as exc_info:
        generate_preview(DummyWorldConfig(world_name="W"))
    assert 'Erro do Factorio: 0.000 Error Util.cpp:81: "bogus" is not a valid autoplace control name.' in str(exc_info.value)


def test_run_factorio_serializes_concurrent_runs(tmp_path, monkeypatch):
    import threading
    import time as time_module

    active = {"now": 0, "max": 0}
    guard = threading.Lock()

    def mock_run(cmd, **kwargs):
        with guard:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        time_module.sleep(0.05)
        with guard:
            active["now"] -= 1

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)
    threads = [threading.Thread(target=_run_factorio, args=(["x"], tmp_path)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert active["max"] == 1


def test_preview_reuses_cache_filled_while_waiting(tmp_path, monkeypatch):
    _, _, previews_dir, _ = _setup_fake_install(tmp_path, monkeypatch)
    config = DummyWorldConfig(world_name="W")
    config_hash = world_builder_service._compute_config_hash(config)

    def mock_run(cmd, **kwargs):
        # Another request finished the same preview first; this run produced nothing.
        previews_dir.mkdir(parents=True, exist_ok=True)
        (previews_dir / f"{config_hash}.png").write_text("png")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

    monkeypatch.setattr(world_builder_service.subprocess, "run", mock_run)
    result = generate_preview(config)
    assert result["preview_hash"] == config_hash

