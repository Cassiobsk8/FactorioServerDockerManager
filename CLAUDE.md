# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Flask web UI that installs, runs and monitors a **Factorio headless server running inside the same container** as the manager (it targets ZimaOS). Despite the repo name, the manager does not drive Docker: Factorio is started as a child process (`subprocess.Popen`, with its PID in `backend/server.pid`), and the server only runs on Linux (`is_platform_supported()`).

## Commands

```bash
uv pip install --python .venv/bin/python -r backend/requirements-dev.txt  # runtime deps + pytest; system python has no ensurepip, use uv
FLASK_DEBUG=1 .venv/bin/python backend/app.py      # dev server on http://localhost:5000 (debugger + reload); without it: waitress
.venv/bin/python -m pytest                         # full suite (pytest.ini: testpaths=backend/tests, -q)
.venv/bin/python -m pytest backend/tests/test_rcon.py           # single file
.venv/bin/python -m pytest backend/tests/test_rcon.py -k auth   # single test or pattern
docker compose up --build                 # container: 5000 web, 34197/udp game, 27015 RCON
```

Run from the repo root (tests import `backend.*`). There is no linter or formatter config. `pytest.ini` restricts collection to `test_*.py`, so `backend/tests/manual_rcon_test.py` (a manual script) is excluded.

Test helpers live next to the tests and are imported as plain modules (`backend/tests/` has no `__init__.py`): `rcon_fakes.py` (`pack`, `FakeSocket`, `auth_ok_socket`, `cmd_response_socket`) and `frontend_assets.py` (`read_css()`, `read_world_builder_js()`, which concatenate the split files in the order `index.html` loads them). `conftest.py` provides the opt-in `rcon_reset` fixture (`pytestmark = pytest.mark.usefixtures("rcon_reset")`).

`test_frontend_routes.py` checks that every `fetch('/...')` URL in the JS exists as a Flask route. The suite is expected to be fully green; no test may touch the real `data/` (patch the paths into `tmp_path`).

## Architecture

**Backend (`backend/`)**
- `app.py` → `create_app()` registers one `register_*_routes(app)` per module in `routes/` (Flask Blueprints). Routes are thin, and the logic lives in `services/`. `main()` (only when run as a script) serves with waitress in **one process** (the RCON client, runtime session and supervisor are in-process singletons), installs the SIGTERM handler that stops Factorio, and starts `supervisor_service` (auto-start, auto-restart on crash). `create_app()` never starts threads, so tests can import the app safely.
- Auth (`auth_service.py`, `routes/auth_routes.py`) is a `before_request` guard that is on only when `FSM_ADMIN_PASSWORD` is set. Unauthenticated requests get 401 `{"error": "authentication_required"}` (the page `/` redirects to `/login`). Public endpoints are listed in `PUBLIC_ENDPOINTS`. `utils.js` wraps `fetch` to send the browser to `/login` on that 401.
- `config.py` holds every filesystem path (data/, logs/, factorio/, PID, settings files) plus `DEFAULT_APP_SETTINGS`. Services import these constants at module level, so **tests isolate state with `monkeypatch.setattr(<service_module>, "SAVE_DIR", tmp_path / ...)`** and similar, patching the name inside the service module that uses it.
- `docker_manager.py` is a legacy facade that re-exports `factorio_service` functions (`ServerManager = FactorioService`). New code should import from `services/` directly.
- Key services:
  - `factorio_service.py`: install (download or extract the archive, normalize the layout), start/stop/restart, PID tracking, `server-settings.json` load/save (created from `backend/data/server-settings.example.json`; autosave is always enforced). Status is `not_installed`/`stopped`/`running`/`crashed`: `_is_process_running()` treats zombies and PIDs that are not the `factorio` binary as dead, and a PID file whose process vanished is recorded as a crash (`_last_exit`, `logs/crash.log`). `stop_server()` saves over RCON, sends SIGTERM, waits `stop_timeout` and only then SIGKILLs. Tests that start processes must patch `PID_PATH`, `_process` and `_last_exit`.
  - `startup_builder.py` (`RuntimeStartupBuilder`): builds the Factorio CLI args (`--start-server`, ports, RCON, admin/ban/white lists, server-id). `startup_validation_service.py` checks them before start.
  - `rcon_service.py`: a Source RCON client implemented directly over sockets, used as a module-level singleton through `get_rcon_service()` and `reset_rcon_service()`. Tests reset it in an autouse fixture.
  - `settings_service.py`: app preferences in `data/settings.json` (language, RCON, ports, Factorio account token).
  - `runtime_state_service.py` / `runtime_session.py`: track settings changed while the server runs ("Restart Required" badge), stored in `data/runtime_state.json`.
  - `log_manager.py`: install, server, crash and runtime logs in `logs/`.
  - `mod_service.py`: mods in `<install>/mods` plus `mod-list.json`. Built-in content (`base`, `elevated-rails`, `quality`, `space-age`) can be toggled but not removed. Mod Portal installs use the Factorio account (`service-username`/`service-token`), check SHA-1 and install required dependencies. Downloads and uploads are staged in `<install>/.mod-staging`, never inside `mods/`. `_resolve_dependencies()` makes each required dependency present, at least the required version (`_satisfies`) and enabled (built-ins included), for portal installs and uploads alike; problems become `warnings`, never a failed install. Changes mark `mods` pending while the server runs. Tests patch `INSTALL_DIR`, `_http_get_json`, `_http_download` and `_mark_changed` inside `mod_service`.
  - `mod_portal_service.py`: Mod Portal browsing. The portal API ignores `sort=downloads_count|score` and has no text search, so the whole catalogue for the installed `major.minor` (`/api/mods?page_size=max&version=`) is cached in memory and `data/cache/` for 6 h and sorted/searched locally; only "newest" asks the portal (`sort=created_at`). The portal has no ratings: "trending" is its `score`. `mod_service.resolve_portal_name()` maps a typed title ("Rate Calculator") to the internal name (`RateCalculator`) through this catalogue. Tests patch `CACHE_DIR`, call `reset_cache()` and fake `mod_service._http_get_json`.
  - `factorio_update_service.py`: compares the installed version with `factorio.com/api/latest-releases` and updates in a background thread (`get_progress()`): `pre_update` backup, download and extract into `<install>/.fsm-update`, check the new binary's `--version`, then stop, swap only what the archive ships (`bin/`, `data/`, `config-path.cfg`; `PRESERVED` names are never touched) with rollback, and start again. `factorio_service.set_maintenance("updating")` makes `get_status()` report `updating` and blocks other starts during the swap. Downloads must go to a writable volume (`data/cache`, the install folder), never the project root: the image runs as an unprivileged user and `/app` belongs to root.
  - `backup_service.py`: one zip per backup in `data/backups/` (`manifest.json`, `save/<name>.zip`, `config/*.json`). Restore stops a running server, takes a `pre_restore` backup, writes exactly the config files listed in the manifest (removing the others, so the whitelist state comes back) and restarts. Backup ids are validated against `_ID_PATTERN`. Scheduled backups run from the supervisor loop. Tests patch `BACKUPS_DIR` and the four config paths inside `backup_service`.
  - World Builder: `world_builder_service.py` runs the real Factorio binary (`--generate-map-preview`, `--create=`) in temp dirs, deep-merging user config over the official map-gen and map-settings defaults. Previews are cached by config hash. `world_builder_schema/schema.py` is the field schema, and `world_builder_config_engine.py` turns it into form definitions for the frontend. Previews are always rendered by Factorio, never by the browser.

