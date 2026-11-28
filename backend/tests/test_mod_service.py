from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from backend.services import mod_service
from backend.services.mod_service import ModAccountError, ModError, ModNotFoundError


def mod_zip_bytes(name: str, version: str, dependencies=None, factorio_version="2.0") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        info = {
            "name": name,
            "version": version,
            "title": name.title(),
            "factorio_version": factorio_version,
            "dependencies": dependencies or ["base >= 2.0"],
        }
        archive.writestr(f"{name}_{version}/info.json", json.dumps(info))
        archive.writestr(f"{name}_{version}/control.lua", "")
    return buffer.getvalue()


class FakePortal:
    """Releases keyed by mod name; downloads write the matching zip."""

    def __init__(self):
        self.mods = {}
        self.downloads = []

    def add(self, name, version, factorio_version="2.0", dependencies=None, sha1=None, title=None):
        data = mod_zip_bytes(name, version, dependencies, factorio_version)
        release = {
            "download_url": f"/download/{name}/{version}",
            "file_name": f"{name}_{version}.zip",
            "info_json": {"factorio_version": factorio_version, "dependencies": dependencies or ["base >= 2.0"]},
            "sha1": sha1 if sha1 is not None else hashlib.sha1(data).hexdigest(),
            "version": version,
            "_data": data,
        }
        entry = self.mods.setdefault(name, {"name": name, "title": title or name, "releases": []})
        entry["releases"].append(release)

    def get_json(self, url):
        if "/api/mods?" in url:  # catalogue listing (mod_portal_service)
            self.catalog_calls = getattr(self, "catalog_calls", 0) + 1
            return {
                "results": [
                    {"name": mod["name"], "title": mod["title"], "downloads_count": 0, "score": 0,
                     "latest_release": mod["releases"][-1]}
                    for mod in self.mods.values()
                ]
            }
        name = url.split("/api/mods/")[1].rsplit("/full", 1)[0]
        name = mod_service.urllib.parse.unquote(name)
        if name not in self.mods:
            raise ModNotFoundError("Mod not found on the Mod Portal")
        return self.mods[name]

    def download(self, url, destination):
        assert "username=player" in url and "token=secret" in url
        path = url.split(mod_service.PORTAL_URL, 1)[1].split("?", 1)[0]
        for mod in self.mods.values():
            for release in mod["releases"]:
                if release["download_url"] == path:
                    Path(destination).write_bytes(release["_data"])
                    self.downloads.append(path)
                    return hashlib.sha1(release["_data"]).hexdigest()
        raise AssertionError(path)


@pytest.fixture(autouse=True)
def _isolated_portal_cache(tmp_path, monkeypatch):
    from backend.services import mod_portal_service

    monkeypatch.setattr(mod_portal_service, "CACHE_DIR", tmp_path / "cache")
    mod_portal_service.reset_cache()
    yield
    mod_portal_service.reset_cache()


