"""Read frontend assets the way the browser loads them (order taken from index.html)."""
from __future__ import annotations

import re
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
TEMPLATE_PATH = FRONTEND_DIR / "templates" / "index.html"
STATIC_DIR = FRONTEND_DIR / "static"


def read_template() -> str:
    return TEMPLATE_PATH.read_text(encoding="utf-8")


def static_files(prefix: str, suffix: str) -> list[Path]:
    """Static files referenced by index.html, in load (cascade/script) order."""
    names = re.findall(r"filename='([^']+)'", read_template())
    return [STATIC_DIR / n for n in names if n.startswith(prefix) and n.endswith(suffix)]


def read_css() -> str:
    return "".join(f.read_text(encoding="utf-8") for f in static_files("css/", ".css"))


def read_world_builder_js() -> str:
    return "".join(f.read_text(encoding="utf-8") for f in static_files("js/world_builder/", ".js"))
