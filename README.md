# Factorio Server Docker Manager

This project aims to control and monitor a Factorio server installed and run inside the same container on ZimaOS.

## Current Version

**3.1.0**

**Release:** Production Hardening

**Status:** Stable

## Highlights

• Dashboard reorganizado

• Hero Card reformulado

• Botões contextuais

• RCON integrado ao Hero

• Save ativo integrado ao Hero

• Dashboard preparado para múltiplos servidores

• Melhorias de internacionalização

## Current scope (Level 1 MVP)

The project now includes a simple web interface for:

- Install the Factorio server inside the container
- Start server
- Stop server
- Restart server
- View logs
- Change server name
- Change server password
- Upload save files
- Download save files

## Installation sources

You can provide a local archive path or a direct URL for the Factorio server archive using the install form.

Environment variables supported:

- `FACTORIO_SERVER_ARCHIVE`: local archive path inside the container
- `FACTORIO_SERVER_ARCHIVE_URL`: download URL for the archive

## Container settings

| Variable | Default | Purpose |
| --- | --- | --- |
| `FSM_ADMIN_PASSWORD` | _(unset)_ | When set, the web UI requires a login. Without it the UI is open to anyone who can reach port 5000 (the Dashboard shows a warning). |
| `FSM_ADMIN_USER` | `admin` | Login user name. |
| `FSM_SECRET_KEY` | _(generated)_ | Session signing key. If unset, one is generated in `data/secret_key` when login is enabled. |
| `PUID` / `PGID` | `845` | Owner of the volumes. The container fixes their ownership at start and runs the manager and Factorio as this user, never as root. |
| `FSM_PORT` / `FSM_HOST` | `5000` / `0.0.0.0` | Web UI address. |
| `FLASK_DEBUG` | _(unset)_ | `1` runs Flask's development server with the debugger. Development only: the debugger can run arbitrary code. |

The manager is served by waitress in a single process. On `docker stop` it saves the game over RCON (when configured), stops Factorio cleanly and then exits. `docker-compose.yml` sets `stop_grace_period: 60s` for that.

Server Settings → Advanced → **Server supervision** turns on starting Factorio together with the manager and restarting it after a crash (up to 3 times in 10 minutes), and sets how long a stop waits before it forces the process down.

## Project structure

- backend/: Flask application and Docker integration
- frontend/: templates and static assets
- docker/: Dockerfile for containerization
- docs/: architecture, versioning, roadmap, Factorio compliance audit and World Builder design

## How to run locally

1. Install dependencies:
   ```bash
   pip install -r backend/requirements-dev.txt
   ```
2. Start the application (`FLASK_DEBUG=1` for auto-reload and the debugger):
   ```bash
   python backend/app.py
   ```
3. Open http://localhost:5000

## Automated tests

Run the test suite with:

```bash
pytest -q backend/tests
```

This coverage includes config persistence, save file handling, extraction normalization, and platform startup guards.

## Statistics

- Version: 2.6.1 (Frontend Polish Preview)
- Automated tests: 74
- JavaScript modules: 7
- CSS files: 1

## Notes for ZimaOS

Factorio runs inside the manager's own container; there is no separate `factorio` container to create. Publish 34197/udp for players and keep 27015/tcp (RCON) on the local network only. Set `FSM_ADMIN_PASSWORD` before exposing port 5000.
