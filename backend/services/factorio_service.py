from __future__ import annotations

import json
import logging
import os
import platform
import re
import signal
import shutil
import subprocess
import tarfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

from backend.config import (
    BASE_DIR,
    CONFIG_PATH,
    DEFAULT_INSTALL_ARCHIVE,
    DEFAULT_INSTALL_URL,
    INSTALL_DIR,
    INSTALL_PROGRESS_PATH,
    LOG_DIR,
    PID_PATH,
    SAVE_DIR,
    SERVER_SETTINGS_DIR,
    SERVER_SETTINGS_EXAMPLE_PATH,
    SERVER_SETTINGS_PATH,
    ADMINLIST_PATH,
    BANLIST_PATH,
    WHITELIST_PATH,
)
from backend.services.log_manager import get_log_manager
from backend.services.rcon_service import (
    RconAuthError,
    RconConnectionError,
    RconNotConfiguredError,
    RconTimeoutError,
    connect_rcon_service,
    disconnect_rcon_service,
    get_rcon_service,
)
from backend.services.runtime_session import get_runtime_session
from backend.services.save_service import load_active_save
from backend.services.settings_service import load_app_settings
from backend.services.startup_builder import RuntimeStartupBuilder, StartupConfiguration

logger = logging.getLogger("fsm.factorio")


