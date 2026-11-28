"""Updating the installed Factorio headless server from the UI.

* ``get_update_info()`` compares the installed version with
  ``https://factorio.com/api/latest-releases`` (``stable.headless``), cached for an hour.
* ``start_update()`` runs in a background thread and reports progress through
  ``get_progress()``:

  1. back up the active save (``pre_update``) while the server keeps running;
  2. download ``/get-download/<version>/headless/linux64`` and extract it into a
     staging folder next to the install, then check ``--version`` of the new binary;
  3. only now stop the server, swap in the entries the archive ships (``bin/``,
     ``data/``, ``config-path.cfg``) and keep everything else (``config/``, ``mods/``,
     ``player-data.json``, ...); on failure the previous files are moved back;
  4. start the server again if it was running.

Crossing a ``major.minor`` (2.0 -> 2.1) is allowed but flagged: mods built for the old
version may not load.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from backend.config import INSTALL_DIR
from backend.services import factorio_service
from backend.services.factorio_service import FactorioService, is_server_installed
from backend.services.metrics_service import get_factorio_version

logger = logging.getLogger("fsm.update")

RELEASES_URL = "https://factorio.com/api/latest-releases"
DOWNLOAD_URL = "https://factorio.com/get-download/{version}/headless/linux64"
RELEASES_TTL_SECONDS = 3600
_VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
# Entries of the install folder that belong to the user, never to the archive.
PRESERVED = {
    "config", "mods", "saves", "script-output", "player-data.json", "achievements.dat",
    ".mod-staging", ".fsm-update",
}

_lock = threading.Lock()
_releases_cache: Dict[str, Any] = {}
_progress: Dict[str, Any] = {"status": "idle"}
_thread: Optional[threading.Thread] = None


class UpdateError(Exception):
    """An update could not start or failed for a reason the user can act on."""


def _version_tuple(version: str) -> tuple:
    try:
        return tuple(int(part) for part in version.split("."))
    except (AttributeError, ValueError):
        return ()


def _http_get_json(url: str) -> Dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": "FactorioServerManager", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise UpdateError(f"Could not reach factorio.com: {exc}") from exc


def get_latest_version(force: bool = False, now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    cached = _releases_cache.get("stable")
    if cached and not force and now - cached["checked_at"] < RELEASES_TTL_SECONDS:
        return cached["version"]
    data = _http_get_json(RELEASES_URL)
    version = str(((data.get("stable") or {}).get("headless")) or "")
    if not _VERSION_PATTERN.match(version):
        raise UpdateError(f"Unexpected answer from factorio.com: {version!r}")
    _releases_cache["stable"] = {"version": version, "checked_at": now}
    return version


def get_update_info(force: bool = False) -> Dict[str, Any]:
    installed = get_factorio_version() if is_server_installed() else None
    if installed is not None and not _VERSION_PATTERN.match(str(installed)):
        installed = None
    info: Dict[str, Any] = {
        "installed": installed,
        "latest": None,
        "update_available": False,
        "major_change": False,
        "error": None,
        "progress": get_progress(),
    }
    try:
        latest = get_latest_version(force=force)
    except UpdateError as exc:
        info["error"] = str(exc)
        return info
    info["latest"] = latest
    if installed:
        info["update_available"] = _version_tuple(latest) > _version_tuple(installed)
        info["major_change"] = _version_tuple(latest)[:2] != _version_tuple(installed)[:2]
    return info


def get_progress() -> Dict[str, Any]:
    return dict(_progress)


def _set_progress(**values: Any) -> None:
    _progress.update(values)
    _progress["updated_at"] = datetime.now(timezone.utc).isoformat()


def start_update(version: Optional[str] = None, runner: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
    """Validate and start the update in the background. ``runner`` lets tests run it inline."""
    global _thread
    if not is_server_installed():
        raise UpdateError("Factorio is not installed")
    installed = str(get_factorio_version())
    target = version or get_latest_version(force=True)
    if not _VERSION_PATTERN.match(str(target)):
        raise UpdateError(f"Invalid version: {target!r}")
    if _VERSION_PATTERN.match(installed) and _version_tuple(target) <= _version_tuple(installed):
        raise UpdateError(f"Factorio {installed} is already up to date")
    with _lock:
        if _progress.get("status") == "running":
            raise UpdateError("An update is already running")
        _progress.clear()
        _set_progress(
            status="running", stage="backup", message="", from_version=installed, to_version=target,
            downloaded=0, total=0, error=None, safety_backup=None,
        )
    if runner is not None:
        runner(lambda: _run_update(target))
    else:
        _thread = threading.Thread(target=_run_update, args=(target,), name="fsm-factorio-update", daemon=True)
        _thread.start()
    return get_progress()


def _staging_dir() -> Path:
    # Inside the install folder: writable for the unprivileged container user and on the
    # same filesystem, so the swap is a cheap rename. Never touched by the swap itself.
    return INSTALL_DIR / ".fsm-update"


def _find_root(extracted: Path) -> Path:
    for binary in extracted.rglob("bin/x64/factorio"):
        if binary.is_file():
            return binary.parent.parent.parent
    raise UpdateError("The downloaded archive does not contain bin/x64/factorio")


def _binary_version(root: Path) -> str:
    binary = root / "bin" / "x64" / "factorio"
    try:
        result = subprocess.run(
            [str(binary), "--version"], capture_output=True, text=True, timeout=60, cwd=str(root)
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UpdateError(f"The new Factorio binary does not run: {exc}") from exc
    match = re.search(r"Version:\s*(\d+\.\d+\.\d+)", result.stdout or "")
    if result.returncode != 0 or not match:
        raise UpdateError(f"The new Factorio binary does not run: {(result.stderr or result.stdout).strip()[:300]}")
    return match.group(1)


def _extract(archive: Path, destination: Path) -> None:
    import tarfile
    import zipfile

    destination.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(destination)
        return
    with tarfile.open(archive, "r:*") as bundle:
        # "tar" filter: no absolute paths or "..", but keeps the links the archive ships.
        bundle.extractall(destination, filter="tar")


def _swap(new_root: Path, backup_dir: Path) -> None:
    """Move the archive's entries into the install folder; the replaced ones go to ``backup_dir``."""
    moved: list = []
    backup_dir.mkdir(parents=True, exist_ok=True)
    try:
        for entry in sorted(new_root.iterdir()):
            if entry.name in PRESERVED:
                continue
            target = INSTALL_DIR / entry.name
            if target.exists():
                shutil.move(str(target), str(backup_dir / entry.name))
            moved.append(entry.name)
            shutil.move(str(entry), str(target))
    except Exception:
        # Put the previous version back exactly as it was.
        for name in reversed(moved):
            current = INSTALL_DIR / name
            if current.is_dir():
                shutil.rmtree(current, ignore_errors=True)
            elif current.exists():
                current.unlink()
            previous = backup_dir / name
            if previous.exists():
                shutil.move(str(previous), str(current))
        raise


