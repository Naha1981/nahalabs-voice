"""The dashboard endpoints serve real rows and refuse another tenant."""
from fastapi.testclient import TestClient

from app.api.main import app
from app.db import session as dbsession
from app.db.models import Conversation, ConversationMessage, Customer

client = TestClient(app)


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


def test_dashboard_page_is_served(app_env):
    page = client.get("/dashboard")
    assert page.status_code == 200
    assert "NahaLabs Voice" in page.text


def test_metrics_and_lists_are_tenant_scoped(app_env):
    org = app_env["org_id"]
    _seed(org)
    headers = {"X-Org-Id": org}
    metrics = client.get("/api/dashboard/metrics", params={"org_id": org}, headers=headers).json()
    assert metrics["conversations"] == 1
    assert metrics["voice_messages"] == 1
    assert metrics["demo_data"] is False
    assert len(client.get("/api/customers", params={"org_id": org}, headers=headers).json()["customers"]) == 1
    assert client.get("/api/conversations", params={"org_id": org}, headers=headers).json()["conversations"]
    org_info = client.get("/api/organization", params={"org_id": org}, headers=headers).json()
    assert org_info["name"] == "Diepkloof Salon"


def test_other_tenant_sees_nothing(app_env):
    org, other = app_env["org_id"], app_env["other_org_id"]
    convo_id = _seed(org)
    headers = {"X-Org-Id": other}
    assert client.get("/api/customers", params={"org_id": other}, headers=headers).json()["customers"] == []
    assert client.get("/api/conversations", params={"org_id": other}, headers=headers).json()["conversations"] == []
    # A tenant asking for another tenant's id is refused outright.
    assert client.get("/api/dashboard/metrics", params={"org_id": org}, headers=headers).status_code == 403
    assert client.get(f"/api/conversations/{convo_id}", params={"org_id": other},
                      headers=headers).status_code == 404
