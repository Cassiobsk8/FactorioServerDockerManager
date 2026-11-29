"""Every URL the frontend fetches must exist in the backend.

A typo here fails silently in the browser (the Dashboard autosave fields read
``/api/server-settings``, which never existed, and showed defaults for months).
"""
import re
from pathlib import Path

from werkzeug.exceptions import MethodNotAllowed, NotFound
from werkzeug.routing import RequestRedirect

from backend.app import create_app

JS_DIR = Path(__file__).resolve().parents[2] / "frontend" / "static" / "js"
FETCH_PATTERN = re.compile(r"""fetch\(\s*(['`])(/[^'`]*)\1""")
# URLs built from a variable that is not a path parameter: the values the code uses.
DYNAMIC = {
    "/api/rcon/${action}": ["/api/rcon/save", "/api/rcon/broadcast"],
}


def _fetched_urls():
    for path in sorted(JS_DIR.rglob("*.js")):
        for match in FETCH_PATTERN.finditer(path.read_text(encoding="utf-8")):
            yield path.relative_to(JS_DIR), match.group(2)


def _exists(adapter, url):
    try:
        adapter.match(url, method="GET")
    except (MethodNotAllowed, RequestRedirect):
        return True  # the route exists, for another method
    except NotFound:
        return False
    return True


def test_frontend_fetches_only_existing_routes():
    adapter = create_app().url_map.bind("localhost")
    urls = list(_fetched_urls())
    assert len(urls) > 30  # the pattern still finds the calls

    missing = []
    for source, raw in urls:
        candidates = DYNAMIC.get(raw) or [re.sub(r"\$\{[^}]*\}", "x", raw)]
        for url in candidates:
            if not _exists(adapter, url.split("?")[0]):
                missing.append(f"{source}: {raw}")
    assert missing == []
