# Factorio Server Manager

Run a **Factorio dedicated server** in one container and manage it from the browser: installing, updating, worlds, saves, backups, mods, RCON and every `server-settings.json` option. It is made for home servers such as **ZimaOS** and CasaOS, and runs anywhere Docker does.

**Version 4.0.0 "Production Ready"** · [Changelog](CHANGELOG.md) · [Roadmap](docs/ROADMAP.md)

![Dashboard](docs/screenshots/dashboard.png)

## Features

- **Install and update Factorio with one click.** The manager downloads the official headless server. When factorio.com has a newer stable version, the Dashboard offers it. The update order:
  1. back up the active save;
  2. download and check the new version while the server keeps running;
  3. swap the game files, with rollback if the swap fails;
  4. start the server again.
- **Reliable server process.**
  - **Graceful stop:** the game is saved over RCON and stopped cleanly, including on `docker stop`.
  - **Crash detection:** crashes are recorded in a crash log.
  - **Supervision (optional):** auto-start with the container, and auto-restart after a crash.
  - **Restart Required notice:** a badge lists the settings that apply on the next restart and offers a "Restart now" button.
- **World Builder.** Create maps with seed, preset, resources, terrain, enemies and advanced settings. Previews are rendered by the real Factorio binary.
- **Saves and backups.** Upload, download, rename and choose the active save. Backups (save plus server config) can be manual or scheduled, with retention. A restore takes a safety backup first.
- **Mods.**
  - Browse the Mod Portal: most downloaded, trending, newest, recently updated, and search.
  - Install with a SHA-1 check. Required dependencies are installed, updated or enabled automatically.
  - Upload your own `.zip` mods.
  - Turn Space Age, Quality and Elevated Rails on or off.
- **RCON console.** Run commands, use quick actions, broadcast messages and see who is online.
- **Server Settings.** Every `server-settings.json` option with descriptions, admin/whitelist/ban lists, network options and the Factorio account used for the public server list and Mod Portal downloads.
- **Secure by default in the container.** The container runs as a non-root user (`PUID`/`PGID`). A web login is optional (`FSM_ADMIN_PASSWORD`) and is rate-limited.
- **Four languages:** English, Português (Brasil), Español and 简体中文.

| World Builder | Mods |
| --- | --- |
| ![World Builder](docs/screenshots/world-builder.png) | ![Mods](docs/screenshots/mods.png) |
| **Saves and backups** | **RCON console** |
| ![Saves](docs/screenshots/saves.png) | ![Console](docs/screenshots/console.png) |

## Install on ZimaOS / CasaOS

1. Open **App Store**, then **+** (top right), then **Install a customized app**, and choose **Import**.
2. Paste the contents of [`zimaos/docker-compose.yml`](zimaos/docker-compose.yml) and submit.
3. Set **FSM_ADMIN_PASSWORD** in the app's environment settings. Without it, anyone who can reach the web UI controls the server.
4. Install the app and open it (port 5000).
5. Click **Install** on the Dashboard. The manager downloads the Factorio headless server.
6. Create a world in the **World Builder**, or upload a save in **Saves**.
7. Press **Start** on the Dashboard.

The data stays in `/DATA/AppData/factorio-server-manager/` (`data`, `logs`, `factorio`), so uninstalling and reinstalling the app keeps your worlds.

Players connect to `<your-ip>:34197`. To play over the internet, forward **34197/UDP** on your router. To show up in the in-game server browser, set your Factorio username and token in **Server Settings → Factorio Account** and turn on **Public**.

> The Factorio headless server exists only for **x86_64 (amd64)**. ARM devices such as the Raspberry Pi are not supported.

## Install with Docker Compose

```bash
git clone https://github.com/Cassiobsk8/FactorioServerDockerManager.git
cd FactorioServerDockerManager
# Optional but recommended: uncomment FSM_ADMIN_PASSWORD in docker-compose.yml
docker compose up -d --build
```

Open http://localhost:5000. To use the published image instead of building it, replace `build:` with `image: ghcr.io/cassiobsk8/factorio-server-manager:latest`.

### Ports