@pytest.fixture
def env(tmp_path, monkeypatch):
    install = tmp_path / "factorio"
    for builtin in ("base", "quality", "space-age", "elevated-rails"):
        (install / "data" / builtin).mkdir(parents=True)
        (install / "data" / builtin / "info.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(mod_service, "INSTALL_DIR", install)
    monkeypatch.setattr(mod_service, "get_factorio_version", lambda: "2.0.77")
    account = {"factorio_username": "player", "factorio_service_token": "secret"}
    monkeypatch.setattr(mod_service, "load_factorio_services", lambda: account)
    pending = []
    monkeypatch.setattr(mod_service, "_mark_changed", lambda: pending.append("mods"))
    portal = FakePortal()
    monkeypatch.setattr(mod_service, "_http_get_json", portal.get_json)
    monkeypatch.setattr(mod_service, "_http_download", portal.download)
    return {"mods": install / "mods", "portal": portal, "pending": pending, "account": account}


def _mod_list(env):
    data = json.loads((env["mods"] / "mod-list.json").read_text(encoding="utf-8"))
    return {item["name"]: item["enabled"] for item in data["mods"]}


class Upload:
    def __init__(self, data: bytes):
        self.data = data

    def save(self, path):
        Path(path).write_bytes(self.data)


def test_list_without_mod_list_uses_factorio_defaults(env):
    result = mod_service.list_mods()
    assert result["mods"] == []
    assert [item["name"] for item in result["builtin"]] == ["base", "elevated-rails", "quality", "space-age"]
    assert all(item["enabled"] for item in result["builtin"])
    assert result["account_configured"] is True


def test_toggle_builtin_dlc_and_base_is_locked(env):
    mod_service.set_enabled("space-age", False)
    assert _mod_list(env)["space-age"] is False
    assert _mod_list(env)["base"] is True
    with pytest.raises(ModError):
        mod_service.set_enabled("base", False)
    with pytest.raises(ModError):
        mod_service.remove_mod("quality")
    assert env["pending"] == ["mods"]


def test_install_latest_compatible_release_with_required_dependencies(env):
    portal = env["portal"]
    portal.add("helper-lib", "1.0.0")
    portal.add("helper-lib", "1.2.0")
    portal.add("fancy", "1.0.0")
    portal.add("fancy", "1.5.0", dependencies=["base >= 2.0", "helper-lib >= 1.0", "? optional-mod", "! evil-mod", "~ space-age"])
    portal.add("fancy", "2.0.0", factorio_version="2.1")  # not for our 2.0 server

    result = mod_service.install_from_portal("https://mods.factorio.com/mod/fancy")

    assert result["status"] == "installed"
    assert [(item["name"], item["version"]) for item in result["installed"]] == [
        ("fancy", "1.5.0"),
        ("helper-lib", "1.2.0"),
    ]
    assert sorted(path.name for path in env["mods"].glob("*.zip")) == ["fancy_1.5.0.zip", "helper-lib_1.2.0.zip"]
    assert _mod_list(env) == {"base": True, "fancy": True, "helper-lib": True}
    assert env["pending"] == ["mods"]

    # Installing again is a no-op.
    again = mod_service.install_from_portal("fancy")
    assert again["status"] == "already_installed"
    assert len(portal.downloads) == 2


def test_update_replaces_old_version(env):
    portal = env["portal"]
    portal.add("fancy", "1.0.0")
    mod_service.install_from_portal("fancy", version="1.0.0")
    portal.add("fancy", "1.1.0")

    updates = mod_service.check_updates()
    assert updates == [{"name": "fancy", "installed": "1.0.0", "latest": "1.1.0", "update_available": True}]

    result = mod_service.install_from_portal("fancy")
    assert result["installed"][0]["replaced"] == "1.0.0"
    assert [path.name for path in env["mods"].glob("*.zip")] == ["fancy_1.1.0.zip"]


def test_checksum_mismatch_is_rejected(env):
    env["portal"].add("fancy", "1.0.0", sha1="0" * 40)
    with pytest.raises(ModError, match="Checksum"):
        mod_service.install_from_portal("fancy")
    assert list(env["mods"].glob("*.zip")) == []


def test_requires_account(env):
    env["account"]["factorio_service_token"] = ""
    with pytest.raises(ModAccountError):
        mod_service.install_from_portal("fancy")


def test_no_release_for_this_factorio(env):
    env["portal"].add("fancy", "3.0.0", factorio_version="2.1")
    with pytest.raises(ModError, match="no release for Factorio 2.0"):
        mod_service.install_from_portal("fancy")


def test_unknown_mod(env):
    with pytest.raises(ModNotFoundError):
        mod_service.install_from_portal("does-not-exist")


@pytest.mark.parametrize(
    "reference",
    ["../evil", "a/../../b", "https://evil.example/mod/x", "https://mods.factorio.com/user/x", "", "base"],
)
def test_bad_references(env, reference):
    with pytest.raises(ModError):
        mod_service.install_from_portal(reference)


def test_upload_and_remove(env):
    result = mod_service.install_uploaded(Upload(mod_zip_bytes("local-mod", "0.1.0")))
    assert result["name"] == "local-mod" and result["version"] == "0.1.0" and result["replaced"] is None
    assert result["installed"] == [{"name": "local-mod", "version": "0.1.0", "replaced": None}]
    assert result["enabled"] == [] and result["warnings"] == []
    listed = mod_service.list_mods()["mods"]
    assert [(item["name"], item["version"], item["enabled"]) for item in listed] == [("local-mod", "0.1.0", True)]

    mod_service.set_enabled("local-mod", False)
    assert mod_service.list_mods()["mods"][0]["enabled"] is False

    mod_service.remove_mod("local-mod")
    assert mod_service.list_mods()["mods"] == []
    assert "local-mod" not in _mod_list(env)
    assert [path.name for path in env["mods"].iterdir()] == ["mod-list.json"]


def test_upload_rejects_non_mod_zip(env):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("readme.txt", "hi")
    with pytest.raises(ModError):
        mod_service.install_uploaded(Upload(buffer.getvalue()))
    with pytest.raises(ModError):
        mod_service.install_uploaded(Upload(b"not a zip"))
    with pytest.raises(ModError):
        mod_service.install_uploaded(Upload(mod_zip_bytes("space-age", "2.0.0")))
    assert not env["mods"].exists() or list(env["mods"].iterdir()) == []
    staging = env["mods"].parent / ".mod-staging"
    assert list(staging.iterdir()) == [], "rejected uploads leave nothing behind"


def test_unpacked_folder_mod_is_listed(env):
    folder = env["mods"] / "dev-mod"
    folder.mkdir(parents=True)
    (folder / "info.json").write_text(json.dumps({"name": "dev-mod", "version": "0.0.1"}), encoding="utf-8")
    assert [item["name"] for item in mod_service.list_mods()["mods"]] == ["dev-mod"]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("base >= 2.0", ("base", "required", ">=", "2.0")),
        ("? optional-mod", ("optional-mod", "optional", None, None)),
        ("(?) hidden-opt >= 1.1.0", ("hidden-opt", "optional", ">=", "1.1.0")),
        ("! bad-mod", ("bad-mod", "incompatible", None, None)),
        ("~ soft-dep", ("soft-dep", "required", None, None)),
        ("Mod With Spaces = 1.0.0", ("Mod With Spaces", "required", "=", "1.0.0")),
    ],
)
def test_parse_dependency(text, expected):
    parsed = mod_service.parse_dependency(text)
    assert (parsed["name"], parsed["kind"], parsed["op"], parsed["version"]) == expected


