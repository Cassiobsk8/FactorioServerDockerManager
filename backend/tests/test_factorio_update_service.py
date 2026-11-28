from __future__ import annotations

import io
import json
import shutil
import tarfile
from pathlib import Path

import pytest

from backend.services import (
    backup_service,
    factorio_service,
    factorio_update_service as updater,
    metrics_service,
    world_builder_service,
)
from backend.services.factorio_update_service import UpdateError


def _binary_script(version: str) -> str:
    return f'#!/bin/sh\necho "Version: {version} (build 1, linux64, headless)"\n'


def _make_install(root: Path, version: str) -> None:
    (root / "bin" / "x64").mkdir(parents=True)
    binary = root / "bin" / "x64" / "factorio"
    binary.write_text(_binary_script(version), encoding="utf-8")
    binary.chmod(0o755)
    (root / "data" / "base").mkdir(parents=True)
    (root / "data" / "base" / "info.json").write_text(json.dumps({"version": version}), encoding="utf-8")
    (root / "data" / "old-only.txt").write_text("from the old version", encoding="utf-8")
    (root / "config-path.cfg").write_text("old", encoding="utf-8")


def _make_archive(path: Path, version: str, binary_version: str | None = None) -> None:
    def add(tar, name, data: bytes, mode=0o644):
        info = tarfile.TarInfo(name)
        info.size = len(data)
        info.mode = mode
        tar.addfile(info, io.BytesIO(data))

    with tarfile.open(path, "w:xz") as tar:
        add(tar, "factorio/bin/x64/factorio", _binary_script(binary_version or version).encode(), 0o755)
        add(tar, "factorio/data/base/info.json", json.dumps({"version": version}).encode())
        add(tar, "factorio/config-path.cfg", b"new")


class FakeServer:
    def __init__(self, status="running"):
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
    install = tmp_path / "factorio"
    _make_install(install, "2.0.77")
    # User files that must survive the update.
    (install / "config").mkdir()
    (install / "config" / "server-settings.json").write_text('{"name": "mine"}', encoding="utf-8")
    (install / "mods").mkdir()
    (install / "mods" / "flib_0.17.0.zip").write_bytes(b"zip")
    (install / "player-data.json").write_text("{}", encoding="utf-8")

    for module in (updater, factorio_service, metrics_service):
        monkeypatch.setattr(module, "INSTALL_DIR", install)
    server = FakeServer()
    monkeypatch.setattr(updater, "FactorioService", lambda: server)
    monkeypatch.setattr(world_builder_service, "clear_preview_cache", lambda: {})
    backups = []
    monkeypatch.setattr(backup_service, "create_backup", lambda kind: backups.append(kind) or {"id": f"{kind}.zip"})
    monkeypatch.setattr(updater, "_http_get_json", lambda url: {"stable": {"headless": "2.1.25"}})

    archive = tmp_path / "factorio-headless_linux_2.1.25.tar.xz"
    _make_archive(archive, "2.1.25")
    downloads = []

    def fake_download(url, destination_dir=None, progress=None):
        downloads.append(url)
        if progress:
            progress(50, 100)
            progress(100, 100)
        target = destination_dir / archive.name
        shutil.copy(archive, target)
        return target

    monkeypatch.setattr(factorio_service, "_download_archive", fake_download)
    updater.reset_state()
    factorio_service.set_maintenance(None)
    yield {"install": install, "server": server, "backups": backups, "downloads": downloads, "archive": archive}
    updater.reset_state()
    factorio_service.set_maintenance(None)


def _run_inline(version=None):
    return updater.start_update(version, runner=lambda job: job())


def test_info_reports_update_and_major_change(env):
    info = updater.get_update_info()
    assert info["installed"] == "2.0.77"
    assert info["latest"] == "2.1.25"
    assert info["update_available"] is True
    assert info["major_change"] is True


def test_info_survives_network_errors(env, monkeypatch):
    def offline(url):
        raise UpdateError("Could not reach factorio.com: offline")

    monkeypatch.setattr(updater, "_http_get_json", offline)
    info = updater.get_update_info()
    assert info["installed"] == "2.0.77" and info["latest"] is None
    assert "offline" in info["error"]


def test_latest_version_is_cached(env, monkeypatch):
    calls = []
    monkeypatch.setattr(updater, "_http_get_json", lambda url: calls.append(url) or {"stable": {"headless": "2.1.25"}})
    updater.get_latest_version(now=1000)
    updater.get_latest_version(now=1000 + updater.RELEASES_TTL_SECONDS - 1)
    assert len(calls) == 1
    updater.get_latest_version(now=1000 + updater.RELEASES_TTL_SECONDS + 1)
    assert len(calls) == 2


