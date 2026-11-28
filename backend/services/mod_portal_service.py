"""Browsing the Factorio Mod Portal: most downloaded, trending, newest, recently updated, search.

What the portal API allows (checked against mods.factorio.com):

* ``sort`` only honours ``name``, ``created_at`` and ``updated_at``: asking for
  ``downloads_count`` or ``score`` silently returns alphabetical order;
* there is no text search (``q`` is ignored, ``/api/search`` answers 405);
* ``/api/mods?page_size=max&version=<major.minor>`` returns the whole catalogue for a
  Factorio version (~10k mods, ~6 MB) with name, title, owner, summary, category,
  downloads_count, score and latest_release.

So the catalogue is downloaded once, cached (memory + ``data/cache``) for a few hours,
and sorted/searched here. Only "newest" asks the portal directly (``sort=created_at``),
because ``created_at`` is not part of the catalogue entries.

The portal has no user ratings; "trending" is its ``score`` (the site's "Trending").
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import CACHE_DIR
from backend.services import mod_service
from backend.services.mod_service import ModError

logger = logging.getLogger("fsm.mods.portal")

CATALOG_TTL_SECONDS = 6 * 3600
SORTS = ("downloads", "trending", "newest", "updated")
DEFAULT_PAGE_SIZE = 24
MAX_PAGE_SIZE = 100
ASSETS_URL = "https://assets-mod.factorio.com"
_FIELDS = ("name", "title", "owner", "summary", "category", "downloads_count", "score")

_lock = threading.Lock()
_memory: Dict[str, Dict[str, Any]] = {}


def _cache_path(version_key: str) -> Path:
    safe = re.sub(r"[^0-9A-Za-z_.-]", "_", version_key)
    return CACHE_DIR / f"mod_portal_{safe}.json"


def _slim(entry: Dict[str, Any]) -> Dict[str, Any]:
    item = {key: entry.get(key) for key in _FIELDS}
    release = entry.get("latest_release") or {}
    item["latest_version"] = release.get("version")
    item["released_at"] = release.get("released_at")
    item["factorio_version"] = (release.get("info_json") or {}).get("factorio_version")
    return item


def _catalog_url(factorio_version: Optional[str]) -> str:
    params = {"page_size": "max", "hide_deprecated": "true"}
    if factorio_version:
        params["version"] = factorio_version
    return f"{mod_service.PORTAL_URL}/api/mods?{urllib.parse.urlencode(params)}"


def _read_disk(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data.get("mods"), list):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _write_disk(path: Path, data: Dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        logger.warning("Could not write the Mod Portal cache: %s", exc)


def get_catalog(force: bool = False, now: Optional[float] = None) -> Dict[str, Any]:
    """``{"mods": [...], "fetched_at", "factorio_version", "stale"}`` for the installed Factorio."""
    now = time.time() if now is None else now
    factorio_version = mod_service._factorio_major_minor()
    key = factorio_version or "any"
    with _lock:
        cached = _memory.get(key) or _read_disk(_cache_path(key))
        if cached is not None and not force and now - cached.get("fetched_at", 0) < CATALOG_TTL_SECONDS:
            _memory[key] = cached
            return {**cached, "stale": False}
        try:
            payload = mod_service._http_get_json(_catalog_url(factorio_version))
            mods = [_slim(entry) for entry in payload.get("results") or [] if entry.get("name")]
        except ModError as exc:
            if cached is not None:
                logger.warning("Mod Portal unreachable, serving the cached catalogue: %s", exc)
                _memory[key] = cached
                return {**cached, "stale": True}
            raise
        fresh = {"mods": mods, "fetched_at": now, "factorio_version": factorio_version}
        _memory[key] = fresh
        _write_disk(_cache_path(key), fresh)
        logger.info("Mod Portal catalogue refreshed: %s mods for Factorio %s", len(mods), key)
        return {**fresh, "stale": False}


def reset_cache() -> None:
    with _lock:
        _memory.clear()


def _normalize(text: Any) -> str:
    return re.sub(r"[\s_\-]+", "", str(text or "").lower())


def _relevance(item: Dict[str, Any], query: str, compact: str) -> int:
    """Lower is better; -1 means no match."""
    name = str(item.get("name") or "").lower()
    title = str(item.get("title") or "").lower()
    if compact and compact in (_normalize(name), _normalize(title)):
        return 0
    if title.startswith(query) or name.startswith(query):
        return 1
    if query in title or query in name or (compact and compact in _normalize(title)):
        return 2
    if query in str(item.get("summary") or "").lower() or query in str(item.get("owner") or "").lower():
        return 3
    return -1


def search_catalog(query: str, mods: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    query = (query or "").strip().lower()
    if not query:
        return list(mods)
    compact = _normalize(query)
    scored = [(rank, item) for item in mods if (rank := _relevance(item, query, compact)) >= 0]
    scored.sort(key=lambda pair: (pair[0], -(pair[1].get("downloads_count") or 0)))
    return [item for _, item in scored]


def find_by_title(reference: str) -> List[Dict[str, Any]]:
    """Catalogue entries whose title or name equals ``reference`` (ignoring case and spaces)."""
    target = _normalize(reference)
    if not target:
        return []
    mods = get_catalog()["mods"]
    return [item for item in mods if target in (_normalize(item.get("title")), _normalize(item.get("name")))]


def _sorted(mods: List[Dict[str, Any]], sort: str) -> List[Dict[str, Any]]:
    if sort == "downloads":
        return sorted(mods, key=lambda item: -(item.get("downloads_count") or 0))
    if sort == "trending":
        return sorted(mods, key=lambda item: -(item.get("score") or 0))
    return sorted(mods, key=lambda item: item.get("released_at") or "", reverse=True)


def _annotate(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    installed = {name: record["version"] for name, record in mod_service._scan_user_mods().items()}
    annotated = []
    for item in results:
        item = dict(item)
        version = installed.get(item.get("name"))
        item["installed_version"] = version
        latest = item.get("latest_version")
        item["update_available"] = bool(
            version and latest and mod_service._version_tuple(latest) > mod_service._version_tuple(version)
        )
        annotated.append(item)
    return annotated


def _validate_paging(page: Any, page_size: Any) -> tuple[int, int]:
    try:
        page = int(page)
        page_size = int(page_size)
    except (TypeError, ValueError) as exc:
        raise ModError("page and page_size must be integers") from exc
    if page < 1 or not 1 <= page_size <= MAX_PAGE_SIZE:
        raise ModError(f"page must be >= 1 and page_size between 1 and {MAX_PAGE_SIZE}")
    return page, page_size


def _browse_newest(page: int, page_size: int) -> Dict[str, Any]:
    factorio_version = mod_service._factorio_major_minor()
    params = {
        "sort": "created_at",
        "sort_order": "desc",
        "hide_deprecated": "true",
        "page": str(page),
        "page_size": str(page_size),
    }
    if factorio_version:
        params["version"] = factorio_version
    payload = mod_service._http_get_json(f"{mod_service.PORTAL_URL}/api/mods?{urllib.parse.urlencode(params)}")
    pagination = payload.get("pagination") or {}
    return {
        "results": _annotate([_slim(entry) for entry in payload.get("results") or []]),
        "page": page,
        "page_size": page_size,
        "page_count": int(pagination.get("page_count") or 1),
        "total": int(pagination.get("count") or 0),
        "factorio_version": factorio_version,
        "stale": False,
        "cached_at": None,
    }


def browse(sort: str = "downloads", query: str = "", page: Any = 1, page_size: Any = DEFAULT_PAGE_SIZE) -> Dict[str, Any]:
    if sort not in SORTS:
        raise ModError(f"sort must be one of {', '.join(SORTS)}")
    page, page_size = _validate_paging(page, page_size)
    query = (query or "").strip()
    if len(query) > 100:
        raise ModError("Search text is too long")
    if sort == "newest" and not query:
        return _browse_newest(page, page_size)

    catalog = get_catalog()
    mods = catalog["mods"]
    # A search keeps relevance order; without one the requested sort applies.
    # ("newest" with a search falls back to recently updated: the catalogue has no created_at.)
    ordered = search_catalog(query, mods) if query else _sorted(mods, sort)
    total = len(ordered)
    page_count = max(1, math.ceil(total / page_size))
    start = (page - 1) * page_size
    return {
        "results": _annotate(ordered[start : start + page_size]),
        "page": page,
        "page_size": page_size,
        "page_count": page_count,
        "total": total,
        "factorio_version": catalog.get("factorio_version"),
        "stale": catalog.get("stale", False),
        "cached_at": catalog.get("fetched_at"),
    }


def _plain_text(markdown: str, limit: int = 4000) -> str:
    text = (markdown or "").replace("\r\n", "\n")
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)  # images
    text = re.sub(r"\[\s*\]\([^)]*\)", "", text)  # badge links whose label was an image
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # links -> label
    text = re.sub(r"[`*_#>]+", "", text)
    text = re.sub(r"(?m)^[ \t]+", "", text)  # left over by "## Heading", "> quote"
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def get_details(name: str) -> Dict[str, Any]:
    info = mod_service.get_portal_mod(name)
    try:
        release = mod_service._pick_release(info)
    except ModError:
        release = None
    dependencies = []
    if release:
        for raw in (release.get("info_json") or {}).get("dependencies") or []:
            parsed = mod_service.parse_dependency(raw)
            if parsed and parsed["name"] != "base":
                dependencies.append(parsed)
    thumbnail = info.get("thumbnail")
    installed = mod_service._scan_user_mods().get(info.get("name"))
    return {
        "name": info.get("name"),
        "title": info.get("title") or info.get("name"),
        "owner": info.get("owner"),
        "summary": info.get("summary"),
        "description": _plain_text(info.get("description") or ""),
        "category": info.get("category"),
        "tags": info.get("tags") or [],
        "downloads_count": info.get("downloads_count"),
        "score": info.get("score"),
        "thumbnail_url": f"{ASSETS_URL}{thumbnail}" if thumbnail and thumbnail.startswith("/") else None,
        "homepage": info.get("homepage") or None,
        "source_url": info.get("source_url") or None,
        "portal_url": f"{mod_service.PORTAL_URL}/mod/{urllib.parse.quote(info.get('name') or '')}",
        "compatible_release": (
            {
                "version": release.get("version"),
                "released_at": release.get("released_at"),
                "factorio_version": (release.get("info_json") or {}).get("factorio_version"),
            }
            if release
            else None
        ),
        "dependencies": dependencies,
        "installed_version": installed["version"] if installed else None,
    }