def _run_update(target: str) -> None:
    service = FactorioService()
    staging = _staging_dir()
    was_running = False
    try:
        # 1. Safety backup of the active save while the server still runs.
        _set_progress(stage="backup")
        try:
            from backend.services.backup_service import BackupError, create_backup

            backup = create_backup(kind="pre_update")
            _set_progress(safety_backup=backup["id"])
        except BackupError as exc:
            logger.info("No pre-update backup: %s", exc)

        # 2. Download and check the new version, still without touching the server.
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        _set_progress(stage="download")
        archive = factorio_service._download_archive(
            DOWNLOAD_URL.format(version=target),
            destination_dir=staging,
            progress=lambda downloaded, total: _set_progress(downloaded=downloaded, total=total),
        )
        _set_progress(stage="extract")
        extracted = staging / "extracted"
        _extract(archive, extracted)
        new_root = _find_root(extracted)
        found = _binary_version(new_root)
        if found != target:
            raise UpdateError(f"Downloaded Factorio {found}, expected {target}")

        # 3. Swap with the server stopped and nothing else using the binary.
        from backend.services.world_builder_service import _FACTORIO_RUN_LOCK, clear_preview_cache

        _set_progress(stage="install")
        was_running = service.get_status() == "running"
        factorio_service.set_maintenance("updating")
        with _FACTORIO_RUN_LOCK:
            if was_running:
                service.stop_server()
            _swap(new_root, staging / "previous")
        factorio_service.set_maintenance(None)
        clear_preview_cache()  # previews rendered by the old binary are outdated

        # 4. Back to where we were.
        if was_running:
            _set_progress(stage="start")
            service.start_server()
        _set_progress(status="done", stage="done", to_version=get_factorio_version())
        logger.info("Factorio updated to %s", target)
    except Exception as exc:
        factorio_service.set_maintenance(None)
        logger.exception("Factorio update failed")
        _set_progress(status="error", error=str(exc))
        if was_running and service.get_status() != "running":
            try:
                service.start_server()
            except Exception:
                logger.exception("Could not restart Factorio after the failed update")
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def reset_state() -> None:
    _releases_cache.clear()
    _progress.clear()
    _progress["status"] = "idle"
