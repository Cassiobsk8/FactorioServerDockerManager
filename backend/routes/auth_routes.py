from __future__ import annotations

import json
import logging
from datetime import timedelta
from urllib.parse import urlparse

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

from backend.config import BASE_DIR
from backend.services import auth_service
from backend.services.settings_service import load_app_settings

logger = logging.getLogger("fsm.auth")

auth_bp = Blueprint("auth", __name__)

# Reachable without a session: the login flow itself, assets and the container healthcheck.
PUBLIC_ENDPOINTS = {"auth.login", "auth.logout", "static", "server.health"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
SUPPORTED_LANGS = {"en", "pt_BR", "es", "zh_CN"}


def _translations() -> dict:
    lang = load_app_settings().get("language", "en")
    if lang not in SUPPORTED_LANGS:
        lang = "en"
    try:
        return json.loads((BASE_DIR / "frontend" / "i18n" / f"{lang}.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def _same_origin() -> bool:
    """Reject cross-site state changes (CSRF) on top of the SameSite=Lax cookie."""
    origin = request.headers.get("Origin") or request.headers.get("Referer")
    if not origin:
        return True
    return urlparse(origin).netloc == request.host


def _client_key() -> str:
    return request.remote_addr or "unknown"


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if not auth_service.is_auth_enabled():
        return redirect("/")
    t = _translations()
    error = None
    status = 200
    if request.method == "POST":
        key = _client_key()
        if not _same_origin():
            error, status = t.get("auth.invalid", "Invalid username or password."), 403
        elif auth_service.login_throttle.is_blocked(key):
            error, status = t.get("auth.too_many_attempts", "Too many attempts. Try again in a few minutes."), 429
        elif auth_service.check_credentials(request.form.get("username", ""), request.form.get("password", "")):
            auth_service.login_throttle.reset(key)
            session.clear()
            session.permanent = True
            session["user"] = request.form.get("username", "")
            return redirect("/")
        else:
            auth_service.login_throttle.record_failure(key)
            logger.warning("Failed login from %s", key)
            error, status = t.get("auth.invalid", "Invalid username or password."), 401
    return render_template("login.html", t=t, error=error), status


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login") if auth_service.is_auth_enabled() else "/")


def _require_login():
    if not auth_service.is_auth_enabled():
        return None
    if request.endpoint in PUBLIC_ENDPOINTS:
        return None
    if not session.get("user"):
        if request.method == "GET" and request.path == "/":
            return redirect(url_for("auth.login"))
        return jsonify({"error": "authentication_required"}), 401
    if request.method not in SAFE_METHODS and not _same_origin():
        return jsonify({"error": "cross_origin_request_rejected"}), 403
    return None


def register_auth_routes(app):
    app.secret_key = auth_service.resolve_secret_key()
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
    )
    app.register_blueprint(auth_bp)
    app.before_request(_require_login)

    @app.context_processor
    def _inject_auth():
        return {"auth_enabled": auth_service.is_auth_enabled()}
