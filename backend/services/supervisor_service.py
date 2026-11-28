"""Background supervision of the Factorio process: auto-start at boot and auto-restart on crash.

Started only by the real entrypoint (``backend/app.py``), never by ``create_app()``,
so tests that import the app do not get a thread poking at the PID file.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Callable, Deque, Optional

from backend.services import factorio_service
from backend.services.factorio_service import FactorioService, _setting_bool, is_server_installed
from backend.services.save_service import load_active_save
from backend.services.settings_service import load_app_settings

logger = logging.getLogger("fsm.supervisor")

CHECK_INTERVAL_SECONDS = 5.0
MAX_RESTARTS = 3
RESTART_WINDOW_SECONDS = 600.0


class Supervisor:
    def __init__(
        self,
        service: Optional[FactorioService] = None,
        clock: Callable[[], float] = time.monotonic,
        scheduled_backup: Optional[Callable[[], object]] = None,
    ) -> None:
        self.service = service or FactorioService()
        self._clock = clock
        self._scheduled_backup = scheduled_backup
        self._restarts: Deque[float] = deque()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def auto_start_on_boot(self) -> str:
        factorio_service.clear_stale_pid()
        if not _setting_bool(load_app_settings(), "auto_start"):
            return "disabled"
        if not is_server_installed():
            return "not_installed"
        if load_active_save() is None:
            logger.warning("Auto-start skipped: no active save selected")
            return "no_active_save"
        if self.service.get_status() == "running":
            return "already_running"
        logger.info("Auto-start: starting Factorio")
        self.service.start_server()
        return "started"

    def supervise_once(self) -> str:
        """One check. Refreshing the status is what detects a crash."""
        self.service.get_status()
        crash = factorio_service.claim_unhandled_exit()
        if crash is None:
            return "ok"
        if not _setting_bool(load_app_settings(), "auto_restart_on_crash"):
            return "crashed"
        now = self._clock()
        while self._restarts and now - self._restarts[0] > RESTART_WINDOW_SECONDS:
            self._restarts.popleft()
        if len(self._restarts) >= MAX_RESTARTS:
            logger.error(
                "Factorio crashed %s times in %ss; auto-restart paused", MAX_RESTARTS, RESTART_WINDOW_SECONDS
            )
            return "restart_limit"
        self._restarts.append(now)
        logger.warning("Factorio crashed (exit_code=%s); auto-restarting", crash.get("exit_code"))
        self.service.start_server()
        return "restarted"

    def _run(self) -> None:
        try:
            self.auto_start_on_boot()
        except Exception:
            logger.exception("Auto-start failed")
        while not self._stop.wait(CHECK_INTERVAL_SECONDS):
            try:
                self.supervise_once()
            except Exception:
                logger.exception("Supervisor check failed")
            if self._scheduled_backup is not None:
                try:
                    self._scheduled_backup()
                except Exception:
                    logger.exception("Scheduled backup failed")

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="fsm-supervisor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()


_supervisor: Optional[Supervisor] = None


def start_supervisor() -> Supervisor:
    global _supervisor
    if _supervisor is None:
        from backend.services.backup_service import run_scheduled_backup_if_due

        _supervisor = Supervisor(scheduled_backup=run_scheduled_backup_if_due)
    _supervisor.start()
    return _supervisor
