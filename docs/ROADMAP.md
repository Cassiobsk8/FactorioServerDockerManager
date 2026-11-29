# Roadmap

Path to 4.0 ("Production Ready"):

| Version | Focus | Status |
| --- | --- | --- |
| 3.1.0 | Production hardening: waitress, crash detection, graceful stop, auto-start/restart, optional login, non-root container | COMPLETED |
| 3.2.0 | Backups: manual and scheduled, retention, restore | COMPLETED |
| 3.3.0 | Mod Manager tab with Mod Portal browser (uses the Factorio account token, H6) | COMPLETED |
| 3.4.0 | Factorio updates from the UI, explicit "restart required" notice (H8) | COMPLETED |
| 4.0.0 | Release: README, docs, ZimaOS app packaging | COMPLETED |

Out of scope for 4.0: Multi-Server, standalone `map-settings.json` editor.

## After 4.0

- Multi-Server (several Factorio instances from one manager)
- Standalone `map-settings.json` editor outside the World Builder
- Submitting the app to the official ZimaOS/CasaOS app store

---

## Version 4.0

Status: Production Ready COMPLETED

Focus:

- ZimaOS/CasaOS app (`zimaos/docker-compose.yml`) and image publishing to GHCR
- README rewrite with real screenshots, install guides and configuration reference
- Fixes found while preparing the release: Dashboard autosave fields, number input styling, save list height, translated RAM/disk labels

---

## Version 3.4

Status: Factorio Updates COMPLETED

Focus:

- Update the Factorio headless server from the Dashboard, with backup, live progress, rollback and restart
- Explicit "Restart Required" popover with "Restart now" (H8)
- Fixed container installs (download location, missing config/)

---

## Version 3.3

Status: Mod Manager COMPLETED

Focus:

- New **Mods** tab: built-in content toggles, installed mods (enable/disable, remove, upload, updates)
- Mod Portal browser: most downloaded, trending, newest, recently updated, search, details
- Installs from the portal with SHA-1 check and required dependencies, using the Factorio account (H6)
- Installing by the title shown on the site resolves the internal mod name
- Upload limit raised to 1 GB

---

## Version 3.2

Status: Backups COMPLETED

Focus:

- Manual backups of the active save plus server config files (Saves tab), download, delete
- Restore with a `pre_restore` safety backup and automatic server restart
- Scheduled backups with retention (Server Settings > Advanced), run by the supervisor

---

## Version 3.1

Status: Production Hardening COMPLETED

Focus:

- Fully green test suite; tests no longer touch the real `data/` files
- `create_save` uses `INSTALL_DIR` and isolated write-data (H5)
- waitress instead of the Flask debug server; debugger only with `FLASK_DEBUG=1`
- Crash detection (`crashed` status, crash log), zombie and reused-PID handling
- Graceful stop: RCON save, SIGTERM, configurable timeout, SIGKILL fallback; same on `docker stop`
- Server supervision: auto-start with the manager, auto-restart on crash
- Optional login (`FSM_ADMIN_PASSWORD`)
- Container: non-root (`PUID`/`PGID`), tini, healthcheck

---

## Version 3.0

Status: World Builder V1 COMPLETED
Status: World Builder V1.2 COMPLETED
Status: World Builder V1.3.1 COMPLETED
Status: Hotfix HF-INSTALL-03 COMPLETED

Focus:

- World Builder V1
  - Create worlds with configurable parameters (World Name, Seed, Planet, Preset)
  - Generate previews using official Factorio binary (`--map-preview`)
  - Create save files (`--create`) with validation
  - Single-screen layout: 30% configuration / 70% preview
  - Explicit preview update (no auto-refresh)
  - Integrated as new SPA tab following existing Design System
- World Builder V1.2 - Seed Generator Refinement
  - Replaced "Random Seed" checkbox with "🎲 Generate" button
  - Seed is always editable; Generate button fills it with a random integer
  - `random_seed` inferred from UI (empty seed = random, filled seed = explicit)
  - No auto-preview on seed change
- World Builder V1.3.1 - Installation Validation
  - Automatic detection of real vs fake/placeholder Factorio binary
  - UI shows clear message when installation is incomplete
  - Preview and Create World disabled until real binary is present
- Hotfix HF-INSTALL-03 - Dev Environment Validation
  - Full installation validation: binary, data/, config/, --version
  - `install_server()` validates AFTER extraction and BEFORE marking complete
  - On failure: writes error to `install_progress.json` and aborts

---

## Version 2.8

Status: Architecture Frozen (Information Architecture Refactor complete)
Status: Access Control Module Frozen

Focus:

- Information Architecture Refactor (Dashboard / Saves / Console / Server Settings / About) - DONE
- Access Control (Admins, Whitelist, Banlist CRUD + UX Polish) - DONE
- Architecture stable for: World Manager, Multi-Server, Map Settings

Upcoming (post-freeze):

- World Manager
- Multi-Server
- Map Settings
- Mod Manager
- Mod Portal integration
- Backup improvements

---

## Version 2.7

Focus:

- Visual Map Generator
- World Preview
- Better World Creation

✅ Sprint 2.7.2e - Frontend Polish Preview COMPLETED

---

## Version 2.6

✅ COMPLETED

Frontend Foundation

---
