"""Mods of the game server: ``<install>/mods`` and its ``mod-list.json``.

Two kinds of mods:

* built-in (``base``, ``elevated-rails``, ``quality``, ``space-age``): shipped in
  ``<install>/data``; they can be enabled or disabled (``base`` cannot) but never removed;
* user mods: ``<name>_<version>.zip`` files (or unpacked folders) in ``<install>/mods``.

Mod Portal downloads use the Factorio account (``service-username`` /
``service-token``) saved in Server Settings, which is what that account is for (H6).
Factorio reads mods only at startup, so every change marks "mods" as pending restart
while the server runs.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.config import INSTALL_DIR
from backend.services.factorio_services_service import (
    FACTORIO_TOKEN_KEY,
    FACTORIO_USERNAME_KEY,
    load_factorio_services,
)
from backend.services.metrics_service import get_factorio_version
from backend.services.runtime_state_service import mark_pending

logger = logging.getLogger("fsm.mods")

PORTAL_URL = "https://mods.factorio.com"
BUILTIN_MODS = ("base", "elevated-rails", "quality", "space-age")
REQUIRED_BUILTIN = "base"
MAX_DOWNLOAD_BYTES = 1024 * 1024 * 1024
MAX_DEPENDENCY_DEPTH = 10
HTTP_TIMEOUT_SECONDS = 60

_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,99}$")
_VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
_ZIP_NAME_PATTERN = re.compile(r"^(?P<name>.+)_(?P<version>\d+\.\d+\.\d+)$")
_DEPENDENCY_PATTERN = re.compile(
    r"^\s*(?P<prefix>!|\?|\(\?\)|~)?\s*(?P<name>[^<>=!]+?)\s*(?:(?P<op><=|>=|<|>|=)\s*(?P<version>\d+(?:\.\d+){0,2}))?\s*$"
)
_LOCK = threading.RLock()


class ModError(Exception):
    """A mod operation failed for a reason the user can act on."""


class ModNotFoundError(ModError):
    pass


class ModAccountError(ModError):
    """The Factorio account (username/token) is missing or was rejected."""


# --------------------------------------------------------------------------- paths


def _install_dir() -> Path:
    return INSTALL_DIR


def mods_dir() -> Path:
    return _install_dir() / "mods"


def _staging_dir() -> Path:
    """Downloads/uploads land here first: outside ``mods/`` so neither Factorio nor
    the scan below ever sees a half-written zip. Same filesystem, so the move is a rename."""
    path = _install_dir() / ".mod-staging"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _mod_list_path() -> Path:
    return mods_dir() / "mod-list.json"


def _version_tuple(version: str) -> Tuple[int, ...]:
    try:
        return tuple(int(part) for part in str(version).split("."))
    except ValueError:
        return (0,)


def _factorio_major_minor() -> Optional[str]:
    version = get_factorio_version()
    parts = str(version).split(".")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{parts[0]}.{parts[1]}"
    return None


def validate_mod_name(name: Any) -> str:
    if not isinstance(name, str) or not _NAME_PATTERN.match(name.strip()) or ".." in name:
        raise ModError(f"Invalid mod name: {name!r}")
    return name.strip()


def parse_mod_reference(value: str) -> str:
    """Accept a mod name or its portal URL (``https://mods.factorio.com/mod/<name>``)."""
    value = (value or "").strip()
    if value.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(value)
        if parsed.netloc not in {"mods.factorio.com", "www.mods.factorio.com"}:
            raise ModError("Only mods.factorio.com links are supported")
        parts = [urllib.parse.unquote(part) for part in parsed.path.split("/") if part]
        if len(parts) < 2 or parts[0] != "mod":
            raise ModError("Not a mod page link")
        value = parts[1]
    return validate_mod_name(value)


# --------------------------------------------------------------------- mod-list.json


def _read_mod_list() -> Dict[str, bool]:
    path = _mod_list_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(item["name"]): bool(item.get("enabled", True)) for item in data.get("mods", [])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ModError(f"mod-list.json is unreadable: {exc}") from exc


def _write_mod_list(states: Dict[str, bool]) -> None:
    states = dict(states)
    states[REQUIRED_BUILTIN] = True
    ordered = [name for name in BUILTIN_MODS if name in states]
    ordered += sorted((name for name in states if name not in BUILTIN_MODS), key=str.lower)
    payload = {"mods": [{"name": name, "enabled": states[name]} for name in ordered]}
    path = _mod_list_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------ installed mods


def _read_zip_info(path: Path) -> Dict[str, Any]:
    with zipfile.ZipFile(path) as archive:
        candidates = [name for name in archive.namelist() if name.count("/") == 1 and name.endswith("/info.json")]
        if len(candidates) != 1:
            raise ModError(f"{path.name} is not a Factorio mod (no <folder>/info.json)")
        return json.loads(archive.read(candidates[0]).decode("utf-8-sig"))


def _scan_user_mods() -> Dict[str, Dict[str, Any]]:
    """name -> {version, title, path, ...}; the newest version wins when several exist."""
    found: Dict[str, Dict[str, Any]] = {}
    directory = mods_dir()
    if not directory.is_dir():
        return found
    for entry in directory.iterdir():
        if entry.name.startswith("."):
            continue
        info: Optional[Dict[str, Any]] = None
        try:
            if entry.is_file() and entry.suffix == ".zip":
                info = _read_zip_info(entry)
            elif entry.is_dir() and (entry / "info.json").is_file():
                info = json.loads((entry / "info.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, ModError, zipfile.BadZipFile) as exc:
            logger.warning("Ignoring unreadable mod %s: %s", entry.name, exc)
            continue
        if not info or not info.get("name") or info.get("name") in BUILTIN_MODS:
            continue
        name = str(info["name"])
        record = {
            "name": name,
            "version": str(info.get("version", "")),
            "title": info.get("title") or name,
            "author": info.get("author", ""),
            "factorio_version": info.get("factorio_version", ""),
            "dependencies": list(info.get("dependencies") or []),
            "file": entry.name,
            "paths": [entry],
        }
        previous = found.get(name)
        if previous is None:
            found[name] = record
        else:
            newer, older = (
                (record, previous)
                if _version_tuple(record["version"]) > _version_tuple(previous["version"])
                else (previous, record)
            )
            newer["paths"] = older["paths"] + newer["paths"]
            found[name] = newer
    return found


def _builtin_available() -> List[str]:
    data = _install_dir() / "data"
    return [name for name in BUILTIN_MODS if (data / name / "info.json").is_file()]


def list_mods() -> Dict[str, Any]:
    with _LOCK:
        states = _read_mod_list()
        user = _scan_user_mods()
        builtin = [
            {
                "name": name,
                "enabled": True if name == REQUIRED_BUILTIN else states.get(name, True),
                "required": name == REQUIRED_BUILTIN,
            }
            for name in _builtin_available()
        ]
        mods = [
            {key: value for key, value in record.items() if key != "paths"}
            | {"enabled": states.get(name, True)}
            for name, record in sorted(user.items(), key=lambda item: item[0].lower())
        ]
    account = load_factorio_services()
    return {
        "mods": mods,
        "builtin": builtin,
        "factorio_version": get_factorio_version(),
        "account_configured": bool(account.get(FACTORIO_USERNAME_KEY) and account.get(FACTORIO_TOKEN_KEY)),
    }


def _mark_changed() -> None:
    # Imported here: factorio_service -> ... would otherwise be a cycle at import time.
    from backend.services.factorio_service import FactorioService

    if FactorioService().get_status() == "running":
        mark_pending("mods", "Mods")


def set_enabled(name: str, enabled: bool) -> Dict[str, Any]:
    name = validate_mod_name(name)
    with _LOCK:
        if name == REQUIRED_BUILTIN and not enabled:
            raise ModError("The base mod cannot be disabled")
        known = set(_builtin_available()) | set(_scan_user_mods())
        if name not in known:
            raise ModNotFoundError(f"Mod not installed: {name}")
        states = _read_mod_list()
        states[name] = bool(enabled)
        _write_mod_list(states)
    _mark_changed()
    return {"name": name, "enabled": bool(enabled)}


def remove_mod(name: str) -> Dict[str, Any]:
    name = validate_mod_name(name)
    with _LOCK:
        if name in BUILTIN_MODS:
            raise ModError("Built-in mods can be disabled but not removed")
        record = _scan_user_mods().get(name)
        if record is None:
            raise ModNotFoundError(f"Mod not installed: {name}")
        root = mods_dir().resolve()
        for path in record["paths"]:
            if path.resolve().parent != root:
                raise ModError(f"Refusing to delete outside the mods folder: {path}")
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        states = _read_mod_list()
        states.pop(name, None)
        _write_mod_list(states)
    _mark_changed()
    logger.info("Removed mod %s", name)
    return {"status": "removed", "name": name}


def _install_file(source: Path, name: str, version: str) -> Dict[str, Any]:
    """Move a validated zip into the mods folder, drop other versions, enable it."""
    with _LOCK:
        directory = mods_dir()
        directory.mkdir(parents=True, exist_ok=True)
        previous = _scan_user_mods().get(name)
        target = directory / f"{name}_{version}.zip"
        shutil.move(str(source), target)
        if previous is not None:
            for path in previous["paths"]:
                if path.resolve() == target.resolve():
                    continue
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
        states = _read_mod_list()
        states[name] = True
        _write_mod_list(states)
    logger.info("Installed mod %s %s", name, version)
    return {"name": name, "version": version, "replaced": previous["version"] if previous else None}


def install_uploaded(uploaded_file) -> Dict[str, Any]:
    """Install a mod zip uploaded through the UI."""
    fd, tmp_name = tempfile.mkstemp(prefix="upload-", suffix=".zip", dir=_staging_dir())
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        uploaded_file.save(tmp)
        try:
            info = _read_zip_info(tmp)
        except (zipfile.BadZipFile, ValueError) as exc:
            raise ModError(f"Not a valid mod zip: {exc}") from exc
        name = validate_mod_name(str(info.get("name", "")))
        version = str(info.get("version", ""))
        if name in BUILTIN_MODS:
            raise ModError("Built-in mods cannot be uploaded")
        if not _VERSION_PATTERN.match(version):
            raise ModError(f"Invalid mod version: {version!r}")
        result = _install_file(tmp, name, version)
    finally:
        tmp.unlink(missing_ok=True)

    # Without a Factorio account nothing can be downloaded: missing dependencies become
    # warnings, but the ones already installed are still enabled.
    try:
        credentials: Optional[Tuple[str, str]] = _credentials()
    except ModAccountError:
        credentials = None
    resolution = _Resolution(credentials)
    resolution.visited.add(name)
    _resolve_dependencies(name, list(info.get("dependencies") or []), resolution, 1)
    _mark_changed()
    return {
        **result,
        "installed": [result] + resolution.installed,
        "enabled": resolution.enabled,
        "warnings": resolution.warnings,
    }


# ------------------------------------------------------------------- Mod Portal


def _http_get_json(url: str) -> Dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": "FactorioServerManager", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ModNotFoundError("Mod not found on the Mod Portal") from exc
        raise ModError(f"Mod Portal answered HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise ModError(f"Could not reach the Mod Portal: {exc}") from exc


def _http_download(url: str, destination: Path, max_bytes: int = MAX_DOWNLOAD_BYTES) -> str:
    """Stream ``url`` to ``destination``; return its SHA-1. The URL holds the token: never log it."""
    request = urllib.request.Request(url, headers={"User-Agent": "FactorioServerManager"})
    sha1 = hashlib.sha1()
    total = 0
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response, open(destination, "wb") as out:
            final_host = urllib.parse.urlparse(response.geturl()).netloc
            if "login" in urllib.parse.urlparse(response.geturl()).path or response.headers.get_content_type() == "text/html":
                raise ModAccountError("The Mod Portal rejected the Factorio account (check username and token)")
            logger.info("Downloading mod from %s", final_host)
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ModError("Mod download is too large")
                sha1.update(chunk)
                out.write(chunk)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ModAccountError("The Mod Portal rejected the Factorio account (check username and token)") from exc
        raise ModError(f"Mod download failed with HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ModError(f"Mod download failed: {exc}") from exc
    return sha1.hexdigest()


def get_portal_mod(name: str) -> Dict[str, Any]:
    name = validate_mod_name(name)
    return _http_get_json(f"{PORTAL_URL}/api/mods/{urllib.parse.quote(name)}/full")


def _pick_release(info: Dict[str, Any], version: Optional[str] = None) -> Dict[str, Any]:
    releases = [release for release in info.get("releases") or [] if release.get("version")]
    if version:
        for release in releases:
            if release["version"] == version:
                return release
        raise ModNotFoundError(f"Version {version} of {info.get('name')} not found")
    target = _factorio_major_minor()
    compatible = [
        release
        for release in releases
        if target is None or (release.get("info_json") or {}).get("factorio_version") == target
    ]
    if not compatible:
        raise ModError(f"{info.get('name')} has no release for Factorio {target}")
    return max(compatible, key=lambda release: _version_tuple(release["version"]))


def parse_dependency(text: str) -> Optional[Dict[str, Any]]:
    match = _DEPENDENCY_PATTERN.match(text or "")
    if not match:
        return None
    prefix = match.group("prefix") or ""
    kind = {"": "required", "~": "required", "!": "incompatible", "?": "optional", "(?)": "optional"}[prefix]
    return {
        "name": match.group("name").strip(),
        "kind": kind,
        "op": match.group("op"),
        "version": match.group("version"),
    }


def _credentials() -> Tuple[str, str]:
    account = load_factorio_services()
    username = account.get(FACTORIO_USERNAME_KEY, "")
    token = account.get(FACTORIO_TOKEN_KEY, "")
    if not username or not token:
        raise ModAccountError("Configure the Factorio account (Server Settings) to download from the Mod Portal")
    return username, token


def _download_release(name: str, release: Dict[str, Any], username: str, token: str) -> Dict[str, Any]:
    download_path = release.get("download_url", "")
    if not download_path.startswith("/download/"):
        raise ModError(f"Unexpected download link for {name}")
    version = str(release["version"])
    if not _VERSION_PATTERN.match(version):
        raise ModError(f"Invalid version from the Mod Portal: {version!r}")
    query = urllib.parse.urlencode({"username": username, "token": token})
    url = f"{PORTAL_URL}{download_path}?{query}"
    fd, tmp_name = tempfile.mkstemp(prefix="download-", suffix=".zip", dir=_staging_dir())
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        digest = _http_download(url, tmp)
        expected = (release.get("sha1") or "").lower()
        if expected and digest != expected:
            raise ModError(f"Checksum mismatch for {name} {version}")
        info = _read_zip_info(tmp)
        if info.get("name") != name:
            raise ModError(f"Downloaded file is not {name}")
        return _install_file(tmp, name, version)
    finally:
        tmp.unlink(missing_ok=True)


def resolve_portal_name(reference: str) -> str:
    """Turn what the user typed into the portal's internal mod name.

    The portal API only knows internal names, while the site shows titles: "Rate
    Calculator" is ``RateCalculator``. When the text is not a name, look it up by title
    in the cached catalogue.
    """
    name = parse_mod_reference(reference)
    try:
        get_portal_mod(name)
        return name
    except ModNotFoundError:
        pass
    from backend.services.mod_portal_service import find_by_title

    matches = find_by_title(name)
    if len(matches) == 1:
        return str(matches[0]["name"])
    if not matches:
        raise ModNotFoundError(f"No mod named or titled {name!r} on the Mod Portal")
    candidates = ", ".join(f"{item['title']} ({item['name']})" for item in matches[:5])
    raise ModError(f"Several mods match {name!r}: {candidates}")


_COMPARATORS = {
    ">=": lambda a, b: a >= b,
    ">": lambda a, b: a > b,
    "=": lambda a, b: a == b,
    "<=": lambda a, b: a <= b,
    "<": lambda a, b: a < b,
}


def _satisfies(version: str, op: Optional[str], required: Optional[str]) -> bool:
    """Does ``version`` meet a dependency constraint like ``>= 0.17.0``? No constraint: yes."""
    if not op or not required:
        return True
    current, wanted = list(_version_tuple(version)), list(_version_tuple(required))
    width = max(len(current), len(wanted))
    current += [0] * (width - len(current))
    wanted += [0] * (width - len(wanted))
    return _COMPARATORS[op](tuple(current), tuple(wanted))


class _Resolution:
    """What one install did: downloads, mods switched on, and problems worth telling."""

    def __init__(self, credentials: Optional[Tuple[str, str]]) -> None:
        self.credentials = credentials
        self.installed: List[Dict[str, Any]] = []
        self.enabled: List[str] = []
        self.warnings: List[str] = []
        self.visited: set = set()


def _ensure_enabled(name: str, resolution: _Resolution) -> None:
    with _LOCK:
        states = _read_mod_list()
        # Absent from mod-list.json means enabled (Factorio's default).
        if states.get(name, True) is False:
            states[name] = True
            _write_mod_list(states)
            resolution.enabled.append(name)


def _constraint(dependency: Dict[str, Any]) -> str:
    if dependency.get("op") and dependency.get("version"):
        return f"{dependency['name']} {dependency['op']} {dependency['version']}"
    return dependency["name"]


def _resolve_dependencies(
    mod_name: str, dependencies: List[str], resolution: _Resolution, depth: int
) -> None:
    """Make every required dependency present, recent enough and enabled.

    Factorio refuses to start when a required dependency is missing, older than the
    constraint, or disabled, so each of those is fixed here (or reported).
    """
    if depth > MAX_DEPENDENCY_DEPTH:
        resolution.warnings.append(f"Dependency chain too deep at {mod_name}")
        return
    for raw in dependencies:
        dependency = parse_dependency(raw)
        if dependency is None or dependency["name"] == REQUIRED_BUILTIN:
            continue
        name = dependency["name"]
        if dependency["kind"] == "incompatible":
            states = _read_mod_list()
            present = set(_scan_user_mods()) | set(_builtin_available())
            if name in present and states.get(name, True):
                resolution.warnings.append(f"{mod_name} is incompatible with enabled mod {name}")
            continue
        if dependency["kind"] != "required":
            continue

        if name in BUILTIN_MODS:
            if name in _builtin_available():
                _ensure_enabled(name, resolution)
            else:
                resolution.warnings.append(f"{mod_name} needs {name}, which this Factorio installation does not include")
            continue

        current = _scan_user_mods().get(name)
        if current is not None and _satisfies(current["version"], dependency["op"], dependency["version"]):
            _ensure_enabled(name, resolution)
            if name not in resolution.visited:
                resolution.visited.add(name)
                _resolve_dependencies(name, current["dependencies"], resolution, depth + 1)
            continue

        if resolution.credentials is None:
            state = "is missing" if current is None else f"is {current['version']}, too old"
            resolution.warnings.append(
                f"{mod_name} needs {_constraint(dependency)} ({name} {state}): "
                "install it from the Mod Portal or set up the Factorio account"
            )
            continue
        try:
            _ensure_from_portal(name, None, resolution, depth + 1)
        except ModError as exc:
            resolution.warnings.append(f"Could not install {_constraint(dependency)} for {mod_name}: {exc}")
            continue
        after = _scan_user_mods().get(name)
        if after is None or not _satisfies(after["version"], dependency["op"], dependency["version"]):
            available = after["version"] if after else "none"
            resolution.warnings.append(
                f"{mod_name} needs {_constraint(dependency)}, but the newest release for this Factorio is {available}"
            )


def _ensure_from_portal(
    name: str, wanted: Optional[str], resolution: _Resolution, depth: int, explicit: bool = False
) -> None:
    """Install ``name`` (or update it when the portal has a newer compatible release), then its dependencies."""
    if name in resolution.visited:
        return
    resolution.visited.add(name)
    username, token = resolution.credentials  # type: ignore[misc]
    release = _pick_release(get_portal_mod(name), wanted)
    current = _scan_user_mods().get(name)
    # Never downgrade unless a version was asked for explicitly.
    if (
        current is None
        or (explicit and current["version"] != release["version"])
        or _version_tuple(release["version"]) > _version_tuple(current["version"])
    ):
        resolution.installed.append(_download_release(name, release, username, token))
        dependencies = (release.get("info_json") or {}).get("dependencies") or []
    else:
        _ensure_enabled(name, resolution)
        dependencies = current["dependencies"]
    _resolve_dependencies(name, list(dependencies), resolution, depth + 1)


def install_from_portal(reference: str, version: Optional[str] = None) -> Dict[str, Any]:
    """Install a mod (latest compatible release, or ``version``) with its required dependencies
    installed, updated to the required version and enabled."""
    name = parse_mod_reference(reference)
    if name in BUILTIN_MODS:
        raise ModError(f"{name} is built in: enable it instead")
    resolution = _Resolution(_credentials())
    name = resolve_portal_name(name)
    _ensure_from_portal(name, version, resolution, 0, explicit=version is not None)
    if resolution.installed or resolution.enabled:
        _mark_changed()
    if resolution.installed:
        status = "installed"
    elif resolution.enabled:
        status = "enabled"
    else:
        status = "already_installed"
    return {
        "status": status,
        "installed": resolution.installed,
        "enabled": resolution.enabled,
        "warnings": resolution.warnings,
    }


def check_updates(fetch: Optional[Callable[[str], Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    fetch = fetch or get_portal_mod
    results = []
    for name, record in sorted(_scan_user_mods().items(), key=lambda item: item[0].lower()):
        entry = {"name": name, "installed": record["version"], "latest": None, "update_available": False}
        try:
            release = _pick_release(fetch(name))
            entry["latest"] = release["version"]
            entry["update_available"] = _version_tuple(release["version"]) > _version_tuple(record["version"])
        except ModError as exc:
            entry["error"] = str(exc)
        results.append(entry)
    return results
