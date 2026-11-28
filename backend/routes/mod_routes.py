from __future__ import annotations

import logging

from flask import Blueprint, jsonify, request

from backend.services import mod_portal_service, mod_service
from backend.services.mod_service import ModAccountError, ModError, ModNotFoundError

logger = logging.getLogger("fsm.routes.mods")

mod_bp = Blueprint("mods", __name__)


def _handle(callable_, *args, success_status=200, **kwargs):
    try:
        return jsonify(callable_(*args, **kwargs)), success_status
    except ModNotFoundError as exc:
        return jsonify({"error": str(exc)}), 404
    except ModAccountError as exc:
        return jsonify({"error": str(exc), "reason": "account"}), 400
    except ModError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        logger.exception("Mod operation failed")
        return jsonify({"error": str(exc)}), 500


@mod_bp.route("/api/mods", methods=["GET"])
def list_mods():
    return _handle(mod_service.list_mods)


@mod_bp.route("/api/mods/portal", methods=["GET"])
def browse_portal():
    return _handle(
        mod_portal_service.browse,
        request.args.get("sort", "downloads"),
        request.args.get("q", ""),
        request.args.get("page", 1),
        request.args.get("page_size", mod_portal_service.DEFAULT_PAGE_SIZE),
    )


@mod_bp.route("/api/mods/portal/refresh", methods=["POST"])
def refresh_portal():
    def _refresh():
        catalog = mod_portal_service.get_catalog(force=True)
        return {"mods": len(catalog["mods"]), "stale": catalog["stale"], "cached_at": catalog.get("fetched_at")}

    return _handle(_refresh)


@mod_bp.route("/api/mods/portal/<path:name>", methods=["GET"])
def portal_details(name: str):
    return _handle(mod_portal_service.get_details, name)


@mod_bp.route("/api/mods/install", methods=["POST"])
def install_mod():
    data = request.get_json(silent=True) or {}
    reference = data.get("name")
    version = data.get("version") or None
    if not isinstance(reference, str) or not reference.strip():
        return jsonify({"error": "name is required"}), 400
    if version is not None and not isinstance(version, str):
        return jsonify({"error": "version must be a string"}), 400
    return _handle(mod_service.install_from_portal, reference, version)


@mod_bp.route("/api/mods/upload", methods=["POST"])
def upload_mod():
    uploaded = request.files.get("mod_file")
    if uploaded is None or not uploaded.filename:
        return jsonify({"error": "mod_file is required"}), 400
    if not uploaded.filename.lower().endswith(".zip"):
        return jsonify({"error": "Mods must be .zip files"}), 400
    return _handle(mod_service.install_uploaded, uploaded, success_status=201)


@mod_bp.route("/api/mods/updates", methods=["GET"])
def check_updates():
    return _handle(lambda: {"updates": mod_service.check_updates()})


@mod_bp.route("/api/mods/<path:name>/enabled", methods=["POST"])
def set_enabled(name: str):
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("enabled"), bool):
        return jsonify({"error": "enabled must be a boolean"}), 400
    return _handle(mod_service.set_enabled, name, data["enabled"])


@mod_bp.route("/api/mods/<path:name>/update", methods=["POST"])
def update_mod(name: str):
    return _handle(mod_service.install_from_portal, name)


@mod_bp.route("/api/mods/<path:name>", methods=["DELETE"])
def remove_mod(name: str):
    return _handle(mod_service.remove_mod, name)


def register_mod_routes(app):
    app.register_blueprint(mod_bp)