class FactorioService:
    """Encapsulates all Factorio server lifecycle operations."""

    def get_status(self) -> str:
        # Checked first: during an update bin/ is briefly being swapped.
        if _maintenance is not None:
            return _maintenance
        if not is_server_installed():
            return "not_installed"
        if _stopping:
            return "stopping"
        # A stop can hold the lock for the whole shutdown: answer instead of blocking
        # every status poll behind it.
        if not _lifecycle_lock.acquire(timeout=0.5):
            return "stopping" if _stopping else "starting"
        try:
            pid = _read_pid()
            if pid is not None:
                if _is_process_running(pid):
                    return "running"
                _record_unexpected_exit(pid)
            return "crashed" if _last_exit is not None else "stopped"
        finally:
            _lifecycle_lock.release()

    def get_last_exit(self) -> Optional[Dict[str, Any]]:
        """Details of the last unexpected exit, or None after a clean stop/start."""
        return dict(_last_exit) if _last_exit is not None else None

    def start_server(self) -> str:
        global _process, _last_exit
        if _maintenance is not None and not _maintenance_owner_is_current_thread():
            raise RuntimeError("Factorio is being updated; try again when the update finishes")
        if not is_server_installed():
            raise RuntimeError("Server is not installed")

        if not is_platform_supported():
            raise RuntimeError(
                "Factorio server startup is supported only on Linux hosts/containers. "
                "The downloaded headless archive is Linux-only and cannot execute on Windows."
            )

        with _lifecycle_lock:
            pid = _read_pid()
            if pid is not None and _is_process_running(pid):
                return "already running"

            log_manager = get_log_manager()
            log_manager.ensure()
            log_manager.append_runtime(
                f"Starting factorio server (pid pending) {datetime.now(timezone.utc).isoformat()}"
            )

            cmd = _factorio_command()
            logger.info("Starting factorio server with cmd: %s", cmd)

            log_handle = log_manager.server_log.open("ab")
            try:
                process = subprocess.Popen(
                    cmd,
                    cwd=str(INSTALL_DIR),
                    stdin=subprocess.DEVNULL,
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    close_fds=True,
                )
            finally:
                log_handle.close()
            _process = process
            _last_exit = None
            _write_pid(process.pid)
            get_runtime_session().start(process.pid)
        connect_rcon_service()
        log_manager.append_runtime(
            f"Factorio started (pid={process.pid}) {datetime.now(timezone.utc).isoformat()}"
        )
        logger.info("Factorio started (pid=%s)", process.pid)
        return "started"

    def stop_server(self, timeout: Optional[float] = None) -> str:
        """Save (via RCON when available), SIGTERM, wait, and SIGKILL only as a last resort.

        The PID file is cleared only once the process is really gone, so a slow
        shutdown is never reported as "stopped" while Factorio is still writing the save.
        """
        global _last_exit, _stopping
        with _lifecycle_lock:
            _last_exit = None
            pid = _read_pid()
            if pid is None:
                return "not running"
            _stopping = True
            try:
                return self._stop_locked(pid, timeout)
            finally:
                _stopping = False

    def _stop_locked(self, pid: int, timeout: Optional[float]) -> str:
        if _is_process_running(pid):
            if timeout is None:
                timeout = _stop_timeout_seconds()
            _save_before_stop()
            _signal(pid, signal.SIGTERM)
            if not _wait_for_exit(pid, timeout):
                logger.warning(
                    "Factorio (pid=%s) did not exit %ss after SIGTERM; sending SIGKILL", pid, timeout
                )
                get_log_manager().append_runtime(
                    f"Factorio (pid={pid}) ignored SIGTERM for {timeout}s, killed "
                    f"{datetime.now(timezone.utc).isoformat()}"
                )
                _signal(pid, signal.SIGKILL)
                if not _wait_for_exit(pid, KILL_WAIT_SECONDS):
                    raise RuntimeError(f"Factorio process {pid} did not exit after SIGKILL")

        _clear_pid()
        get_runtime_session().stop()
        disconnect_rcon_service()
        logger.info("Factorio stopped (pid=%s)", pid)
        return "stopped"

    def restart_server(self) -> str:
        self.stop_server()
        return self.start_server()

    def install_server(self, archive_path: Optional[str] = None) -> str:
        if is_server_installed():
            return "already installed"

        get_log_manager().clear_all()

        downloaded_archive = False
        if archive_path:
            if archive_path.startswith("http://") or archive_path.startswith("https://"):
                archive = _download_archive(archive_path, destination_dir=_downloads_dir())
                downloaded_archive = True
            else:
                source = Path(archive_path)
                if not source.exists():
                    raise FileNotFoundError(f"Archive not found: {archive_path}")
                archive = source
        elif DEFAULT_INSTALL_ARCHIVE:
            archive = Path(DEFAULT_INSTALL_ARCHIVE)
            if not archive.exists():
                raise FileNotFoundError(f"Archive not found: {archive}")
        elif DEFAULT_INSTALL_URL:
            archive = _download_archive(DEFAULT_INSTALL_URL, destination_dir=_downloads_dir())
            downloaded_archive = True
        else:
            raise RuntimeError(
                "No Factorio server archive configured. Set FACTORIO_SERVER_ARCHIVE or FACTORIO_SERVER_ARCHIVE_URL."
            )

        INSTALL_DIR.mkdir(parents=True, exist_ok=True)
        logger.info("Installing server from archive: %s", archive)
        try:
            _extract_archive(archive)
        except Exception:
            logger.exception("Extraction failed")
            raise
        finally:
            if downloaded_archive:
                archive.unlink(missing_ok=True)  # ~70 MB that is never needed again

        # The official archive has no config/ (Factorio creates it on first run), but the
        # manager keeps server-settings.json and the access lists there from the start.
        (INSTALL_DIR / "config").mkdir(parents=True, exist_ok=True)
        try:
            validate_installation()
        except Exception:
            logger.exception("Installation validation failed")
            set_install_error("Installation validation failed")
            raise

        _set_install_progress(
            status="complete",
            stage="done",
            message="Installation completed successfully.",
            downloaded=0,
            total=0,
        )
        logger.info("Installation completed")
        return "installed"

    def get_install_status(self) -> str:
        if is_server_installed():
            return "installed"
        if DEFAULT_INSTALL_ARCHIVE:
            return f"configured archive: {Path(DEFAULT_INSTALL_ARCHIVE).name}"
        if DEFAULT_INSTALL_URL:
            return "configured install URL"
        return "not installed"


