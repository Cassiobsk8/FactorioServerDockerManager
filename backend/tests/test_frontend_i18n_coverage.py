"""Every translation key the templates and the newer JS modules use exists in all four locales."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parent.parent.parent / "frontend"
LOCALES = ("en", "pt_BR", "es", "zh_CN")
# Modules whose t('...') calls are all literal keys.
JS_MODULES = ("backups.js", "server_lifecycle.js")


def _used_keys() -> set[str]:
    index = (FRONTEND / "templates" / "index.html").read_text(encoding="utf-8")
    keys = set(re.findall(r'data-i18n(?:-placeholder)?="([^"{}]+)"', index))
    login = (FRONTEND / "templates" / "login.html").read_text(encoding="utf-8")
    keys |= set(re.findall(r"t\.get\('([^']+)'", login))
    for name in JS_MODULES:
        source = (FRONTEND / "static" / "js" / name).read_text(encoding="utf-8")
        keys |= set(re.findall(r"\bt\('([a-z_.]+)'\)", source))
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
    for script in ("server_lifecycle.js", "backups.js"):
        assert f"js/{script}" in index
    assert index.index("js/backups.js") < index.index("js/app.js")
