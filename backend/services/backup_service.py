"""Backups of a save plus the server configuration, as one zip each in ``data/backups``.

Layout of a backup zip::

    manifest.json                     id, kind, save name, timestamps, versions
    save/<World>.zip                  the Factorio save
    config/server-settings.json       each config file that existed at backup time
    config/server-adminlist.json
    config/server-whitelist.json      (its presence is what enables the whitelist)
    config/server-banlist.json

Restoring writes back exactly the config files recorded in the manifest and removes
the ones that did not exist then, so the whitelist on/off state comes back too. A
``pre_restore`` backup of the current state is always taken first.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from backend.config import (
    ADMINLIST_PATH,
    BACKUPS_DIR,
    BANLIST_PATH,
    SERVER_SETTINGS_PATH,
    WHITELIST_PATH,
)
from backend.services import save_service
from backend.services.factorio_service import FactorioService, _setting_bool, save_via_rcon
from backend.services.metrics_service import get_factorio_version
from backend.services.settings_service import load_app_settings
from backend.version import APP_VERSION

logger = logging.getLogger("fsm.backups")

KINDS = ("manual", "scheduled", "pre_restore", "pre_update")
MANIFEST_NAME = "manifest.json"
_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.zip$")
_BACKUP_LOCK = threading.RLock()

INTERVAL_HOURS_RANGE = (1, 168)
KEEP_RANGE = (1, 100)


class BackupError(Exception):
    """A backup operation failed for a reason the user can act on."""


class BackupNotFoundError(BackupError):
    pass


def _config_files() -> Dict[str, Path]:
    # Resolved at call time so tests can patch the module-level paths.
    return {
        "server-settings.json": SERVER_SETTINGS_PATH,
        "server-adminlist.json": ADMINLIST_PATH,
        "server-whitelist.json": WHITELIST_PATH,
        "server-banlist.json": BANLIST_PATH,
    }


def _backups_dir() -> Path:
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    return BACKUPS_DIR


def _backup_path(backup_id: str) -> Path:
    if not isinstance(backup_id, str) or not _ID_PATTERN.match(backup_id):
        raise BackupNotFoundError(f"Invalid backup id: {backup_id!r}")
    path = _backups_dir() / backup_id
    if not path.is_file():
        raise BackupNotFoundError(f"Backup not found: {backup_id}")
    return path


def _slug(name: str) -> str:
    stem = Path(name).stem
    return re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")[:40] or "save"


def _server_running() -> bool:
    return FactorioService().get_status() == "running"


def _read_manifest(path: Path) -> Dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read(MANIFEST_NAME).decode("utf-8"))
    manifest["id"] = path.name
    manifest["size"] = path.stat().st_size
    return manifest


def create_backup(save_name: Optional[str] = None, kind: str = "manual") -> Dict[str, Any]:
    """Zip a save (the active one by default) together with the server config files."""
    if kind not in KINDS:
        raise ValueError(f"Unknown backup kind: {kind}")
    with _BACKUP_LOCK:
        save_name = save_name or save_service.get_active_save()
        if not save_name:
            raise BackupError("No save selected to back up")
        save_path = save_service.get_save_directory() / save_name
        if not save_path.is_file():
            raise BackupError(f"Save not found: {save_name}")

        # A running server only writes the save on autosave: ask for a fresh one.
        rcon_saved = False
        if kind != "pre_restore" and save_name == save_service.get_active_save() and _server_running():
            rcon_saved = save_via_rcon()

        now = datetime.now(timezone.utc)
        backup_id = f"{now.strftime('%Y%m%dT%H%M%S%f')}_{kind}_{_slug(save_name)}.zip"
        config_present = {name: path for name, path in _config_files().items() if path.is_file()}
        manifest = {
            "format": 1,
            "kind": kind,
            "save_name": save_name,
            "created_at": now.isoformat(),
            "created_ts": now.timestamp(),
            "config_files": sorted(config_present),
            "rcon_saved": rcon_saved,
            "app_version": APP_VERSION,
            "factorio_version": get_factorio_version(),
        }

        directory = _backups_dir()
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".zip", dir=directory)
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            # Saves are already compressed zips: store them as-is.
            with zipfile.ZipFile(tmp_path, "w") as archive:
                archive.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2), zipfile.ZIP_DEFLATED)
                archive.write(save_path, f"save/{save_name}", zipfile.ZIP_STORED)
                for name, path in config_present.items():
                    archive.write(path, f"config/{name}", zipfile.ZIP_DEFLATED)
            final_path = directory / backup_id
            os.replace(tmp_path, final_path)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise

        logger.info("Created %s backup %s of %s", kind, backup_id, save_name)
        return _read_manifest(final_path)


def list_backups() -> List[Dict[str, Any]]:
    backups = []
    for path in _backups_dir().glob("*.zip"):
        if path.name.startswith(".tmp-"):
            continue
        try:
            backups.append(_read_manifest(path))
        except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
            logger.warning("Skipping unreadable backup %s: %s", path.name, exc)
    backups.sort(key=lambda item: item.get("created_ts", 0), reverse=True)
    return backups


def get_backup_file(backup_id: str) -> Path:
    return _backup_path(backup_id)


def delete_backup(backup_id: str) -> Dict[str, Any]:
    with _BACKUP_LOCK:
        path = _backup_path(backup_id)
        path.unlink()
    logger.info("Deleted backup %s", backup_id)
    return {"status": "deleted", "id": backup_id}


def _write_atomic(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".restore-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def restore_backup(backup_id: str) -> Dict[str, Any]:
    """Restore a backup's save (and select it) and its config files.

    A running server is stopped first and started again afterwards, since Factorio
    reads both only at startup.
    """
    with _BACKUP_LOCK:
        path = _backup_path(backup_id)
        manifest = _read_manifest(path)
        save_name = manifest.get("save_name", "")
        # Names come from our own manifest, but never trust a path from an archive.
        if Path(save_name).name != save_name or not save_name.endswith(".zip"):
            raise BackupError(f"Backup has an invalid save name: {save_name!r}")
        known = _config_files()
        config_files = [name for name in manifest.get("config_files", []) if name in known]

        with zipfile.ZipFile(path) as archive:
            try:
                save_bytes = archive.read(f"save/{save_name}")
                config_bytes = {name: archive.read(f"config/{name}") for name in config_files}
            except KeyError as exc:
                raise BackupError(f"Backup is incomplete: {exc}") from exc

        service = FactorioService()
        was_running = service.get_status() == "running"
        if was_running:
            service.stop_server()

        safety = None
        if save_service.get_active_save():
            try:
                safety = create_backup(kind="pre_restore")
            except BackupError as exc:
                logger.warning("No pre-restore backup taken: %s", exc)

        _write_atomic(save_service.get_save_directory() / save_name, save_bytes)
        for name, target in known.items():
            if name in config_bytes:
                _write_atomic(target, config_bytes[name])
            elif target.exists():
                target.unlink()
        save_service.select_save(save_name)

        if was_running:
            service.start_server()

    logger.info("Restored backup %s (save %s, restarted=%s)", backup_id, save_name, was_running)
    return {
        "status": "restored",
        "id": backup_id,
        "save_name": save_name,
        "restarted": was_running,
        "safety_backup": safety["id"] if safety else None,
    }


def apply_retention(keep: int) -> List[str]:
    """Delete the oldest scheduled backups beyond ``keep``. Manual ones are never touched."""
    with _BACKUP_LOCK:
        scheduled = [item for item in list_backups() if item.get("kind") == "scheduled"]
        removed = []
        for item in scheduled[max(keep, 0):]:
            try:
                _backup_path(item["id"]).unlink()
                removed.append(item["id"])
            except (BackupError, OSError) as exc:
                logger.warning("Retention could not delete %s: %s", item["id"], exc)
    if removed:
        logger.info("Retention removed %s scheduled backup(s)", len(removed))
    return removed


def _int_setting(settings: Dict[str, Any], key: str, default: int, bounds: tuple) -> int:
    try:
        value = int(float(settings.get(key, default)))
    except (TypeError, ValueError):
        return default
    low, high = bounds
    return min(max(value, low), high)


def get_schedule() -> Dict[str, Any]:
    settings = load_app_settings()
    return {
        "enabled": _setting_bool(settings, "backup_schedule_enabled"),
        "interval_hours": _int_setting(settings, "backup_interval_hours", 6, INTERVAL_HOURS_RANGE),
        "keep": _int_setting(settings, "backup_keep", 10, KEEP_RANGE),
    }


def run_scheduled_backup_if_due(
    now: Optional[float] = None,
    is_running: Callable[[], bool] = _server_running,
) -> Optional[Dict[str, Any]]:
    """Called by the supervisor loop. Backs up only while the server runs (nothing changes otherwise)."""
    schedule = get_schedule()
    if not schedule["enabled"] or not is_running():
        return None
    now = time.time() if now is None else now
    last = next((item for item in list_backups() if item.get("kind") == "scheduled"), None)
    if last is not None and now - float(last.get("created_ts", 0)) < schedule["interval_hours"] * 3600:
        return None
    backup = create_backup(kind="scheduled")
    apply_retention(schedule["keep"])
    return backup
