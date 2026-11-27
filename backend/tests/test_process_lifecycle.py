"""Crash detection, zombie handling and graceful stop (SIGTERM -> SIGKILL) of the Factorio process."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from backend.services import factorio_service, log_manager, runtime_session, save_service
from backend.services.factorio_service import FactorioService


@pytest.fixture
def env(tmp_path, monkeypatch):
    log_manager.reset_log_manager()
    runtime_session.reset_runtime_session()
    manager = log_manager.LogManager(log_dir=tmp_path / "logs")
    install_dir = tmp_path / "factorio"
    (install_dir / "bin" / "x64").mkdir(parents=True)
    saves = tmp_path / "saves"
    saves.mkdir()
    (saves / "World.zip").write_text("x", encoding="utf-8")
    active = tmp_path / "config" / "active_save.json"
    active.parent.mkdir()
    active.write_text(json.dumps({"active_save": "World.zip"}), encoding="utf-8")

    monkeypatch.setattr(factorio_service, "get_log_manager", lambda: manager)
    monkeypatch.setattr(factorio_service, "INSTALL_DIR", install_dir)
    monkeypatch.setattr(factorio_service, "PID_PATH", tmp_path / "server.pid")
    monkeypatch.setattr(factorio_service, "_process", None)
    monkeypatch.setattr(factorio_service, "_last_exit", None)
    monkeypatch.setattr(factorio_service, "load_app_settings", lambda: {"stop_timeout": "30"})
    monkeypatch.setattr(factorio_service, "connect_rcon_service", lambda: None)
    monkeypatch.setattr(factorio_service, "disconnect_rcon_service", lambda: None)
    monkeypatch.setattr(save_service, "SAVE_DIR", saves)
    monkeypatch.setattr(save_service, "ACTIVE_SAVE_PATH", active)
    yield {"manager": manager, "bin": install_dir / "bin" / "x64" / "factorio"}
    proc = factorio_service._process
    if proc is not None and proc.poll() is None:
        proc.kill()
        proc.wait()


def _write_python_binary(path: Path, body: str) -> None:
    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def _wait_for(predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def test_unreaped_zombie_is_not_running():
    proc = subprocess.Popen(["true"])
    # Let it exit without reaping it through Popen: it is a zombie now.
    assert _wait_for(lambda: factorio_service._proc_state(proc.pid) in ("Z", None))
    assert factorio_service._is_process_running(proc.pid) is False


def test_own_pid_is_not_reported_as_factorio():
    # A stale server.pid can point at a reused PID, even the manager's own.
    assert factorio_service._is_process_running(os.getpid()) is False


def test_unexpected_exit_reports_crashed_and_writes_crash_log(env):
    _write_python_binary(env["bin"], "import sys; print('boom', flush=True); sys.exit(3)")
    service = FactorioService()
    assert service.start_server() == "started"

    assert _wait_for(lambda: service.get_status() == "crashed")
    last_exit = service.get_last_exit()
    assert last_exit["exit_code"] == 3
    assert not factorio_service.PID_PATH.exists()
    crash_log = env["manager"].read_crash_log()
    assert "exited unexpectedly" in crash_log
    assert "boom" in crash_log

    # The supervisor gets the crash exactly once.
    assert factorio_service.claim_unhandled_exit()["exit_code"] == 3
    assert factorio_service.claim_unhandled_exit() is None

    # A deliberate stop acknowledges the crash.
    service.stop_server()
    assert service.get_status() == "stopped"
    assert service.get_last_exit() is None


def test_stop_waits_for_graceful_exit(env):
    _write_python_binary(
        env["bin"],
        "import signal, sys, time\n"
        "def bye(*_):\n    print('graceful', flush=True); sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, bye)\n"
        "print('ready', flush=True)\n"
        "time.sleep(30)",
    )
    service = FactorioService()
    service.start_server()
    assert _wait_for(lambda: "ready" in env["manager"].read_server_log())

    assert service.stop_server(timeout=5) == "stopped"
    assert factorio_service._process.poll() == 0
    assert "graceful" in env["manager"].read_server_log()
    assert not factorio_service.PID_PATH.exists()
    assert service.get_status() == "stopped"


def test_stop_kills_process_that_ignores_sigterm(env):
    _write_python_binary(
        env["bin"],
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "print('ready', flush=True)\n"
        "time.sleep(30)",
    )
    service = FactorioService()
    service.start_server()
    assert _wait_for(lambda: "ready" in env["manager"].read_server_log())

    started = time.monotonic()
    assert service.stop_server(timeout=0.5) == "stopped"
    assert time.monotonic() - started < 10
    assert factorio_service._process.poll() is not None
    assert "killed" in env["manager"].read_runtime_log()
    assert not factorio_service.PID_PATH.exists()


def test_stop_saves_over_rcon_first(env, monkeypatch):
    calls = []

    class FakeRcon:
        def is_connected(self):
            return True

        def save_game(self):
            calls.append("save")
            env["manager"].append_server("Saving finished")
            return ""

    monkeypatch.setattr(factorio_service, "get_rcon_service", lambda: FakeRcon())
    monkeypatch.setattr(factorio_service, "SAVE_WAIT_SECONDS", 2.0)
    started = time.monotonic()
    factorio_service._save_before_stop()
    assert calls == ["save"]
    assert time.monotonic() - started < 2.0


def test_stop_without_rcon_still_works(env, monkeypatch):
    def not_configured():
        raise factorio_service.RconNotConfiguredError("RCON is not configured")

    monkeypatch.setattr(factorio_service, "get_rcon_service", not_configured)
    factorio_service._save_before_stop()  # must not raise


def test_clear_stale_pid(env):
    factorio_service._write_pid(os.getpid())  # looks alive, but it is not Factorio
    assert factorio_service.clear_stale_pid() is True
    assert not factorio_service.PID_PATH.exists()
    assert "stale PID" in env["manager"].read_runtime_log()


def test_status_does_not_block_during_slow_stop(env):
    import threading

    _write_python_binary(
        env["bin"],
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "print('ready', flush=True)\n"
        "time.sleep(30)",
    )
    service = FactorioService()
    service.start_server()
    assert _wait_for(lambda: "ready" in env["manager"].read_server_log())

    stopper = threading.Thread(target=service.stop_server, kwargs={"timeout": 1.5})
    stopper.start()
    try:
        assert _wait_for(lambda: factorio_service._stopping, timeout=2)
        started = time.monotonic()
        assert service.get_status() == "stopping"
        assert time.monotonic() - started < 1.0
    finally:
        stopper.join(timeout=15)
    assert service.get_status() == "stopped"