def _read_pid() -> Optional[int]:
    if not PID_PATH.exists():
        return None
    try:
        return int(PID_PATH.read_text(encoding="utf-8").strip())
    except ValueError:
        return None


def _write_pid(pid: int) -> None:
    PID_PATH.parent.mkdir(parents=True, exist_ok=True)
    PID_PATH.write_text(str(pid), encoding="utf-8")


def _clear_pid() -> None:
    if PID_PATH.exists():
        PID_PATH.unlink()


_process: Optional[subprocess.Popen] = None
_last_exit: Optional[Dict[str, Any]] = None
_stopping = False
_maintenance: Optional[str] = None
_maintenance_thread: Optional[int] = None
_lifecycle_lock = threading.RLock()

KILL_WAIT_SECONDS = 5.0
SAVE_WAIT_SECONDS = 15.0
_POLL_INTERVAL = 0.1


def _proc_state(pid: int) -> Optional[str]:
    """Single-letter state from /proc/<pid>/stat (``Z`` = zombie); None if unavailable."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    _, _, rest = stat.rpartition(")")
    fields = rest.split()
    return fields[0] if fields else None


def _is_process_running(pid: int) -> bool:
    """True only for a live (non-zombie) process.

    ``os.kill(pid, 0)`` alone also succeeds for a zombie, so a crashed child that
    nobody reaped used to be reported as "running" forever.
    """
    proc = _process
    if proc is not None and proc.pid == pid and hasattr(proc, "poll"):
        return proc.poll() is None
    if hasattr(os, "WNOHANG"):
        try:
            reaped, _ = os.waitpid(pid, os.WNOHANG)
            if reaped == pid:
                return False
        except ChildProcessError:
            pass  # not our child (e.g. started before the manager restarted)
        except OSError:
            return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    if _proc_state(pid) == "Z":
        return False
    # After a container restart PIDs are small and get reused: a stale server.pid can
    # point at an unrelated process (even the manager itself).
    if pid == os.getpid():
        return False
    argv0 = _proc_argv0(pid)
    return argv0 is None or Path(argv0).name == "factorio"


def _proc_argv0(pid: int) -> Optional[str]:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return None
    first = raw.split(b"\0", 1)[0]
    return first.decode("utf-8", errors="replace") if first else None


def set_maintenance(state: Optional[str]) -> None:
    """Report ``state`` (e.g. "updating") as the server status and block other starts.

    The thread that sets it may still start the server (the updater restarts it).
    """
    global _maintenance, _maintenance_thread
    _maintenance = state
    _maintenance_thread = threading.get_ident() if state is not None else None


def _maintenance_owner_is_current_thread() -> bool:
    return _maintenance_thread == threading.get_ident()


def claim_unhandled_exit() -> Optional[Dict[str, Any]]:
    """Return the last unexpected exit once (for the supervisor's auto-restart)."""
    with _lifecycle_lock:
        if _last_exit is None or _last_exit.get("restart_handled"):
            return None
        _last_exit["restart_handled"] = True
        return dict(_last_exit)


def clear_stale_pid() -> bool:
    """At manager boot: drop a server.pid left by a previous container/session."""
    with _lifecycle_lock:
        pid = _read_pid()
        if pid is None or _is_process_running(pid):
            return False
        _clear_pid()
        get_runtime_session().stop()
        get_log_manager().append_runtime(
            f"Cleared stale PID {pid} from a previous session {datetime.now(timezone.utc).isoformat()}"
        )
        return True


def _exit_code(pid: int) -> Optional[int]:
    proc = _process
    if proc is not None and proc.pid == pid:
        return getattr(proc, "returncode", None)
    return None


def _record_unexpected_exit(pid: int) -> None:
    """The PID file says running but the process is gone: Factorio exited on its own."""
    global _last_exit
    exit_code = _exit_code(pid)
    detected_at = datetime.now(timezone.utc).isoformat()
    _last_exit = {
        "pid": pid,
        "exit_code": exit_code,
        "detected_at": detected_at,
        "restart_handled": False,
    }
    _clear_pid()
    get_runtime_session().stop()
    try:
        disconnect_rcon_service()
    except Exception:  # pragma: no cover - best effort
        pass
    log_manager = get_log_manager()
    tail = "\n".join(log_manager.read_server_log().splitlines()[-40:])
    log_manager.append_crash(
        f"Factorio exited unexpectedly (pid={pid}, exit_code={exit_code}) at {detected_at}\n"
        f"--- last server log lines ---\n{tail}"
    )
    logger.error("Factorio exited unexpectedly (pid=%s, exit_code=%s)", pid, exit_code)


def _signal(pid: int, sig: int) -> None:
    try:
        os.kill(pid, sig)
    except OSError:
        pass


def _wait_for_exit(pid: int, timeout: float) -> bool:
    deadline = time.monotonic() + max(timeout, 0)
    while True:
        if not _is_process_running(pid):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_POLL_INTERVAL)


