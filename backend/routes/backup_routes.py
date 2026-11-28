from __future__ import annotations

import logging

from flask import Blueprint, jsonify, request, send_file

from backend.services import backup_service
from backend.services.backup_service import (
    INTERVAL_HOURS_RANGE,
    KEEP_RANGE,
    BackupError,
    BackupNotFoundError,
)
from backend.services.settings_service import save_app_settings

logger = logging.getLogger("fsm.routes.backups")

backup_bp = Blueprint("backups", __name__)


def _error(exc: Exception, status: int):
    return jsonify({"error": str(exc)}), status


@backup_bp.route("/api/backups", methods=["GET"])
def list_backups():
    return jsonify({"backups": backup_service.list_backups(), "schedule": backup_service.get_schedule()})


@backup_bp.route("/api/backups", methods=["POST"])
def create_backup():
    data = request.get_json(silent=True) or {}
    save_name = data.get("save_name") or None
    if save_name is not None and not isinstance(save_name, str):
        return jsonify({"error": "save_name must be a string"}), 400
    try:
        return jsonify(backup_service.create_backup(save_name=save_name, kind="manual")), 201
    except BackupError as exc:
        return _error(exc, 400)
    except Exception as exc:
        logger.exception("Backup failed")
        return _error(exc, 500)


@backup_bp.route("/api/backups/<backup_id>/restore", methods=["POST"])
def restore_backup(backup_id: str):
    try:
        return jsonify(backup_service.restore_backup(backup_id))
    except BackupNotFoundError as exc:
        return _error(exc, 404)
    except BackupError as exc:
        return _error(exc, 400)
    except Exception as exc:
        logger.exception("Restore failed")
        return _error(exc, 500)


@backup_bp.route("/api/backups/<backup_id>", methods=["DELETE"])
def delete_backup(backup_id: str):
    try:
        return jsonify(backup_service.delete_backup(backup_id))
    except BackupNotFoundError as exc:
        return _error(exc, 404)


@backup_bp.route("/api/backups/<backup_id>/download", methods=["GET"])
def download_backup(backup_id: str):
    try:
        path = backup_service.get_backup_file(backup_id)
    except BackupNotFoundError as exc:
        return _error(exc, 404)
    return send_file(path, as_attachment=True, download_name=path.name)


@backup_bp.route("/api/backups/schedule", methods=["GET"])
def get_schedule():
    return jsonify(backup_service.get_schedule())


@backup_bp.route("/api/backups/schedule", methods=["POST"])
def set_schedule():
    data = request.get_json(silent=True) or {}
    values: dict[str, str] = {}
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            return jsonify({"error": "enabled must be a boolean"}), 400
        values["backup_schedule_enabled"] = "true" if data["enabled"] else "false"
    for key, setting, (low, high) in (
        ("interval_hours", "backup_interval_hours", INTERVAL_HOURS_RANGE),
        ("keep", "backup_keep", KEEP_RANGE),
    ):
        if key not in data:
            continue
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, int):
            return jsonify({"error": f"{key} must be an integer"}), 400
        if not low <= value <= high:
            return jsonify({"error": f"{key} must be between {low} and {high}"}), 400
        values[setting] = str(value)
    if values:
        save_app_settings(values)
    return jsonify(backup_service.get_schedule())


def register_backup_routes(app):
    app.register_blueprint(backup_bp)
