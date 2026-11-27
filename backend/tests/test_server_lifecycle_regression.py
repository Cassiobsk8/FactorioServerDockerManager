import json
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

import backend.docker_manager as docker_manager
from backend.services import factorio_service, log_manager, runtime_session, save_service
from backend.services.factorio_service import (
    FactorioService,
    is_server_installed,
    _clear_pid,
    validate_installation,
)


@pytest.fixture(autouse=True)
def _isolate_runtime_files(tmp_path, monkeypatch):
    """Keep the real data/config/active_save.json and backend/server.pid untouched."""
    monkeypatch.setattr(save_service, "ACTIVE_SAVE_PATH", tmp_path / "config" / "active_save.json")
    monkeypatch.setattr(factorio_service, "PID_PATH", tmp_path / "server.pid")


def _prepare_active_save(tmp_path: Path) -> Path:
    save_dir = tmp_path / "saves"
    save_dir.mkdir(parents=True, exist_ok=True)
    active_save = save_dir / "MundoTeste.zip"
    active_save.write_text("x", encoding="utf-8")
    save_service.ACTIVE_SAVE_PATH.parent.mkdir(parents=True, exist_ok=True)
    save_service.ACTIVE_SAVE_PATH.write_text(
        json.dumps({"active_save": "MundoTeste.zip"}), encoding="utf-8"
    )
    return active_save


def _prepare_installed_binary(install_dir: Path) -> None:
    bin_dir = install_dir / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    factorio_bin = bin_dir / "factorio"
    factorio_bin.write_text("#!/bin/sh\necho sim\n", encoding="utf-8")
    factorio_bin.chmod(0o755)


def test_log_manager_initialization(tmp_path):
    log_manager.reset_log_manager()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")

    manager.ensure()

    for path in (manager.install_log, manager.server_log, manager.crash_log, manager.runtime_log):
        assert path.exists()
    assert manager.console_log_argument().startswith("--console-log=")


