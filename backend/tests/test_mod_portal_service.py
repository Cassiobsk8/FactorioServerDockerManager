from __future__ import annotations

import json
import urllib.parse

import pytest

from backend.services import mod_portal_service as portal
from backend.services import mod_service
from backend.services.mod_service import ModError, ModNotFoundError

CATALOG = [
    {"name": "flib", "title": "Factorio Library", "owner": "raiguard", "summary": "Library", "downloads_count": 1000, "score": 5,
     "latest_release": {"version": "0.16.0", "released_at": "2026-01-01T00:00:00Z", "info_json": {"factorio_version": "2.0"}}},
    {"name": "RateCalculator", "title": "Rate Calculator", "owner": "raiguard", "summary": "Calculate rates", "downloads_count": 500, "score": 50,
     "latest_release": {"version": "3.3.0", "released_at": "2026-06-01T00:00:00Z", "info_json": {"factorio_version": "2.0"}}},
    {"name": "MaxRateCalculator", "title": "Max Rate Calculator", "owner": "someone", "summary": "Rates", "downloads_count": 300, "score": 10,
     "latest_release": {"version": "1.0.0", "released_at": "2025-01-01T00:00:00Z", "info_json": {"factorio_version": "2.0"}}},
    {"name": "pirate_ship", "title": "Pirate ship", "owner": "x", "summary": "A boat", "downloads_count": 50, "score": 99,
     "latest_release": {"version": "0.1.0", "released_at": "2026-09-01T00:00:00Z", "info_json": {"factorio_version": "2.0"}}},
    {"name": "helper", "title": "Helper", "owner": "y", "summary": "Helps with production rate math", "downloads_count": 10, "score": 1,
     "latest_release": {"version": "1.0.0", "released_at": "2024-01-01T00:00:00Z", "info_json": {"factorio_version": "2.0"}}},
]


class Http:
    def __init__(self):
        self.calls = []
        self.fail = False

    def __call__(self, url):
        self.calls.append(url)
        if self.fail:
            raise ModError("Could not reach the Mod Portal: offline")
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        if query.get("page_size") == ["max"]:
            return {"results": CATALOG}
        if query.get("sort") == ["created_at"]:
            return {"pagination": {"count": 2, "page_count": 1}, "results": [CATALOG[3], CATALOG[0]]}
        raise AssertionError(url)