def _setting_bool(settings: Dict[str, Any], key: str) -> bool:
    return str(settings.get(key, "")).strip().lower() in {"1", "true", "yes", "on"}


def _stop_timeout_seconds() -> float:
    raw = load_app_settings().get("stop_timeout", "30")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 30.0
    return value if value > 0 else 30.0


def save_via_rcon(wait_seconds: Optional[float] = None) -> bool:
    """Ask Factorio to save over RCON and wait for "Saving finished" in the server log.

    Returns True when the save was confirmed. Best effort: False without RCON
    configured/connected or when the confirmation did not arrive in time.
    """
    if wait_seconds is None:
        wait_seconds = SAVE_WAIT_SECONDS
    try:
        service = get_rcon_service()
        if not service.is_connected():
            return False
        log_manager = get_log_manager()
        offset = len(log_manager.read_server_log())
        service.save_game()
    except (RconNotConfiguredError, RconConnectionError, RconAuthError, RconTimeoutError, OSError) as exc:
        logger.info("Skipping RCON save: %s", exc)
        return False

    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if "Saving finished" in log_manager.read_server_log()[offset:]:
            return True
        time.sleep(0.25)
    logger.warning("No 'Saving finished' within %ss after RCON /save", wait_seconds)
    return False


def _save_before_stop() -> None:
    save_via_rcon()


def is_platform_supported() -> bool:
    return platform.system() == "Linux"


def _downloads_dir() -> Path:
    """Where installer archives are downloaded: a writable volume (``data/cache``).

    The project root (``/app`` in the image) belongs to root and the container runs
    as an unprivileged user, so it cannot be used.
    """
    from backend.config import CACHE_DIR

    path = CACHE_DIR / "downloads"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _install_download_progress(downloaded: int, total: int) -> None:
    _set_install_progress(
        status="progress",
        stage="download",
        message="Downloading server archive...",
        downloaded=downloaded,
        total=total,
    )


def _download_archive(
    url: str,
    destination_dir: Optional[Path] = None,
    progress: Optional[Callable[[int, int], None]] = None,
) -> Path:
    """Download ``url`` into ``destination_dir`` (default: the project root), reporting progress."""
    directory = destination_dir if destination_dir is not None else BASE_DIR
    report = progress or _install_download_progress
    parsed = urllib.parse.urlparse(url)
    filename = Path(parsed.path).name or "factorio_headless"
    target = directory / filename
    if target.exists():
        target.unlink()

    target.parent.mkdir(parents=True, exist_ok=True)

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )

    with urllib.request.urlopen(request) as response:
        content_length = response.getheader("Content-Length")
        total = int(content_length) if content_length and content_length.isdigit() else 0
        report(0, total)

        content_disposition = response.headers.get("Content-Disposition", "")
        if "filename=" in content_disposition:
            filename_match = re.search(r'filename="?([^";]+)"?', content_disposition)
            if filename_match:
                target = directory / Path(filename_match.group(1)).name
        else:
            final_url = response.geturl()
            final_name = Path(urllib.parse.urlparse(final_url).path).name
            if final_name:
                target = directory / final_name

        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as out_file:
            downloaded = 0
            chunk_size = 8192
            while True:
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                out_file.write(chunk)
                downloaded += len(chunk)
                report(downloaded, total)

    logger.info("Downloaded archive to %s", target)
    return target


