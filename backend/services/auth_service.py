"""Optional login for the web UI.

Enabled when ``FSM_ADMIN_PASSWORD`` is set (user from ``FSM_ADMIN_USER``, default
``admin``). Configured through the environment on purpose: it can't be switched off
from the UI it protects, and a forgotten password is fixed by editing the container.
"""
from __future__ import annotations

import hmac
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional, Tuple

from backend.config import SECRET_KEY_PATH

USER_ENV = "FSM_ADMIN_USER"
PASSWORD_ENV = "FSM_ADMIN_PASSWORD"
SECRET_ENV = "FSM_SECRET_KEY"
DEFAULT_USER = "admin"

MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 300.0


def get_credentials() -> Optional[Tuple[str, str]]:
    password = os.getenv(PASSWORD_ENV, "")
    if not password:
        return None
    return (os.getenv(USER_ENV, "").strip() or DEFAULT_USER, password)


def is_auth_enabled() -> bool:
    return get_credentials() is not None


def check_credentials(username: str, password: str) -> bool:
    credentials = get_credentials()
    if credentials is None:
        return False
    expected_user, expected_password = credentials
    # Evaluate both comparisons so timing does not reveal which one failed.
    user_ok = hmac.compare_digest(username.encode("utf-8"), expected_user.encode("utf-8"))
    password_ok = hmac.compare_digest(password.encode("utf-8"), expected_password.encode("utf-8"))
    return user_ok and password_ok


def resolve_secret_key() -> str:
    """Session signing key: env, else a persisted random key (only when auth is on).

    Without auth there is nothing worth keeping across restarts, so nothing is written.
    """
    from_env = os.getenv(SECRET_ENV, "")
    if from_env:
        return from_env
    if not is_auth_enabled():
        return secrets.token_hex(32)
    try:
        existing = SECRET_KEY_PATH.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    except OSError:
        pass
    key = secrets.token_hex(32)
    SECRET_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    SECRET_KEY_PATH.write_text(key, encoding="utf-8")
    try:
        SECRET_KEY_PATH.chmod(0o600)
    except OSError:
        pass
    return key


class LoginThrottle:
    """In-memory limit of failed logins per client address."""

    def __init__(self, max_failures: int = MAX_FAILURES, window: float = FAILURE_WINDOW_SECONDS) -> None:
        self.max_failures = max_failures
        self.window = window
        self._failures: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> Deque[float]:
        attempts = self._failures[key]
        while attempts and now - attempts[0] > self.window:
            attempts.popleft()
        return attempts

    def is_blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._prune(key, time.monotonic())) >= self.max_failures

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune(key, now).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


login_throttle = LoginThrottle()