def test_start_server_creates_log_and_console_log_arg(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    _prepare_installed_binary(install_dir)
    _prepare_active_save(tmp_path)
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.save_service.SAVE_DIR", tmp_path / "saves")

    class FakeProcess:
        pid = 42424

    monkeypatch.setattr(
        "backend.services.factorio_service.subprocess.Popen", lambda *a, **k: FakeProcess()
    )

    service = FactorioService()
    result = service.start_server()

    assert result == "started"
    assert manager.runtime_log.read_text() != ""
    assert "started" in manager.runtime_log.read_text()
    assert manager.server_log.exists()
    assert "--console-log=" in " ".join(docker_manager._factorio_command())


def test_restart_server_runs_without_nameerror(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    _prepare_installed_binary(install_dir)
    _prepare_active_save(tmp_path)
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.save_service.SAVE_DIR", tmp_path / "saves")

    class FakeProcess:
        pid = 42425

    monkeypatch.setattr(
        "backend.services.factorio_service.subprocess.Popen", lambda *a, **k: FakeProcess()
    )

    service = FactorioService()
    assert service.start_server() == "started"
    assert service.restart_server() == "started"


def test_start_server_redirects_stdout_stderr_to_log(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    _prepare_installed_binary(install_dir)
    _prepare_active_save(tmp_path)
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.save_service.SAVE_DIR", tmp_path / "saves")

    captured = {}

    class FakeProcess:
        pid = 42426

    def fake_popen(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return FakeProcess()

    monkeypatch.setattr(
        "backend.services.factorio_service.subprocess.Popen", fake_popen
    )

    service = FactorioService()
    result = service.start_server()

    assert result == "started"
    assert manager.server_log.exists()
    assert captured["kwargs"]["stdout"] is not subprocess.DEVNULL
    assert captured["kwargs"]["stderr"] is subprocess.STDOUT
    assert "--console-log=" in " ".join(docker_manager._factorio_command())


def test_start_server_writes_factorio_output_to_log(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    _prepare_installed_binary(install_dir)
    _prepare_active_save(tmp_path)
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.save_service.SAVE_DIR", tmp_path / "saves")

    service = FactorioService()
    result = service.start_server()

    assert result == "started"
    # The fake binary writes asynchronously; wait for it instead of racing it.
    deadline = time.monotonic() + 5
    log_content = manager.read_server_log()
    while "sim" not in log_content and time.monotonic() < deadline:
        time.sleep(0.05)
        log_content = manager.read_server_log()
    assert "sim" in log_content


def test_start_server_creates_runtime_session(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    _prepare_installed_binary(install_dir)
    _prepare_active_save(tmp_path)
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.save_service.SAVE_DIR", tmp_path / "saves")

    class FakeProcess:
        pid = 42427

    monkeypatch.setattr(
        "backend.services.factorio_service.subprocess.Popen", lambda *a, **k: FakeProcess()
    )

    service = FactorioService()
    service.start_server()

    session = runtime_session.get_runtime_session()
    assert session.status == "running"
    assert session.process_id == 42427
    assert session.started_at is not None


def test_stop_server_resets_runtime_session(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    _prepare_installed_binary(install_dir)
    _prepare_active_save(tmp_path)
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.save_service.SAVE_DIR", tmp_path / "saves")

    class FakeProcess:
        pid = 42428

    monkeypatch.setattr(
        "backend.services.factorio_service.subprocess.Popen", lambda *a, **k: FakeProcess()
    )

    service = FactorioService()
    service.start_server()

    session = runtime_session.get_runtime_session()
    assert session.status == "running"

    service.stop_server()
    assert session.status == "stopped"
    assert session.started_at is None
    assert session.process_id is None


def test_restart_server_creates_new_runtime_session(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    _prepare_installed_binary(install_dir)
    _prepare_active_save(tmp_path)
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.save_service.SAVE_DIR", tmp_path / "saves")

    pid_values = [42429, 42430]

    class FakeProcess:
        def __init__(self, *args, **kwargs):
            self._pid = pid_values.pop(0)

        @property
        def pid(self):
            return self._pid

    monkeypatch.setattr(
        "backend.services.factorio_service.subprocess.Popen", lambda *a, **k: FakeProcess()
    )

    service = FactorioService()
    service.start_server()
    first_started_at = runtime_session.get_runtime_session().started_at

    import time
    time.sleep(0.05)
    service.restart_server()
    second_started_at = runtime_session.get_runtime_session().started_at

    assert runtime_session.get_runtime_session().status == "running"
    assert runtime_session.get_runtime_session().process_id == 42430
    assert second_started_at > first_started_at


def test_clear_installation_resets_runtime_session(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    _prepare_installed_binary(install_dir)
    _prepare_active_save(tmp_path)
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.save_service.SAVE_DIR", tmp_path / "saves")

    class FakeProcess:
        pid = 42431

    monkeypatch.setattr(
        "backend.services.factorio_service.subprocess.Popen", lambda *a, **k: FakeProcess()
    )

    service = FactorioService()
    service.start_server()
    assert runtime_session.get_runtime_session().status == "running"

    from backend.services.factorio_service import clear_installation
    clear_installation()
    assert runtime_session.get_runtime_session().status == "stopped"


def test_install_server_creates_installation(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)

    archive = tmp_path / "fake.tar.xz"
    stage = tmp_path / "stage"
    bin_dir = stage / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (stage / "data").mkdir(parents=True, exist_ok=True)
    (stage / "config").mkdir(parents=True, exist_ok=True)

    payload = bin_dir / "factorio"
    payload.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'Factorio headless 2.0.77'; exit 0; fi\necho sim\n", encoding="utf-8")
    payload.chmod(0o755)

    with tarfile.open(archive, "w:xz") as tar:
        tar.add(payload, arcname="factorio/bin/x64/factorio")
        tar.add(stage / "data", arcname="factorio/data")
        tar.add(stage / "config", arcname="factorio/config")

    service = FactorioService()
    assert service.install_server(archive_path=str(archive)) == "installed"
    assert is_server_installed()
    assert (install_dir / "bin" / "x64" / "factorio").exists()
    assert (install_dir / "data").exists()
    assert (install_dir / "config").exists()

    log_manager.reset_log_manager()


def test_validate_installation_accepts_valid_install(tmp_path, monkeypatch):
    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)

    bin_dir = install_dir / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    factorio_bin = bin_dir / "factorio"
    factorio_bin.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'Factorio headless 2.0.77'; exit 0; fi\n", encoding="utf-8")
    factorio_bin.chmod(0o755)
    (install_dir / "data").mkdir(parents=True, exist_ok=True)
    (install_dir / "config").mkdir(parents=True, exist_ok=True)

    result = validate_installation()
    assert result["valid"] is True
    assert "2.0.77" in result["version"]
    assert result["binary"] == str(factorio_bin)
    assert result["data_dir"] == str(install_dir / "data")
    assert result["config_dir"] == str(install_dir / "config")


def test_validate_installation_rejects_missing_binary(tmp_path, monkeypatch):
    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)
    (install_dir / "data").mkdir(parents=True, exist_ok=True)
    (install_dir / "config").mkdir(parents=True, exist_ok=True)

    with pytest.raises(RuntimeError, match="binary not found"):
        validate_installation()


def test_validate_installation_rejects_missing_data_dir(tmp_path, monkeypatch):
    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)

    bin_dir = install_dir / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    factorio_bin = bin_dir / "factorio"
    factorio_bin.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'Factorio headless 2.0.77'; exit 0; fi\n", encoding="utf-8")
    factorio_bin.chmod(0o755)
    (install_dir / "config").mkdir(parents=True, exist_ok=True)

    with pytest.raises(RuntimeError, match="data/ directory not found"):
        validate_installation()


def test_validate_installation_rejects_missing_config_dir(tmp_path, monkeypatch):
    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)

    bin_dir = install_dir / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    factorio_bin = bin_dir / "factorio"
    factorio_bin.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'Factorio headless 2.0.77'; exit 0; fi\n", encoding="utf-8")
    factorio_bin.chmod(0o755)
    (install_dir / "data").mkdir(parents=True, exist_ok=True)

    with pytest.raises(RuntimeError, match="config/ directory not found"):
        validate_installation()


def test_validate_installation_rejects_non_executable_binary(tmp_path, monkeypatch):
    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)

    bin_dir = install_dir / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    factorio_bin = bin_dir / "factorio"
    factorio_bin.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'Factorio headless 2.0.77'; exit 0; fi\n", encoding="utf-8")
    factorio_bin.chmod(0o644)
    (install_dir / "data").mkdir(parents=True, exist_ok=True)
    (install_dir / "config").mkdir(parents=True, exist_ok=True)

    with pytest.raises(RuntimeError, match="not executable"):
        validate_installation()


def test_validate_installation_rejects_version_failure(tmp_path, monkeypatch):
    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)

    bin_dir = install_dir / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    factorio_bin = bin_dir / "factorio"
    factorio_bin.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    factorio_bin.chmod(0o755)
    (install_dir / "data").mkdir(parents=True, exist_ok=True)
    (install_dir / "config").mkdir(parents=True, exist_ok=True)

    with pytest.raises(RuntimeError, match="--version failed"):
        validate_installation()


def test_first_installation_starts_with_empty_logs(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)

    archive = tmp_path / "fake.tar.xz"
    stage = tmp_path / "stage"
    bin_dir = stage / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (stage / "data").mkdir(parents=True, exist_ok=True)
    (stage / "config").mkdir(parents=True, exist_ok=True)

    payload = bin_dir / "factorio"
    payload.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'Factorio headless 2.0.77'; exit 0; fi\necho sim\n", encoding="utf-8")
    payload.chmod(0o755)

    with tarfile.open(archive, "w:xz") as tar:
        tar.add(payload, arcname="factorio/bin/x64/factorio")
        tar.add(stage / "data", arcname="factorio/data")
        tar.add(stage / "config", arcname="factorio/config")

    service = FactorioService()
    assert service.install_server(archive_path=str(archive)) == "installed"

    for path in (manager.install_log, manager.server_log, manager.crash_log, manager.runtime_log):
        if path.exists():
            assert path.read_text(encoding="utf-8") == ""

    log_manager.reset_log_manager()


def test_second_installation_clears_previous_logs(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)

    archive = tmp_path / "fake.tar.xz"
    stage = tmp_path / "stage"
    bin_dir = stage / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (stage / "data").mkdir(parents=True, exist_ok=True)
    (stage / "config").mkdir(parents=True, exist_ok=True)

    payload = bin_dir / "factorio"
    payload.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'Factorio headless 2.0.77'; exit 0; fi\necho sim\n", encoding="utf-8")
    payload.chmod(0o755)

    with tarfile.open(archive, "w:xz") as tar:
        tar.add(payload, arcname="factorio/bin/x64/factorio")
        tar.add(stage / "data", arcname="factorio/data")
        tar.add(stage / "config", arcname="factorio/config")

    service = FactorioService()
    assert service.install_server(archive_path=str(archive)) == "installed"

    manager.append_server("old server log")
    manager.append_install("old install log")
    manager.append_crash("old crash log")
    manager.append_runtime("old runtime log")

    from backend.services.factorio_service import clear_installation
    clear_installation()

    stage2 = tmp_path / "stage2"
    bin_dir2 = stage2 / "bin" / "x64"
    bin_dir2.mkdir(parents=True, exist_ok=True)
    (stage2 / "data").mkdir(parents=True, exist_ok=True)
    (stage2 / "config").mkdir(parents=True, exist_ok=True)

    payload2 = bin_dir2 / "factorio"
    payload2.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'Factorio headless 2.0.77'; exit 0; fi\necho sim\n", encoding="utf-8")
    payload2.chmod(0o755)

    archive2 = tmp_path / "fake2.tar.xz"
    with tarfile.open(archive2, "w:xz") as tar:
        tar.add(payload2, arcname="factorio/bin/x64/factorio")
        tar.add(stage2 / "data", arcname="factorio/data")
        tar.add(stage2 / "config", arcname="factorio/config")

    assert service.install_server(archive_path=str(archive2)) == "installed"

    for path in (manager.install_log, manager.server_log, manager.crash_log, manager.runtime_log):
        if path.exists():
            assert path.read_text(encoding="utf-8") == ""

    log_manager.reset_log_manager()


def test_restart_installation_clears_logs(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    _clear_pid()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    install_dir = tmp_path / "factorio"
    monkeypatch.setattr(docker_manager, "INSTALL_DIR", install_dir)
    monkeypatch.setattr("backend.services.factorio_service.INSTALL_DIR", install_dir)

    archive = tmp_path / "fake.tar.xz"
    stage = tmp_path / "stage"
    bin_dir = stage / "bin" / "x64"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (stage / "data").mkdir(parents=True, exist_ok=True)
    (stage / "config").mkdir(parents=True, exist_ok=True)

    payload = bin_dir / "factorio"
    payload.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'Factorio headless 2.0.77'; exit 0; fi\necho sim\n", encoding="utf-8")
    payload.chmod(0o755)

    with tarfile.open(archive, "w:xz") as tar:
        tar.add(payload, arcname="factorio/bin/x64/factorio")
        tar.add(stage / "data", arcname="factorio/data")
        tar.add(stage / "config", arcname="factorio/config")

    service = FactorioService()
    assert service.install_server(archive_path=str(archive)) == "installed"

    manager.append_server("previous attempt log")
    manager.append_install("previous attempt install")

    (install_dir / "bin" / "x64" / "factorio").unlink()
    assert not is_server_installed()

    stage2 = tmp_path / "stage2"
    bin_dir2 = stage2 / "bin" / "x64"
    bin_dir2.mkdir(parents=True, exist_ok=True)
    (stage2 / "data").mkdir(parents=True, exist_ok=True)
    (stage2 / "config").mkdir(parents=True, exist_ok=True)

    payload2 = bin_dir2 / "factorio"
    payload2.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'Factorio headless 2.0.77'; exit 0; fi\necho sim\n", encoding="utf-8")
    payload2.chmod(0o755)

    archive2 = tmp_path / "fake2.tar.xz"
    with tarfile.open(archive2, "w:xz") as tar:
        tar.add(payload2, arcname="factorio/bin/x64/factorio")
        tar.add(stage2 / "data", arcname="factorio/data")
        tar.add(stage2 / "config", arcname="factorio/config")

    assert service.install_server(archive_path=str(archive2)) == "installed"

    assert "previous attempt" not in manager.read_server_log()
    assert "previous attempt" not in manager.read_install_log()

    log_manager.reset_log_manager()


def test_clear_all_empties_log_buffer_before_start(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    monkeypatch.setattr("backend.services.factorio_service.get_log_manager", lambda: manager)

    manager.ensure()
    manager.append_server("old server log")
    manager.append_install("old install log")
    manager.append_crash("old crash log")
    manager.append_runtime("old runtime log")

    manager.clear_all()

    for path in (manager.install_log, manager.server_log, manager.crash_log, manager.runtime_log):
        if path.exists():
            assert path.read_text(encoding="utf-8") == ""

    log_manager.reset_log_manager()
