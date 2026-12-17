import hashlib
import hmac
import json

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.main import app
from app.db import session as dbsession
from app.db.models import Job, WhatsAppWebhookEvent
from tests.conftest import PHONE_NUMBER_ID, TEST_SECRET, TEST_VERIFY

client = TestClient(app)


def _sign(body: bytes, secret: str = TEST_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _audio_payload(message_id: str = "wamid.IN1", media_id: str = "media-1") -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [{
            "id": "waba-1",
            "changes": [{
                "field": "messages",
                "value": {
                    "messaging_product": "whatsapp",
                    "metadata": {"display_phone_number": "27110000000", "phone_number_id": PHONE_NUMBER_ID},
                    "contacts": [{"profile": {"name": "Thabo"}, "wa_id": "27821234567"}],
                    "messages": [{
                        "from": "27821234567", "id": message_id, "timestamp": "1766000000",
                        "type": "audio",
                        "audio": {"id": media_id, "mime_type": "audio/ogg; codecs=opus", "voice": True},
                    }],
                },
            }],
        }],
    }


def test_verification_handshake(app_env):
    ok = client.get("/api/whatsapp/webhook", params={
        "hub.mode": "subscribe", "hub.verify_token": TEST_VERIFY, "hub.challenge": "12345"})
    assert ok.status_code == 200
    assert ok.text == "12345"
    bad = client.get("/api/whatsapp/webhook", params={
        "hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "12345"})
    assert bad.status_code == 403


def test_rejects_bad_signature(app_env):
    body = json.dumps(_audio_payload()).encode()
    resp = client.post("/api/whatsapp/webhook", content=body,
                       headers={"X-Hub-Signature-256": _sign(body, "not-the-secret")})
    assert resp.status_code == 403
    with dbsession.session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 0


def test_accepts_signed_payload_and_queues_one_job(app_env):
    body = json.dumps(_audio_payload()).encode()
    resp = client.post("/api/whatsapp/webhook", content=body,
                       headers={"X-Hub-Signature-256": _sign(body)})
    assert resp.status_code == 200
    assert resp.json()["queued"] == 1
    with dbsession.session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 1
        event = db.scalar(select(WhatsAppWebhookEvent))
        assert event.status == "queued"
        assert event.org_id == app_env["org_id"]


def test_duplicate_delivery_is_dropped(app_env):
    body = json.dumps(_audio_payload(message_id="wamid.DUP")).encode()
    headers = {"X-Hub-Signature-256": _sign(body)}
    first = client.post("/api/whatsapp/webhook", content=body, headers=headers)
    second = client.post("/api/whatsapp/webhook", content=body, headers=headers)
    assert first.json()["queued"] == 1
    assert second.status_code == 200
    assert second.json()["queued"] == 0
    assert second.json()["duplicates"] == 1
    with dbsession.session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 1
        assert db.scalar(select(func.count()).select_from(WhatsAppWebhookEvent)) == 1


def test_unknown_phone_number_is_stored_but_not_queued(app_env):
    payload = _audio_payload(message_id="wamid.UNROUTED")
    payload["entry"][0]["changes"][0]["value"]["metadata"]["phone_number_id"] = "999"
    body = json.dumps(payload).encode()
    resp = client.post("/api/whatsapp/webhook", content=body, headers={"X-Hub-Signature-256": _sign(body)})
    assert resp.status_code == 200
    assert resp.json()["unrouted"] == 1
    with dbsession.session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 0
        event = db.scalar(select(WhatsAppWebhookEvent))
        assert event.status == "unrouted"


def test_status_update_is_recorded(app_env):
    payload = {
        "object": "whatsapp_business_account",
        "entry": [{"id": "waba-1", "changes": [{"field": "messages", "value": {
            "metadata": {"phone_number_id": PHONE_NUMBER_ID},
            "statuses": [{"id": "wamid.OUT1", "status": "delivered", "timestamp": "1766000100",
                          "recipient_id": "27821234567"}],
        }}]}],
    }
    body = json.dumps(payload).encode()
    resp = client.post("/api/whatsapp/webhook", content=body, headers={"X-Hub-Signature-256": _sign(body)})
    assert resp.status_code == 200
    assert resp.json()["queued"] == 1
