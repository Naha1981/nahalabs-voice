"""Authentication and sessions: the tenant header is gone, a cookie decides the tenant."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.main import app
from app.db import session as dbsession
from app.db.models import AuthSession, User
from tests.conftest import OWNER_EMAIL, OWNER_PASSWORD

STRONG = "a-good-long-password"


def test_register_creates_a_business_and_signs_in(app_env):
    client = TestClient(app)
    resp = client.post("/api/auth/register", json={
        "email": "new@example.test", "password": STRONG, "full_name": "New Owner",
        "business_name": "Soweto Motors"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["organisation"]["name"] == "Soweto Motors"
    assert body["user"]["role"] == "owner"
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["organisation"]["name"] == "Soweto Motors"
    assert client.get("/api/dashboard/metrics").status_code == 200


def test_weak_password_and_duplicate_email_are_refused(app_env):
    client = TestClient(app)
    assert client.post("/api/auth/register", json={
        "email": "weak@example.test", "password": "short", "business_name": "X"}).status_code == 422
    assert client.post("/api/auth/register", json={
        "email": OWNER_EMAIL, "password": STRONG, "business_name": "Dup"}).status_code == 409


def test_login_wrong_password_is_generic(app_env):
    client = TestClient(app)
    resp = client.post("/api/auth/login", json={"email": OWNER_EMAIL, "password": "wrong-password"})
    assert resp.status_code == 401
    assert "password" in resp.json()["detail"]
    assert client.get("/api/auth/me").status_code == 401


def test_five_failures_lock_the_account_out(app_env):
    client = TestClient(app)
    for _ in range(5):
        assert client.post("/api/auth/login", json={
            "email": OWNER_EMAIL, "password": "wrong-password"}).status_code == 401
    locked = client.post("/api/auth/login", json={"email": OWNER_EMAIL, "password": OWNER_PASSWORD})
    assert locked.status_code == 429


def test_logout_revokes_the_session(app_env, signed_in):
    assert signed_in.get("/api/auth/me").status_code == 200
    assert signed_in.post("/api/auth/logout").status_code == 200
    assert signed_in.get("/api/auth/me").status_code == 401


def test_expired_session_is_rejected(app_env, signed_in):
    with dbsession.session_scope() as db:
        session = db.scalar(select(AuthSession))
        session.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    assert signed_in.get("/api/auth/me").status_code == 401


def test_viewer_cannot_write(app_env):
    client = TestClient(app)
    assert client.post("/api/auth/login", json={"email": "viewer@example.test",
                                               "password": OWNER_PASSWORD}).status_code == 200
    assert client.get("/api/business/services").status_code == 200
    resp = client.post("/api/business/services", json={"name": "Haircut", "price_cents": 12000})
    assert resp.status_code == 403
    assert "role" in resp.json()["detail"]


def test_cross_origin_write_is_refused(app_env, signed_in):
    resp = signed_in.post("/api/business/services",
                          json={"name": "Haircut", "price_cents": 12000},
                          headers={"origin": "https://evil.example"})
    assert resp.status_code == 403
    ok = signed_in.post("/api/business/services",
                        json={"name": "Haircut", "price_cents": 12000},
                        headers={"origin": "http://testserver"})
    assert ok.status_code == 201


def test_password_is_never_stored_in_the_clear(app_env):
    with dbsession.session_scope() as db:
        user = db.scalar(select(User).where(User.email == OWNER_EMAIL))
        assert user.password_hash.startswith("scrypt$")
        assert OWNER_PASSWORD not in user.password_hash
