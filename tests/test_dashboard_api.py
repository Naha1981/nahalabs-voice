"""The dashboard endpoints serve real rows, and only to the signed-in tenant."""
from sqlalchemy import select

from app.db import session as dbsession
from app.db.models import Conversation, ConversationMessage, Customer


def _seed(org_id):
    with dbsession.session_scope() as db:
        customer = Customer(org_id=org_id, wa_id="27821110000", profile_name="Naledi")
        db.add(customer)
        db.flush()
        convo = Conversation(org_id=org_id, customer_id=customer.id)
        db.add(convo)
        db.flush()
        db.add(ConversationMessage(org_id=org_id, conversation_id=convo.id, direction="inbound",
                                   kind="audio", wa_message_id="wamid.A", transcript="Le butsoe neng?"))
        return convo.id


def test_dashboard_page_is_public(app_env):
    from fastapi.testclient import TestClient

    from app.api.main import app

    page = TestClient(app).get("/dashboard")
    assert page.status_code == 200
    assert "NahaLabs Voice" in page.text


def test_endpoints_require_a_session(app_env):
    from fastapi.testclient import TestClient

    from app.api.main import app

    client = TestClient(app)
    assert client.get("/api/dashboard/metrics").status_code == 401
    assert client.get("/api/customers").status_code == 401
    assert client.get("/api/conversations").status_code == 401


def test_metrics_and_lists_come_from_the_session_tenant(app_env, signed_in):
    org = app_env["org_id"]
    convo_id = _seed(org)
    metrics = signed_in.get("/api/dashboard/metrics").json()
    assert metrics["conversations"] == 1
    assert metrics["voice_messages"] == 1
    assert metrics["knowledge_documents"] == 0
    assert len(signed_in.get("/api/customers").json()["customers"]) == 1
    assert signed_in.get("/api/conversations").json()["conversations"]
    assert signed_in.get("/api/organization").json()["name"] == "Diepkloof Salon"
    assert signed_in.get(f"/api/conversations/{convo_id}").json()["messages"][0]["transcript"] == "Le butsoe neng?"


def test_another_tenant_is_invisible(app_env, signed_in):
    from app.db import session as ds
    from app.db.models import Organization, User
    from app.auth.passwords import hash_password
    from fastapi.testclient import TestClient
    from app.api.main import app

    with ds.session_scope() as db:
        db.add(User(org_id=app_env["other_org_id"], email="other@example.test", role="owner",
                    password_hash=hash_password("another-good-password")))
    _seed(app_env["org_id"])
    other = TestClient(app)
    assert other.post("/api/auth/login", json={"email": "other@example.test",
                                               "password": "another-good-password"}).status_code == 200
    assert other.get("/api/customers").json()["customers"] == []
    assert other.get("/api/conversations").json()["conversations"] == []
    assert other.get("/api/dashboard/metrics").json()["conversations"] == 0
