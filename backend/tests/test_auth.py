from __future__ import annotations

import pytest

from backend.services import auth_service, settings_service


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_service, "SECRET_KEY_PATH", tmp_path / "secret_key")
    monkeypatch.setattr(settings_service, "APP_SETTINGS_PATH", tmp_path / "settings.json")
    auth_service.login_throttle.reset("127.0.0.1")

    def _make(password: str | None = None, user: str | None = None):
        if password is None:
            monkeypatch.delenv(auth_service.PASSWORD_ENV, raising=False)
        else:
            monkeypatch.setenv(auth_service.PASSWORD_ENV, password)
        if user is None:
            monkeypatch.delenv(auth_service.USER_ENV, raising=False)
        else:
            monkeypatch.setenv(auth_service.USER_ENV, user)
        monkeypatch.delenv(auth_service.SECRET_ENV, raising=False)
        from backend.app import create_app

        return create_app().test_client()

    yield _make
    auth_service.login_throttle.reset("127.0.0.1")


def _login(client, user="admin", password="s3cret"):
    return client.post("/login", data={"username": user, "password": password})


def test_disabled_by_default(make_client, tmp_path):
    client = make_client()
    assert client.get("/api/server-lifecycle").status_code == 200
    assert client.get("/login").status_code == 302
    assert not (tmp_path / "secret_key").exists(), "no secret is persisted without auth"


def test_enabled_blocks_api_and_redirects_page(make_client):
    client = make_client("s3cret")
    res = client.get("/api/status")
    assert res.status_code == 401
    assert res.get_json() == {"error": "authentication_required"}
    assert client.post("/control/start").status_code == 401
    res = client.get("/")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/login")


def test_health_and_login_page_are_public(make_client):
    client = make_client("s3cret")
    assert client.get("/health").status_code == 200
    assert client.get("/login").status_code == 200


def test_wrong_password_rejected(make_client):
    client = make_client("s3cret")
    assert _login(client, password="nope").status_code == 401
    assert _login(client, user="root").status_code == 401
    assert client.get("/api/server-lifecycle").status_code == 401


def test_login_logout_roundtrip(make_client, tmp_path):
    client = make_client("s3cret")
    res = _login(client)
    assert res.status_code == 302
    assert client.get("/api/server-lifecycle").status_code == 200
    assert (tmp_path / "secret_key").exists(), "session key persists across restarts"

    client.post("/logout")
    assert client.get("/api/server-lifecycle").status_code == 401


def test_custom_username(make_client):
    client = make_client("s3cret", user="cassio")
    assert _login(client).status_code == 401
    assert _login(client, user="cassio").status_code == 302


def test_throttles_repeated_failures(make_client):
    client = make_client("s3cret")
    for _ in range(auth_service.MAX_FAILURES):
        assert _login(client, password="bad").status_code == 401
    # Blocked even with the right password until the window passes.
    assert _login(client).status_code == 429


def test_cross_origin_post_rejected(make_client):
    client = make_client("s3cret")
    _login(client)
    res = client.post(
        "/api/server-lifecycle",
        json={"auto_start": True},
        headers={"Origin": "http://evil.example"},
    )
    assert res.status_code == 403
    res = client.post(
        "/api/server-lifecycle",
        json={"auto_start": True},
        headers={"Origin": "http://localhost"},
    )
    assert res.status_code == 200