def _extract_archive(archive_path: Path) -> None:
    archive_type = None
    if archive_path.suffix == ".zip":
        archive_type = "zip"
    elif archive_path.suffixes[-2:] == [".tar", ".xz"] or archive_path.suffix == ".xz":
        archive_type = "tar.xz"
    else:
        with archive_path.open("rb") as file:
            header = file.read(8)
            if header.startswith(b"PK"):
                archive_type = "zip"
            elif header.startswith(b"\x1f\x8b") or header.startswith(b"7z"):
                archive_type = "tar.xz"

    if archive_type == "zip":
        with zipfile.ZipFile(archive_path, "r") as archive:
            archive.extractall(INSTALL_DIR)
    elif archive_type in ("tar.xz", "tar.gz", "tar.bz2"):
        with tarfile.open(archive_path, "r:*") as archive:
            archive.extractall(INSTALL_DIR)
    else:
        raise RuntimeError("Unsupported archive format. Use .zip, .tar.xz, .tar.gz or .tar.bz2")

    _set_install_progress(
        status="progress",
        stage="install",
        message="Extracting and installing server...",
        downloaded=0,
        total=0,
    )
    _normalize_install_directory()


def _normalize_install_directory() -> None:
    expected_bin = INSTALL_DIR / "bin" / "x64" / "factorio"
    if expected_bin.exists():
        return

    nested_bin = next(
        (path for path in INSTALL_DIR.rglob("bin/x64/factorio") if path.is_file()),
        None,
    )
    if nested_bin is None:
        extracted_items = [str(path.relative_to(INSTALL_DIR)) for path in INSTALL_DIR.iterdir()]
        raise RuntimeError(
            f"Archive extracted but Factorio binary not found in expected location. "
            f"Extracted entries: {extracted_items}"
        )

    nested_root = nested_bin
    while nested_root.parent != INSTALL_DIR:
        nested_root = nested_root.parent

    if nested_root == INSTALL_DIR:
        raise RuntimeError("Unexpected install layout after extraction")

    for child in nested_root.iterdir():
        target = INSTALL_DIR / child.name
        if target.exists():
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        shutil.move(str(child), str(target))

    if nested_root.exists():
        shutil.rmtree(nested_root)

    if not expected_bin.exists():
        raise RuntimeError("Factorio binary not found after normalizing extracted archive layout")


def is_server_installed() -> bool:
    return (INSTALL_DIR / "bin" / "x64" / "factorio").exists()