**Frontend (`frontend/`)**
- A single Jinja page, `templates/index.html`, with tabs (Dashboard, Saves, World Builder, Mods, Console, Server Settings, About), plus plain JS files loaded in order as globals (no bundler or modules). Load order matters: `utils.js` → `core/app_state.js` (`AppState.bootstrap()` prefetches API data through `BootstrapCache`) → `i18n.js` → feature modules → `app.js`.
- The World Builder JS is split into `js/world_builder/` (`state` → `api` → `components` → `render` → `controls` → `init`). Top-level functions and `const`/`let` are shared globals across these files, and only `init.js` starts things (`initWorldBuilder` on DOMContentLoaded).
- CSS is one cascade split by area into `static/css/` (`base`, `dashboard`, `components`, `settings`, `shared`, `saves`, `badges`, `about`, `rcon`, `world_builder`) and loaded by `<link>` tags in that order. Add rules to the file for the area you're touching. A new CSS or JS file needs its own `<link>`/`<script>` in `index.html` at the right position, and the UI tests pick it up from there automatically.
- i18n: elements use `data-i18n="key"` and JS uses `t(key)`. **Any new UI string must be added to all four files** in `frontend/i18n/` (`en`, `pt_BR`, `es`, `zh_CN`).
- `docs/ARCHITECTURE.md` defines a **frozen** tab layout that says where features go (server operations → Dashboard, saves → Saves, RCON → Console, configuration → Server Settings, preferences → Sidebar). Modules in Server Settings must use the `.settings-module-card` component.

## Project conventions

- The version lives only in `backend/version.py` (`APP_VERSION`, `RELEASE_NAME`, `BUILD_DATE`). The release steps are in `docs/VERSIONING.md` (also update `CHANGELOG.md`, `docs/ROADMAP.md` and `README.md`). Pushing a `v*` tag publishes the image to GHCR (`.github/workflows/docker-publish.yml`); `zimaos/docker-compose.yml` is the ZimaOS/CasaOS app and pins that image version, so bump it with each release. README screenshots live in `docs/screenshots/` (keep server logs out of them: Factorio prints the host's public IP).
- Commit messages use Conventional Commits with Portuguese descriptions, e.g. `fix(rcon): melhorar robustez da conexão`.
- `docs/FACTORIO_COMPLIANCE.md` records known differences from official Factorio server behavior. Check it before changing startup, RCON or settings handling. The World Builder design and schema are in `docs/WORLD_BUILDER_ARCHITECTURE.md` (long, so read only the section you need) and `docs/WORLD_BUILDER_SCHEMA.md`.
- `data/` runtime files (`settings.json`, `runtime_state.json`, `config/`, `saves/`) are written by the app and gitignored. Don't commit them.
- Environment variables: `FACTORIO_SERVER_ARCHIVE` (local archive) and `FACTORIO_SERVER_ARCHIVE_URL` (defaults to the stable headless linux64 download).