def test_install_by_title_resolves_internal_name(env):
    # The site shows titles; the API only knows internal names ("Rate Calculator" -> RateCalculator).
    env["portal"].add("RateCalculator", "3.3.0", title="Rate Calculator")
    result = mod_service.install_from_portal("Rate Calculator")
    assert [item["name"] for item in result["installed"]] == ["RateCalculator"]


def test_install_by_title_with_several_matches_lists_candidates(env):
    env["portal"].add("rate-calc-a", "1.0.0", title="Rate Calc")
    env["portal"].add("rate_calc", "1.0.0", title="Other")
    with pytest.raises(ModError, match="Several mods match"):
        mod_service.install_from_portal("rate calc")


# ------------------------------------------------------------ dependency resolution


def _install_local(env, name, version, dependencies=None, enabled=True):
    mod_service.install_uploaded(Upload(mod_zip_bytes(name, version, dependencies)))
    if not enabled:
        mod_service.set_enabled(name, False)


def test_outdated_dependency_is_updated(env):
    _install_local(env, "flib", "0.15.0")
    env["portal"].add("flib", "0.15.0")
    env["portal"].add("flib", "0.17.2")
    env["portal"].add("RateCalculator", "3.3.8", dependencies=["base >= 2.0", "flib >= 0.17.0"])

    result = mod_service.install_from_portal("RateCalculator")

    assert [(item["name"], item["version"], item["replaced"]) for item in result["installed"]] == [
        ("RateCalculator", "3.3.8", None),
        ("flib", "0.17.2", "0.15.0"),
    ]
    assert result["warnings"] == []
    assert sorted(path.name for path in env["mods"].glob("flib*.zip")) == ["flib_0.17.2.zip"]


def test_disabled_dependency_is_enabled(env):
    _install_local(env, "flib", "0.17.0", enabled=False)
    env["portal"].add("RateCalculator", "3.3.8", dependencies=["flib >= 0.17.0"])
    result = mod_service.install_from_portal("RateCalculator")
    assert result["enabled"] == ["flib"]
    assert _mod_list(env)["flib"] is True
    assert [item["name"] for item in result["installed"]] == ["RateCalculator"]


def test_disabled_builtin_dependency_is_enabled(env):
    mod_service.set_enabled("space-age", False)
    env["portal"].add("planet-mod", "1.0.0", dependencies=["base >= 2.0", "~ space-age >= 2.0"])
    result = mod_service.install_from_portal("planet-mod")
    assert result["enabled"] == ["space-age"]
    assert _mod_list(env)["space-age"] is True


