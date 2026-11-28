"""Every translation key the templates and the newer JS modules use exists in all four locales."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parent.parent.parent / "frontend"
LOCALES = ("en", "pt_BR", "es", "zh_CN")
# Modules whose t('...') calls are all literal keys.
JS_MODULES = ("backups.js", "server_lifecycle.js", "mods.js", "mods_browse.js", "factorio_update.js")


def _used_keys() -> set[str]:
    index = (FRONTEND / "templates" / "index.html").read_text(encoding="utf-8")
    keys = set(re.findall(r'data-i18n(?:-placeholder|-title)?="([^"{}]+)"', index))
    login = (FRONTEND / "templates" / "login.html").read_text(encoding="utf-8")
    keys |= set(re.findall(r"t\.get\('([^']+)'", login))
    for name in JS_MODULES:
        source = (FRONTEND / "static" / "js" / name).read_text(encoding="utf-8")
        keys |= set(re.findall(r"\bt\('([a-z_.]+)'\)", source))
    # mods.js builds the built-in content labels from the mod name.
    keys |= {f"mods.builtin.{name}" for name in ("base", "elevated-rails", "quality", "space-age")}
    # mods_browse.js labels dependencies by kind.
    keys |= {f"mods.dependency.{kind}" for kind in ("required", "optional", "incompatible")}
    # factorio_update.js builds stage labels; dashboard.js translates known pending keys.
    keys |= {f"update.stage.{stage}" for stage in ("backup", "download", "extract", "install", "start", "done")}
    keys |= {f"runtime.pending.{key}" for key in ("server_settings", "whitelist", "factorio_services", "mods")}
    keys |= {f"backups.kind.{kind}" for kind in ("manual", "scheduled", "pre_restore", "pre_update")}
    keys |= {"status.state.updating", "runtime.no_pending", "runtime.applies_on_start", "runtime.confirm_restart",
             "runtime.restart_failed"}
    return keys


@pytest.mark.parametrize("locale", LOCALES)
def test_all_used_keys_are_translated(locale):
    data = json.loads((FRONTEND / "i18n" / f"{locale}.json").read_text(encoding="utf-8-sig"))
    missing = sorted(_used_keys() - set(data))
    assert not missing, f"{locale}.json is missing {missing}"


def test_backup_and_supervision_modules_are_wired():
    index = (FRONTEND / "templates" / "index.html").read_text(encoding="utf-8")
    assert 'id="backups-card"' in index
    for card in ("server-lifecycle-card", "backup-schedule-card"):
        match = re.search(rf'<section class="([^"]+)" id="{card}"', index)
        assert match and "settings-module-card" in match.group(1), card
    for script in ("server_lifecycle.js", "backups.js", "mods.js", "mods_browse.js"):
        assert f"js/{script}" in index
    assert index.index("js/backups.js") < index.index("js/app.js")


def test_mods_is_its_own_tab():
    index = (FRONTEND / "templates" / "index.html").read_text(encoding="utf-8")
    assert 'data-tab="mods"' in index
    mods_panel = index[index.index('id="mods-panel"'):]
    mods_panel = mods_panel[: mods_panel.index('<div class="tab-panel"')]
    for element in ('id="mods-card"', 'id="mods-browse-card"', 'data-sort="downloads"', 'data-sort="trending"',
                    'data-sort="newest"', 'data-sort="updated"'):
        assert element in mods_panel, element
    settings_panel = index[index.index('id="server-settings-panel"'):]
    settings_panel = settings_panel[: settings_panel.index('<div class="tab-panel"')]
    assert "mods-card" not in settings_panel
    assert index.index("js/mods_browse.js") < index.index("js/app.js")
    assert "css/mods.css" in index


def _css_block(css: str, selector: str) -> str:
    """Every rule body for ``selector`` joined, as the cascade merges them."""
    bodies = [match.group(1) for match in re.finditer(rf"(?m)^{re.escape(selector)} \{{([^}}]*)\}}", css)]
    assert bodies, selector
    return "\n".join(bodies)


def test_mod_portal_card_scrolls_inside():
    # The tab panel has a fixed height with overflow hidden: without these rules the
    # end of the Mod Portal list and the pager were cut off.
    css = (FRONTEND / "static" / "css" / "mods.css").read_text(encoding="utf-8")
    layout = _css_block(css, ".mods-layout")
    assert "overflow-y: auto" in layout and "min-height: 0" in layout
    card = _css_block(css, ".mods-browse-card")
    assert "min-height: 0" in card and "overflow: hidden" in card
    body = _css_block(css, ".mods-browse-body")
    assert "grid-template-rows: minmax(0, 1fr)" in body and "min-height: 0" in body
    for selector in (".mods-browse-list", ".mods-browse-details"):
        block = _css_block(css, selector)
        assert "overflow-y: auto" in block and "min-height: 0" in block, selector