def test_update_replaces_shipped_files_and_keeps_user_files(env):
    progress = _run_inline()
    assert progress["to_version"] == "2.1.25"
    final = updater.get_progress()
    assert final["status"] == "done", final
    install = env["install"]
    assert "2.1.25" in (install / "bin" / "x64" / "factorio").read_text()
    assert json.loads((install / "data" / "base" / "info.json").read_text())["version"] == "2.1.25"
    assert not (install / "data" / "old-only.txt").exists(), "data/ is replaced as a whole"
    assert (install / "config-path.cfg").read_text() == "new"
    assert (install / "config" / "server-settings.json").read_text() == '{"name": "mine"}'
    assert (install / "mods" / "flib_0.17.0.zip").exists()
    assert (install / "player-data.json").exists()
    assert env["server"].calls == ["stop", "start"]
    assert env["backups"] == ["pre_update"] and final["safety_backup"] == "pre_update.zip"
    assert env["downloads"] == ["https://factorio.com/get-download/2.1.25/headless/linux64"]
    assert final["downloaded"] == 100 and final["total"] == 100
    assert not updater._staging_dir().exists()
    assert factorio_service._maintenance is None


def test_stopped_server_stays_stopped(env):
    env["server"].status = "stopped"
    _run_inline()
    assert updater.get_progress()["status"] == "done"
    assert env["server"].calls == []


def test_wrong_binary_version_aborts_before_touching_the_server(env):
    _make_archive(env["archive"], "2.1.25", binary_version="2.1.24")
    _run_inline()
    final = updater.get_progress()
    assert final["status"] == "error" and "2.1.24" in final["error"]
    assert env["server"].calls == []
    assert "2.0.77" in (env["install"] / "bin" / "x64" / "factorio").read_text()


def test_failed_swap_rolls_back_and_restarts(env, monkeypatch):
    real_move = shutil.move
    calls = {"n": 0}

    def flaky_move(src, dst):
        # Fail when moving the new data/ into place (after bin/ was already swapped).
        if str(src).endswith("extracted/factorio/data"):
            raise OSError("disk full")
        calls["n"] += 1
        return real_move(src, dst)

    monkeypatch.setattr(updater.shutil, "move", flaky_move)
    _run_inline()
    final = updater.get_progress()
    assert final["status"] == "error" and "disk full" in final["error"]
    install = env["install"]
    assert "2.0.77" in (install / "bin" / "x64" / "factorio").read_text(), "bin/ restored"
    assert (install / "data" / "old-only.txt").exists(), "data/ restored"
    assert (install / "config-path.cfg").read_text() == "old"
    assert env["server"].calls == ["stop", "start"]
    assert factorio_service._maintenance is None


@pytest.mark.parametrize("version", ["2.0.77", "2.0.1", "abc", "2.1"])
def test_rejects_bad_targets(env, version):
    with pytest.raises(UpdateError):
        updater.start_update(version, runner=lambda job: job())


def test_rejects_when_not_installed(env):
    shutil.rmtree(env["install"] / "bin")
    with pytest.raises(UpdateError, match="not installed"):
        updater.start_update(runner=lambda job: job())


def test_rejects_concurrent_update(env):
    updater._set_progress(status="running")
    with pytest.raises(UpdateError, match="already running"):
        updater.start_update(runner=lambda job: job())


def test_status_is_updating_during_maintenance(env, tmp_path, monkeypatch):
    factorio_service.set_maintenance("updating")
    try:
        assert factorio_service.FactorioService().get_status() == "updating"
        with pytest.raises(RuntimeError, match="being updated"):
            # Another thread: simulate by clearing the owner.
            monkeypatch.setattr(factorio_service, "_maintenance_thread", -1)
            factorio_service.FactorioService().start_server()
    finally:
        factorio_service.set_maintenance(None)


def test_routes(env):
    from backend.app import app

    client = app.test_client()
    info = client.get("/api/factorio/update").get_json()
    assert info["update_available"] is True
    assert client.post("/api/factorio/update", json={"version": 5}).status_code == 400
    assert client.post("/api/factorio/update", json={"version": "1.0.0"}).status_code == 400
    assert client.get("/api/factorio/update/progress").get_json()["status"] == "idle"