def test_missing_builtin_dependency_warns(env, tmp_path):
    import shutil

    shutil.rmtree(tmp_path / "factorio" / "data" / "quality")
    env["portal"].add("quality-mod", "1.0.0", dependencies=["quality"])
    result = mod_service.install_from_portal("quality-mod")
    assert [item["name"] for item in result["installed"]] == ["quality-mod"]
    assert any("does not include" in warning for warning in result["warnings"])


def test_unsatisfiable_constraint_warns_without_failing(env):
    env["portal"].add("flib", "0.16.0")
    env["portal"].add("RateCalculator", "3.3.8", dependencies=["flib >= 0.17.0"])
    result = mod_service.install_from_portal("RateCalculator")
    assert [item["name"] for item in result["installed"]] == ["RateCalculator", "flib"]
    assert any("flib >= 0.17.0" in warning and "0.16.0" in warning for warning in result["warnings"])


def test_missing_dependency_on_portal_warns(env):
    env["portal"].add("RateCalculator", "3.3.8", dependencies=["ghost-lib"])
    result = mod_service.install_from_portal("RateCalculator")
    assert [item["name"] for item in result["installed"]] == ["RateCalculator"]
    assert any("ghost-lib" in warning for warning in result["warnings"])


def test_reinstall_never_downgrades(env):
    _install_local(env, "fancy", "2.0.0")
    env["portal"].add("fancy", "1.5.0")
    result = mod_service.install_from_portal("fancy")
    assert result["status"] == "already_installed"
    assert [path.name for path in env["mods"].glob("fancy*.zip")] == ["fancy_2.0.0.zip"]

    # An explicit version is honoured, even when older.
    result = mod_service.install_from_portal("fancy", version="1.5.0")
    assert result["installed"][0]["version"] == "1.5.0"


def test_transitive_dependencies(env):
    _install_local(env, "lib-c", "1.0.0")
    env["portal"].add("lib-c", "1.0.0")
    env["portal"].add("lib-c", "2.0.0")
    env["portal"].add("lib-b", "1.0.0", dependencies=["lib-c >= 2.0"])
    env["portal"].add("mod-a", "1.0.0", dependencies=["lib-b"])
    result = mod_service.install_from_portal("mod-a")
    assert [(item["name"], item["version"]) for item in result["installed"]] == [
        ("mod-a", "1.0.0"),
        ("lib-b", "1.0.0"),
        ("lib-c", "2.0.0"),
    ]


def test_upload_resolves_dependencies_with_account(env):
    _install_local(env, "flib", "0.17.0", enabled=False)
    env["portal"].add("helper-lib", "1.0.0")
    result = mod_service.install_uploaded(
        Upload(mod_zip_bytes("my-mod", "0.1.0", ["base >= 2.0", "flib >= 0.17", "helper-lib", "? optional"]))
    )
    assert [item["name"] for item in result["installed"]] == ["my-mod", "helper-lib"]
    assert result["enabled"] == ["flib"]
    assert result["warnings"] == []


def test_upload_without_account_warns_but_enables(env):
    _install_local(env, "flib", "0.17.0", enabled=False)
    env["account"]["factorio_service_token"] = ""
    result = mod_service.install_uploaded(Upload(mod_zip_bytes("my-mod", "0.1.0", ["flib", "helper-lib >= 1.0"])))
    assert [item["name"] for item in result["installed"]] == ["my-mod"]
    assert result["enabled"] == ["flib"]
    assert len(result["warnings"]) == 1 and "helper-lib >= 1.0" in result["warnings"][0]
    assert env["portal"].downloads == []


def test_incompatible_enabled_mod_warns(env):
    _install_local(env, "evil-mod", "1.0.0")
    env["portal"].add("fancy", "1.0.0", dependencies=["! evil-mod"])
    result = mod_service.install_from_portal("fancy")
    assert any("incompatible with enabled mod evil-mod" in warning for warning in result["warnings"])


@pytest.mark.parametrize(
    "version, op, required, expected",
    [
        ("0.17.0", ">=", "0.17.0", True),
        ("0.17.1", ">=", "0.17", True),
        ("0.16.9", ">=", "0.17.0", False),
        ("1.0.0", ">", "1.0", False),
        ("1.0.1", ">", "1.0", True),
        ("2.0.0", "=", "2.0", True),
        ("2.0.1", "<=", "2.0.0", False),
        ("1.9.9", "<", "2", True),
        ("0.0.1", None, None, True),
    ],
)
def test_satisfies(version, op, required, expected):
    assert mod_service._satisfies(version, op, required) is expected