def validate_installation(install_dir: Optional[Path] = None) -> Dict[str, Any]:
    base = install_dir if install_dir is not None else INSTALL_DIR
    factorio_bin = base / "bin" / "x64" / "factorio"
    data_dir = base / "data"
    config_dir = base / "config"

    errors = []

    if not factorio_bin.exists():
        errors.append("Factorio binary not found at bin/x64/factorio")
    elif not os.access(factorio_bin, os.X_OK):
        errors.append("Factorio binary is not executable")

    if not data_dir.exists() or not data_dir.is_dir():
        errors.append("data/ directory not found")

    if not config_dir.exists() or not config_dir.is_dir():
        errors.append("config/ directory not found")

    if errors:
        raise RuntimeError("Invalid Factorio installation: " + "; ".join(errors))

    try:
        result = subprocess.run(
            [str(factorio_bin), "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(base),
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"Factorio --version failed with code {result.returncode}: {result.stderr.strip()}"
            )
        version_output = result.stdout.strip()
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Factorio --version timed out") from exc

    return {
        "valid": True,
        "binary": str(factorio_bin),
        "data_dir": str(data_dir),
        "config_dir": str(config_dir),
        "version": version_output,
    }


def _get_server_log_file() -> Path:
    return get_log_manager().server_log


def _get_install_log_file() -> Path:
    return get_log_manager().install_log


def _get_factorio_generated_log_file() -> Path:
    return get_log_manager().server_log


def _get_install_progress_file() -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    return INSTALL_PROGRESS_PATH


def _write_install_progress(progress: Dict[str, Union[str, int]]):
    progress_file = _get_install_progress_file()
    progress_file.write_text(json.dumps(progress, indent=2), encoding="utf-8")


def _read_install_progress() -> Dict[str, Union[str, int]]:
    progress_file = _get_install_progress_file()
    if not progress_file.exists():
        return {"status": "idle", "stage": "none", "downloaded": 0, "total": 0, "message": "Idle."}

    try:
        return json.loads(progress_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"status": "idle", "stage": "none", "downloaded": 0, "total": 0, "message": "Idle."}


def _clear_install_progress() -> None:
    progress_file = _get_install_progress_file()
    if progress_file.exists():
        progress_file.unlink()


def clear_install_progress() -> None:
    _clear_install_progress()


def _set_install_progress(
    status: str,
    stage: str,
    message: str,
    downloaded: int = 0,
    total: int = 0,
):
    _write_install_progress(
        {
            "status": status,
            "stage": stage,
            "message": message,
            "downloaded": downloaded,
            "total": total,
        }
    )


def get_install_progress() -> Dict[str, Union[str, int]]:
    return _read_install_progress()


def set_install_error(message: str) -> None:
    _set_install_progress(
        status="error",
        stage="failed",
        message=message,
        downloaded=0,
        total=0,
    )


def _install_in_progress() -> bool:
    progress = _read_install_progress()
    return progress.get("status") == "progress"


def get_logs() -> str:
    if not is_server_installed():
        return "Servidor não instalado."

    return get_log_manager().read_active_log(install_in_progress=_install_in_progress())


def clear_logs() -> None:
    get_log_manager().clear_active_log(install_in_progress=_install_in_progress())


def clear_install_logs() -> None:
    get_log_manager().clear_install_log()


def begin_install_logging() -> logging.Handler:
    return get_log_manager().install_logging_handler()


def end_install_logging(handler: logging.Handler) -> None:
    get_log_manager().remove_logging_handler(handler)


def clear_installation() -> None:
    try:
        FactorioService().stop_server()
    except RuntimeError as exc:
        log_error(f"Clear installation could not stop the server: {exc}")
        _clear_pid()
        get_runtime_session().stop()

    if INSTALL_DIR.exists():
        try:
            shutil.rmtree(INSTALL_DIR)
        except OSError as exc:
            log_error(f"Clear installation failed while removing install directory: {exc}")

    try:
        get_log_manager().clear_all()
    except OSError as exc:
        log_error(f"Clear installation failed while clearing logs: {exc}")

    clear_install_progress()


def load_server_config(config_path: Optional[Union[str, Path]] = None) -> Dict[str, str]:
    from backend.config import DEFAULT_CONFIG

    path = Path(config_path or CONFIG_PATH)
    old_path = BASE_DIR / "backend" / "server_config.json"

    if old_path.exists() and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(old_path), str(path))

    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
        return DEFAULT_CONFIG.copy()

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        data = {}

    merged = DEFAULT_CONFIG.copy()
    merged.update({k: v for k, v in data.items() if isinstance(v, str)})
    return merged


