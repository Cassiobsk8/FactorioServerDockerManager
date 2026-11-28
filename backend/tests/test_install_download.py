"""Regression: the installer archive must not be written to the project root.

In the image the project root (/app) belongs to root while the manager runs as an
unprivileged user, so downloading there made every container install fail.
"""
from __future__ import annotations

import backend.config as config
from backend.services import factorio_service, log_manager


def test_url_install_downloads_to_cache_and_removes_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(factorio_service, "INSTALL_DIR", tmp_path / "factorio")
    monkeypatch.setattr(factorio_service, "get_log_manager", lambda: log_manager.LogManager(log_dir=tmp_path / "logs"))
    monkeypatch.setattr(factorio_service, "INSTALL_PROGRESS_PATH", tmp_path / "logs" / "install_progress.json")
    seen = {}

    def fake_download(url, destination_dir=None, progress=None):
        seen["dir"] = destination_dir
        archive = destination_dir / "factorio.tar.xz"
        archive.write_bytes(b"archive")
        seen["archive"] = archive
        return archive

    monkeypatch.setattr(factorio_service, "_download_archive", fake_download)
    monkeypatch.setattr(factorio_service, "_extract_archive", lambda archive: None)
    monkeypatch.setattr(factorio_service, "validate_installation", lambda: {"valid": True})

    result = factorio_service.FactorioService().install_server("https://example.invalid/factorio.tar.xz")

    assert result == "installed"
    assert seen["dir"] == tmp_path / "cache" / "downloads"
    assert not seen["archive"].exists(), "the downloaded archive is removed after extraction"


def test_install_creates_config_dir_missing_from_the_archive(tmp_path, monkeypatch):
    install = tmp_path / "factorio"
    monkeypatch.setattr(factorio_service, "INSTALL_DIR", install)
    monkeypatch.setattr(factorio_service, "get_log_manager", lambda: log_manager.LogManager(log_dir=tmp_path / "logs"))
    monkeypatch.setattr(factorio_service, "INSTALL_PROGRESS_PATH", tmp_path / "logs" / "install_progress.json")
    archive = tmp_path / "local.tar.xz"
    archive.write_bytes(b"x")

    def extract(path):
        # What the official archive ships: bin/, data/, config-path.cfg - no config/.
        (install / "bin" / "x64").mkdir(parents=True)
        binary = install / "bin" / "x64" / "factorio"
        binary.write_text('#!/bin/sh\necho "Version: 2.0.77 (build 1, linux64, headless)"\n')
        binary.chmod(0o755)
        (install / "data").mkdir()

    monkeypatch.setattr(factorio_service, "_extract_archive", extract)
    assert factorio_service.FactorioService().install_server(str(archive)) == "installed"
    assert (install / "config").is_dir()
    assert archive.exists(), "a local archive given by the user is never deleted"
