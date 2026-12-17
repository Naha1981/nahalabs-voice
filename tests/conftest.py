import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.db import session as dbsession  # noqa: E402
from app.auth.passwords import hash_password  # noqa: E402
from app.db.models import Base, BusinessProfile, Organization, User, WhatsAppAccount  # noqa: E402

TEST_SECRET = "test-app-secret"
OWNER_EMAIL = "owner@example.test"
OWNER_PASSWORD = "correct-horse-battery"
TEST_VERIFY = "test-verify-token"
PHONE_NUMBER_ID = "100000000000001"


@pytest.fixture()
def app_env(monkeypatch, tmp_path):
    """Fresh database, fresh media directory, test WhatsApp credentials."""
    db_path = tmp_path / "test.db"
    dbsession.configure(f"sqlite:///{db_path}")
    Base.metadata.create_all(dbsession.get_engine())
    monkeypatch.setattr(settings, "media_dir", tmp_path / "media")
    (tmp_path / "media").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "meta_app_secret", TEST_SECRET)
    monkeypatch.setattr(settings, "whatsapp_verify_token", TEST_VERIFY)
    monkeypatch.setattr(settings, "whatsapp_access_token", "test-token")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", PHONE_NUMBER_ID)
    monkeypatch.setattr(settings, "graph_base_url", "https://graph.test")
    monkeypatch.setattr(settings, "asr_provider", "mock")
    monkeypatch.setattr(settings, "tts_provider", "mock")
    monkeypatch.setattr(settings, "llm_provider", "mock")

    with dbsession.session_scope() as db:
        org = Organization(name="Diepkloof Salon", slug="diepkloof-salon")
        db.add(org)
        db.flush()
        db.add(WhatsAppAccount(org_id=org.id, phone_number_id=PHONE_NUMBER_ID,
                               waba_id="waba-1", display_number="+27110000000", status="connected"))
        db.add(BusinessProfile(org_id=org.id, display_name="Diepkloof Salon",
                               address="12 Chris Hani Road, Diepkloof",
                               opening_hours={"Mon-Fri": "08:00-17:00", "Sat-Sun": "closed"}))
        db.add(User(org_id=org.id, email=OWNER_EMAIL, full_name="Owner",
                    role="owner", password_hash=hash_password(OWNER_PASSWORD)))
        other = Organization(name="Other Business", slug="other-business")
        db.add(other)
        db.flush()
        viewer = User(org_id=org.id, email="viewer@example.test", role="viewer",
                      password_hash=hash_password(OWNER_PASSWORD))
        db.add(viewer)
        db.flush()
        ids = {"org_id": org.id, "other_org_id": other.id, "tmp_path": tmp_path,
               "viewer_email": viewer.email}
    # The seed session is committed and closed before the test runs.
    yield ids


@pytest.fixture()
def signed_in(app_env):
    """A TestClient already carrying a valid session cookie for the seeded owner."""
    from fastapi.testclient import TestClient

    from app.api.main import app

    client = TestClient(app)
    resp = client.post("/api/auth/login", json={"email": OWNER_EMAIL, "password": OWNER_PASSWORD})
    assert resp.status_code == 200, resp.text
    return client