def save_server_config(
    config_path: Optional[Union[str, Path]] = None,
    values: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    path = Path(config_path or CONFIG_PATH)
    current = load_server_config(path)

    if values:
        current.update({k: v for k, v in values.items() if isinstance(v, str)})

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return current


class ServerSettingsExampleMissingError(RuntimeError):
    """Raised when no server-settings.json exists and the official example is unavailable."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


def _ensure_example_available() -> Path:
    if not SERVER_SETTINGS_EXAMPLE_PATH.exists():
        raise ServerSettingsExampleMissingError(
            "Official server-settings.example.json not found at "
            f"{SERVER_SETTINGS_EXAMPLE_PATH}. Cannot create a default server-settings.json. "
            "Reinstall the Factorio server or restore the example file."
        )
    return SERVER_SETTINGS_EXAMPLE_PATH


def _ensure_autosave_enabled(settings: Dict[str, Any]) -> Dict[str, Any]:
    if "autosave_enabled" not in settings:
        settings["autosave_enabled"] = True
    return settings


def load_server_settings(config_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    path = Path(config_path or SERVER_SETTINGS_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)

    if not path.exists():
        example = _ensure_example_available()
        shutil.copy(example, path)
        logger.info("Copied example server-settings to %s", path)

    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        raw = ""

    example = _ensure_example_available()
    resolved = example

    if not raw or raw.strip() == "":
        shutil.copy(example, path)
        logger.info("Replaced empty server-settings with example at %s", path)
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            raise ServerSettingsExampleMissingError(
                f"Example server-settings at {example} is not valid JSON."
            )
    else:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            shutil.copy(example, path)
            logger.warning("Invalid server-settings JSON; replaced with example at %s", path)
            try:
                parsed = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                raise ServerSettingsExampleMissingError(
                    f"Example server-settings at {example} is not valid JSON."
                )

    if isinstance(parsed, dict):
        keys = list(parsed.keys())
        only_comments = bool(keys) and all(isinstance(k, str) and k.startswith("_comment_") for k in keys)
        if not keys or only_comments:
            shutil.copy(example, path)
            logger.info("Server-settings was empty or comments-only; replaced with example at %s", path)
            try:
                parsed = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                raise ServerSettingsExampleMissingError(
                    f"Example server-settings at {example} is not valid JSON."
                )

    return _ensure_autosave_enabled(parsed)


def save_server_settings(settings: Dict[str, Any], config_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    path = Path(config_path or SERVER_SETTINGS_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    logger.info("Saved server-settings to %s", path)
    return settings


def build_server_settings_fields(settings: Dict[str, Any]) -> List[Dict[str, Any]]:
    def _recursive_build(data: Dict[str, Any], prefix: str = "") -> List[Dict[str, Any]]:
        comments = {
            key[len("_comment_"):]: value
            for key, value in data.items()
            if isinstance(key, str) and key.startswith("_comment_")
        }

        fields: List[Dict[str, Any]] = []
        for key, value in data.items():
            if isinstance(key, str) and key.startswith("_comment_"):
                continue

            path = f"{prefix}.{key}" if prefix else key
            comment = comments.get(key)

            if isinstance(value, dict):
                fields.append(
                    {
                        "key": key,
                        "path": path,
                        "comment": comment,
                        "type": "object",
                        "children": _recursive_build(value, path),
                    }
                )
            elif isinstance(value, bool):
                fields.append({"key": key, "path": path, "comment": comment, "type": "boolean", "value": value})
            elif isinstance(value, int):
                fields.append({"key": key, "path": path, "comment": comment, "type": "integer", "value": value})
            elif isinstance(value, float):
                fields.append({"key": key, "path": path, "comment": comment, "type": "number", "value": value})
            elif isinstance(value, list):
                fields.append(
                    {
                        "key": key,
                        "path": path,
                        "comment": comment,
                        "type": "json",
                        "value": json.dumps(value, indent=2, ensure_ascii=False),
                    }
                )
            else:
                fields.append({"key": key, "path": path, "comment": comment, "type": "string", "value": value})

        return fields

    return _recursive_build(settings)


def _get_nested_value(data: Any, path_parts: List[str]) -> Any:
    current = data
    for part in path_parts:
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _set_nested_value(data: Dict[str, Any], path_parts: List[str], value: Any) -> None:
    current: Dict[str, Any] = data
    for part in path_parts[:-1]:
        if part not in current or not isinstance(current[part], dict):
            current[part] = {}
        current = current[part]
    current[path_parts[-1]] = value


def _parse_setting_value(raw_value: str, existing_value: Any) -> Any:
    if isinstance(existing_value, bool):
        return raw_value.lower() == "true"

    if isinstance(existing_value, int) and not isinstance(existing_value, bool):
        try:
            return int(raw_value)
        except ValueError:
            return existing_value

    if isinstance(existing_value, float):
        try:
            return float(raw_value)
        except ValueError:
            return existing_value

    if isinstance(existing_value, list) or isinstance(existing_value, dict):
        try:
            parsed = json.loads(raw_value)
            return parsed
        except json.JSONDecodeError:
            return existing_value

    return raw_value


def update_server_settings_from_form(form: Dict[str, str], current_settings: Dict[str, Any]) -> Dict[str, Any]:
    updated = json.loads(json.dumps(current_settings))

    for raw_key, raw_value in form.items():
        if not raw_key.startswith("settings."):
            continue

        path = raw_key[len("settings.") :]
        if not path:
            continue

        path_parts = path.split(".")
        existing_value = _get_nested_value(current_settings, path_parts)
        parsed_value = _parse_setting_value(raw_value, existing_value)
        _set_nested_value(updated, path_parts, parsed_value)

    return updated


def _factorio_command(install_dir: Optional[Path] = None) -> List[str]:
    base = install_dir if install_dir is not None else INSTALL_DIR
    factorio_bin = base / "bin" / "x64" / "factorio"
    if not factorio_bin.exists():
        raise RuntimeError("Factorio binary not found. Install the server first.")

    active_save = load_active_save()
    if active_save is None:
        raise RuntimeError(
            "No active save configured. Create a new world, upload a save, or select an existing save before starting the server."
        )

    app_settings = load_app_settings()
    rcon_host = app_settings.get("rcon_host", "127.0.0.1")
    rcon_port = app_settings.get("rcon_port", "27015")
    rcon_password = app_settings.get("rcon_password", "")
    server_port = app_settings.get("server_port", "")
    bind = app_settings.get("bind", "")
    rcon_bind = app_settings.get("rcon_bind", rcon_host)
    server_id_raw = app_settings.get("server_id", "")
    server_id = Path(server_id_raw) if server_id_raw else None
    use_authserver_bans = app_settings.get("use_authserver_bans", "false").lower() == "true"
    factorio_username = app_settings.get("factorio_username", "")
    factorio_token = app_settings.get("factorio_service_token", "")

    logger.info("RCON Host: %s", rcon_host)
    logger.info("RCON Port: %s", rcon_port)
    logger.info("RCON Enabled: %s", bool(rcon_password))

    config = StartupConfiguration(
        factorio_bin=factorio_bin,
        active_save=active_save,
        rcon_port=rcon_port,
        rcon_password=rcon_password,
        port=server_port or None,
        bind=bind or None,
        rcon_bind=rcon_bind or None,
        server_id=server_id,
        use_authserver_bans=use_authserver_bans,
        server_settings=SERVER_SETTINGS_PATH if SERVER_SETTINGS_PATH.exists() else None,
        adminlist=ADMINLIST_PATH if ADMINLIST_PATH.exists() else None,
        banlist=BANLIST_PATH if BANLIST_PATH.exists() else None,
        whitelist=WHITELIST_PATH if WHITELIST_PATH.exists() else None,
        console_log=get_log_manager().server_log,
    )

    builder = RuntimeStartupBuilder(config)
    return builder.build()


def log_error(message: str) -> None:
    get_log_manager().append_server(message)