| Port | Purpose |
| --- | --- |
| `5000/tcp` | Web UI |
| `34197/udp` | Factorio game traffic, for players |
| `27015/tcp` | RCON. The manager uses it inside the container. `docker-compose.yml` publishes it for external RCON tools: keep it on the local network, or remove it. |

### Volumes

| Path | Contents |
| --- | --- |
| `/app/data` | Saves, backups, app settings, Mod Portal and download cache |
| `/app/logs` | Install, server, crash and runtime logs |
| `/app/factorio` | The Factorio installation, its `config/` (server settings, admin/white/ban lists) and `mods/` |

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `FSM_ADMIN_PASSWORD` | _(unset)_ | When set, the web UI requires a login. Without it the UI is open to anyone who can reach port 5000, and the Dashboard shows a warning. |
| `FSM_ADMIN_USER` | `admin` | Login user name. |
| `FSM_SECRET_KEY` | _(generated)_ | Session signing key. If unset, one is generated in `data/secret_key` when login is enabled. |
| `PUID` / `PGID` | `845` | Owner of the volumes. At start the container fixes their ownership, then runs the manager and Factorio as this user, never as root. |
| `FSM_PORT` / `FSM_HOST` | `5000` / `0.0.0.0` | Web UI address. |
| `TZ` | `UTC` | Time zone for logs and scheduled backups. |
| `FACTORIO_SERVER_ARCHIVE` | _(unset)_ | Install from a local archive inside the container instead of downloading. |
| `FACTORIO_SERVER_ARCHIVE_URL` | stable headless linux64 | Download URL used by **Install**. |
| `FLASK_DEBUG` | _(unset)_ | `1` runs Flask's development server with the debugger. Development only: the debugger can run arbitrary code. |

The manager is served by waitress in a single process. On `docker stop` it saves the game over RCON, stops Factorio cleanly and then exits. Keep `stop_grace_period: 60s` (already set in both compose files) so this has time to finish.

## Using it

- **Server supervision:** turn on auto-start and auto-restart after a crash (at most 3 restarts in 10 minutes) in **Server Settings → Advanced → Server supervision**. The same place sets how long a stop waits before it forces Factorio down.
- **Scheduled backups:** set them in **Server Settings → Advanced**. Manual backups, downloads and restores are in **Saves**.
- **Mod Portal downloads** need your Factorio username and token from [factorio.com/profile](https://factorio.com/profile), entered in **Server Settings → Factorio Account**. Mods load only when the server starts: changes made while it runs show the "Restart Required" badge.
- **Factorio updates** keep everything you configured. Updating to a new major version (for example 2.0 → 2.1) asks for confirmation first, because mods built for the old version may not load.

## Development

```bash
python -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
FLASK_DEBUG=1 .venv/bin/python backend/app.py   # http://localhost:5000, auto-reload
.venv/bin/python -m pytest                      # full test suite
```

Factorio itself starts only on Linux: on other systems the UI and the tests work, but starting the server fails with a clear error.

- **Backend:** Flask, in `backend/`, with thin routes in `routes/` and the logic in `services/`.
- **Frontend:** a single page in `frontend/templates/index.html`, with plain JavaScript and CSS in `frontend/static/` and translations in `frontend/i18n/`.
- **Docs:** [architecture](docs/ARCHITECTURE.md), [Factorio compliance audit](docs/FACTORIO_COMPLIANCE.md), [World Builder design](docs/WORLD_BUILDER_ARCHITECTURE.md), [versioning](docs/VERSIONING.md).

Pushing a `v*` tag runs the tests and publishes the image to `ghcr.io/cassiobsk8/factorio-server-manager` (`.github/workflows/docker-publish.yml`).

## Statistics

- Version: 4.0.0 (Production Ready)
- Automated tests: 699 (19 of them run the real Factorio binary and need `FSM_FACTORIO_INTEGRATION=1`)
- Backend: 23 services, 11 route modules
- Frontend: 21 JavaScript files, 12 CSS files, 562 strings in 4 languages

---

Factorio is a trademark of Wube Software. This project is not affiliated with Wube Software.