@pytest.fixture
def http(tmp_path, monkeypatch):
    fake = Http()
    monkeypatch.setattr(portal, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(mod_service, "_http_get_json", fake)
    monkeypatch.setattr(mod_service, "get_factorio_version", lambda: "2.0.77")
    monkeypatch.setattr(mod_service, "INSTALL_DIR", tmp_path / "factorio")
    portal.reset_cache()
    yield fake
    portal.reset_cache()


def _names(result):
    return [item["name"] for item in result["results"]]


def test_sorts(http):
    assert _names(portal.browse("downloads"))[:3] == ["flib", "RateCalculator", "MaxRateCalculator"]
    assert _names(portal.browse("trending"))[:2] == ["pirate_ship", "RateCalculator"]
    assert _names(portal.browse("updated"))[:2] == ["pirate_ship", "RateCalculator"]
    # One catalogue download serves all of them, filtered by the installed version.
    catalog_calls = [url for url in http.calls if "page_size=max" in url]
    assert len(catalog_calls) == 1
    assert "version=2.0" in catalog_calls[0]


def test_newest_asks_the_portal(http):
    result = portal.browse("newest", page=1, page_size=10)
    assert _names(result) == ["pirate_ship", "flib"]
    query = urllib.parse.parse_qs(urllib.parse.urlparse(http.calls[-1]).query)
    assert query["sort"] == ["created_at"] and query["sort_order"] == ["desc"] and query["version"] == ["2.0"]


def test_search_relevance(http):
    # Exact title first, then titles containing the words, then summary matches.
    assert _names(portal.browse("downloads", query="Rate Calculator")) == ["RateCalculator", "MaxRateCalculator"]
    assert _names(portal.browse("downloads", query="rate")) == [
        "RateCalculator", "MaxRateCalculator", "pirate_ship", "helper",
    ]
    assert portal.browse("downloads", query="nothing-matches")["results"] == []


def test_pagination(http):
    first = portal.browse("downloads", page=1, page_size=2)
    second = portal.browse("downloads", page=3, page_size=2)
    assert first["page_count"] == 3 and first["total"] == 5
    assert _names(first) == ["flib", "RateCalculator"]
    assert _names(second) == ["helper"]


@pytest.mark.parametrize(
    "kwargs",
    [{"sort": "rating"}, {"page": 0}, {"page_size": 101}, {"page": "x"}, {"query": "x" * 101}],
)
def test_invalid_parameters(http, kwargs):
    with pytest.raises(ModError):
        portal.browse(**kwargs)


def test_installed_and_update_flags(http, tmp_path):
    mods = tmp_path / "factorio" / "mods"
    mods.mkdir(parents=True)
    (mods / "flib").mkdir()
    (mods / "flib" / "info.json").write_text(json.dumps({"name": "flib", "version": "0.15.0"}), encoding="utf-8")
    item = portal.browse("downloads")["results"][0]
    assert item["installed_version"] == "0.15.0"
    assert item["update_available"] is True


def test_cache_ttl_and_disk(http):
    first = portal.get_catalog(now=1000)
    assert first["stale"] is False
    portal.get_catalog(now=1000 + portal.CATALOG_TTL_SECONDS - 1)
    assert len(http.calls) == 1

    # A restarted manager reads the disk cache instead of downloading again.
    portal.reset_cache()
    portal.get_catalog(now=1000 + 60)
    assert len(http.calls) == 1

    portal.get_catalog(now=1000 + portal.CATALOG_TTL_SECONDS + 1)
    assert len(http.calls) == 2


def test_offline_serves_stale_cache(http):
    portal.get_catalog(now=1000)
    http.fail = True
    stale = portal.get_catalog(now=1000 + portal.CATALOG_TTL_SECONDS + 1)
    assert stale["stale"] is True
    assert len(stale["mods"]) == len(CATALOG)


def test_offline_without_cache_raises(http):
    http.fail = True
    with pytest.raises(ModError):
        portal.browse("downloads")


def test_unknown_factorio_version_lists_everything(http, monkeypatch):
    monkeypatch.setattr(mod_service, "get_factorio_version", lambda: "unknown")
    result = portal.browse("downloads")
    assert result["factorio_version"] is None
    assert "version=" not in http.calls[-1]


def test_find_by_title(http):
    assert [item["name"] for item in portal.find_by_title("rate calculator")] == ["RateCalculator"]
    assert portal.find_by_title("") == []


def test_details(http, monkeypatch):
    full = {
        "name": "RateCalculator",
        "title": "Rate Calculator",
        "owner": "raiguard",
        "description": "# Rate Calculator\n\nSee [docs](https://x) ![img](https://y)\n\n\n\nMore",
        "thumbnail": "/assets/abc.png",
        "releases": [
            {"version": "3.3.0", "info_json": {"factorio_version": "2.0", "dependencies": ["base >= 2.0", "flib >= 0.16"]}},
            {"version": "4.0.0", "info_json": {"factorio_version": "2.1", "dependencies": []}},
        ],
    }
    monkeypatch.setattr(mod_service, "get_portal_mod", lambda name: full)
    details = portal.get_details("RateCalculator")
    assert details["compatible_release"]["version"] == "3.3.0"
    assert [dep["name"] for dep in details["dependencies"]] == ["flib"]
    assert details["thumbnail_url"] == "https://assets-mod.factorio.com/assets/abc.png"
    assert details["portal_url"] == "https://mods.factorio.com/mod/RateCalculator"
    assert details["description"] == "Rate Calculator\n\nSee docs \n\nMore"


def test_details_unknown(http, monkeypatch):
    def missing(name):
        raise ModNotFoundError("Mod not found on the Mod Portal")

    monkeypatch.setattr(mod_service, "get_portal_mod", missing)
    with pytest.raises(ModNotFoundError):
        portal.get_details("nope")


def test_plain_text_drops_badges():
    markdown = "[![Ko-fi](https://img/x.svg)](https://ko-fi.com/a) [![C](https://img/y.svg)](https://crowdin.com)\n\n# Title\n\nSee [docs](https://d)."
    assert portal._plain_text(markdown) == "Title\n\nSee docs."
