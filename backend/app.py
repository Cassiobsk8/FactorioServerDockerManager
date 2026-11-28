import sys
import logging
from pathlib import Path

from flask import Flask

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

root_logger = logging.getLogger()
if not root_logger.handlers:
    root_logger.setLevel(logging.INFO)
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root_logger.addHandler(ch)

logging.getLogger("werkzeug").setLevel(logging.WARNING)

from backend.routes.auth_routes import register_auth_routes
from backend.routes.server_routes import register_server_routes
from backend.routes.save_routes import register_save_routes
from backend.routes.backup_routes import register_backup_routes
from backend.routes.mod_routes import register_mod_routes
from backend.routes.update_routes import register_update_routes
from backend.routes.api_routes import register_api_routes
from backend.routes.rcon_routes import register_rcon_routes
from backend.routes.access_control_routes import register_access_control_routes
from backend.routes.world_builder_routes import register_world_builder_routes
from backend.routes.world_builder_config_routes import register_world_builder_config_routes
from backend.version import APP_VERSION
from backend.services.log_manager import get_log_manager


def create_app():
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "frontend" / "templates"),
        static_folder=str(BASE_DIR / "frontend" / "static"),
    )
    # Saves and mods of a mid-game world are often far above 16 MB. Werkzeug spools
    # large uploads to disk, so this bounds disk use, not memory.
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024

    register_auth_routes(app)
    register_server_routes(app)
    register_save_routes(app)
    register_backup_routes(app)
    register_mod_routes(app)
    register_update_routes(app)
    register_api_routes(app)
    register_rcon_routes(app)
    register_access_control_routes(app)
    register_world_builder_routes(app)
    register_world_builder_config_routes(app)

    get_log_manager().migrate_existing_installation()

    return app


app = create_app()


def _install_shutdown_handlers() -> None:
    """On SIGTERM (``docker stop``) save and stop Factorio before the manager exits.

    Otherwise the container runtime kills Factorio with the manager and the last
    minutes since the autosave are lost.
    """
    import signal

    def _shutdown(signum, _frame):
        from backend.services.factorio_service import FactorioService

        logging.getLogger("fsm").info("Signal %s received: stopping Factorio before exit", signum)
        try:
            FactorioService().stop_server()
        except Exception:
            logging.getLogger("fsm").exception("Failed to stop Factorio during shutdown")
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)


def main() -> None:
    import os

    from backend.services.supervisor_service import start_supervisor

    host = os.getenv("FSM_HOST", "0.0.0.0")
    port = int(os.getenv("FSM_PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "").strip().lower() in {"1", "true", "yes"}

    if debug:
        # The Werkzeug debugger executes arbitrary code: never on by default. The
        # supervisor runs only in the reloader child, so it is not started twice.
        if os.environ.get("WERKZEUG_RUN_MAIN") == "true":
            start_supervisor()
        app.run(host=host, port=port, debug=True)
        return

    from waitress import serve

    _install_shutdown_handlers()
    start_supervisor()
    # One process on purpose: the RCON client, runtime session and supervisor are
    # in-process singletons. Threads handle concurrent requests.
    serve(app, host=host, port=port, threads=int(os.getenv("FSM_THREADS", "8")))


if __name__ == "__main__":
    main()
