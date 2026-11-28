from __future__ import annotations

import logging

from flask import Blueprint, jsonify, request

from backend.services import factorio_update_service
from backend.services.factorio_update_service import UpdateError

logger = logging.getLogger("fsm.routes.update")

update_bp = Blueprint("factorio_update", __name__)


@update_bp.route("/api/factorio/update", methods=["GET"])
def update_info():
    force = request.args.get("refresh") in {"1", "true"}
    return jsonify(factorio_update_service.get_update_info(force=force))


@update_bp.route("/api/factorio/update", methods=["POST"])
def start_update():
    data = request.get_json(silent=True) or {}
    version = data.get("version") or None
    if version is not None and not isinstance(version, str):
        return jsonify({"error": "version must be a string"}), 400
    try:
        return jsonify(factorio_update_service.start_update(version)), 202
    except UpdateError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        logger.exception("Could not start the Factorio update")
        return jsonify({"error": str(exc)}), 500


@update_bp.route("/api/factorio/update/progress", methods=["GET"])
def update_progress():
    return jsonify(factorio_update_service.get_progress())


def register_update_routes(app):
    app.register_blueprint(update_bp)
