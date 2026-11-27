from __future__ import annotations

import pytest

from backend.services import supervisor_service
from backend.services.supervisor_service import MAX_RESTARTS, RESTART_WINDOW_SECONDS, Supervisor


class FakeService:
    def __init__(self, status="stopped"):
        self.status = status
        self.starts = 0

    def get_status(self):
        return self.status

    def start_server(self):
        self.starts += 1
        self.status = "running"
        return "started"


@pytest.fixture
def settings(monkeypatch):
    values = {"auto_start": "false", "auto_restart_on_crash": "false"}
    monkeypatch.setattr(supervisor_service, "load_app_settings", lambda: values)
    monkeypatch.setattr(supervisor_service.factorio_service, "clear_stale_pid", lambda: False)
    monkeypatch.setattr(supervisor_service, "is_server_installed", lambda: True)
    monkeypatch.setattr(supervisor_service, "load_active_save", lambda: "World.zip")
    return values


def _crash_once(monkeypatch, crashes):
    monkeypatch.setattr(
        supervisor_service.factorio_service,
        "claim_unhandled_exit",
        lambda: crashes.pop(0) if crashes else None,
    )


def test_auto_start_disabled(settings):
    service = FakeService()
    assert Supervisor(service).auto_start_on_boot() == "disabled"
    assert service.starts == 0


def test_auto_start_enabled(settings):
    settings["auto_start"] = "true"
    service = FakeService()
    assert Supervisor(service).auto_start_on_boot() == "started"
    assert service.starts == 1


def test_auto_start_needs_active_save(settings, monkeypatch):
    settings["auto_start"] = "true"
    monkeypatch.setattr(supervisor_service, "load_active_save", lambda: None)
    service = FakeService()
    assert Supervisor(service).auto_start_on_boot() == "no_active_save"
    assert service.starts == 0


def test_crash_without_auto_restart(settings, monkeypatch):
    _crash_once(monkeypatch, [{"exit_code": 1}])
    service = FakeService("crashed")
    assert Supervisor(service).supervise_once() == "crashed"
    assert service.starts == 0


def test_crash_auto_restart_respects_limit(settings, monkeypatch):
    settings["auto_restart_on_crash"] = "true"
    now = [0.0]
    crashes = [{"exit_code": 1} for _ in range(MAX_RESTARTS + 1)]
    _crash_once(monkeypatch, crashes)
    service = FakeService("crashed")
    supervisor = Supervisor(service, clock=lambda: now[0])

    for _ in range(MAX_RESTARTS):
        assert supervisor.supervise_once() == "restarted"
        now[0] += 10
    assert supervisor.supervise_once() == "restart_limit"
    assert service.starts == MAX_RESTARTS

    # Once the window has passed, restarts are allowed again.
    now[0] += RESTART_WINDOW_SECONDS + 1
    _crash_once(monkeypatch, [{"exit_code": 1}])
    assert supervisor.supervise_once() == "restarted"


def test_no_crash_is_ok(settings, monkeypatch):
    _crash_once(monkeypatch, [])
    assert Supervisor(FakeService("running")).supervise_once() == "ok"
