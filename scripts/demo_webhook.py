"""Prove the WhatsApp path with a signed payload and a fake Meta transport.

  python3 scripts/demo_webhook.py /tmp/voice/wav/clip0.wav

What is real: the HMAC signature check, the deduplication, the queue, the media
download call, ffmpeg, the Sesotho ASR, the Sesotho TTS and the outbound upload call.
What is fake: Meta's servers (an httpx MockTransport) and the language model, which is
the labelled mock until a provider is chosen.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sys
import tempfile
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api.main import app
from app.config import settings
from app.db import session as dbsession
from app.db.models import (
    Base, BusinessProfile, ConversationMessage, Job, MessageDeliveryStatus,
    Organization, SpeechGenerationRecord, TranscriptionRecord, WhatsAppAccount,
)
from app.whatsapp.client import WhatsAppClient
from app.whatsapp.worker import run_once

PHONE_NUMBER_ID = "100000000000001"
SECRET = "demo-app-secret"
SENT: list[dict] = []


def fake_meta(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if request.method == "GET" and request.url.host == "lookaside.test":
        return httpx.Response(200, content=DEMO_AUDIO.read_bytes(), headers={"content-type": "audio/ogg"})
    if request.method == "GET" and path.endswith("/media-1"):
        return httpx.Response(200, json={"url": "https://lookaside.test/media-1",
                                         "mime_type": "audio/ogg; codecs=opus", "id": "media-1"})
    if request.method == "POST" and path.endswith("/media"):
        return httpx.Response(200, json={"id": "media-out-1"})
    if request.method == "POST" and path.endswith("/messages"):
        body = json.loads(request.content)
        message_id = f"wamid.OUT{len(SENT) + 1}"
        SENT.append({"id": message_id, "type": body.get("type"), "to": body.get("to"),
                     "bytes": len(request.content)})
        return httpx.Response(200, json={"messages": [{"id": message_id}]})
    return httpx.Response(404, json={"error": "unexpected call", "path": path})


def payload(message_id: str) -> dict:
    return {"object": "whatsapp_business_account", "entry": [{"id": "waba-1", "changes": [{
        "field": "messages", "value": {
            "messaging_product": "whatsapp",
            "metadata": {"display_phone_number": "27110000000", "phone_number_id": PHONE_NUMBER_ID},
            "contacts": [{"profile": {"name": "Thabo"}, "wa_id": "27821234567"}],
            "messages": [{"from": "27821234567", "id": message_id, "timestamp": "1766000000",
                          "type": "audio",
                          "audio": {"id": "media-1", "mime_type": "audio/ogg; codecs=opus", "voice": True}}],
        }}]}]}


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


DEMO_AUDIO = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/voice/wav/clip0.wav")


def main() -> int:
    workdir = Path(tempfile.mkdtemp(prefix="nahalabs-demo-"))
    dbsession.configure(f"sqlite:///{workdir / 'demo.db'}")
    Base.metadata.create_all(dbsession.get_engine())
    settings.media_dir = workdir / "media"
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    settings.meta_app_secret = SECRET
    settings.whatsapp_verify_token = "demo-verify"
    settings.whatsapp_access_token = "demo-token"
    settings.whatsapp_phone_number_id = PHONE_NUMBER_ID
    settings.graph_base_url = "https://graph.test"

    with dbsession.session_scope() as db:
        org = Organization(name="Diepkloof Salon", slug="diepkloof-salon")
        db.add(org)
        db.flush()
        org_id = org.id
        db.add(WhatsAppAccount(org_id=org_id, phone_number_id=PHONE_NUMBER_ID, waba_id="waba-1",
                               display_number="+27110000000", status="connected"))
        db.add(BusinessProfile(org_id=org_id, display_name="Diepkloof Salon",
                               address="12 Chris Hani Road, Diepkloof, Soweto",
                               opening_hours={"Mon-Fri": "08:00-17:00", "Sat-Sun": "closed"}))

    http = TestClient(app)
    body = json.dumps(payload("wamid.DEMO1")).encode()

    print("1. unsigned request")
    bad = http.post("/api/whatsapp/webhook", content=body,
                    headers={"X-Hub-Signature-256": sign(body, "wrong-secret")})
    print(f"   HTTP {bad.status_code} {bad.json()}")

    print("2. signed request")
    first = http.post("/api/whatsapp/webhook", content=body,
                      headers={"X-Hub-Signature-256": sign(body)})
    print(f"   HTTP {first.status_code} {first.json()}")

    print("3. Meta redelivers the same message")
    again = http.post("/api/whatsapp/webhook", content=body,
                      headers={"X-Hub-Signature-256": sign(body)})
    print(f"   HTTP {again.status_code} {again.json()}")

    with dbsession.session_scope() as db:
        print(f"   jobs queued: {db.scalar(select(func.count()).select_from(Job))}")

    print("4. worker picks the job up (real Sesotho ASR and TTS, fake Meta transport)")
    client = WhatsAppClient(access_token="demo-token", phone_number_id=PHONE_NUMBER_ID,
                            base_url="https://graph.test", version="v21.0",
                            transport=httpx.MockTransport(fake_meta))
    with dbsession.session_scope() as db:
        result = run_once(db, client)
    print("   " + json.dumps({k: v for k, v in result.items() if k != "warnings"}, ensure_ascii=False))
    for warning in result.get("warnings", []):
        print(f"   !! {warning}")

    print("5. what landed in the database")
    with dbsession.session_scope() as db:
        msgs = db.scalars(select(ConversationMessage)).all()
        for m in msgs:
            print(f"   {m.direction:<8} {m.kind:<6} {m.wa_message_id:<16} mock={m.is_mock} body={m.body[:60]!r}")
        tr = db.scalar(select(TranscriptionRecord))
        sg = db.scalar(select(SpeechGenerationRecord))
        print(f"   transcription: {tr.provider if tr else None} mock={tr.is_mock if tr else None} "
              f"text={tr.text if tr else None!r}")
        print(f"   speech:        {sg.provider if sg else None} mock={sg.is_mock if sg else None} "
              f"{sg.duration_s if sg else 0}s")
        print(f"   jobs left:     {db.scalar(select(func.count()).select_from(Job).where(Job.status == 'queued'))}")

    print("6. outbound calls captured by the fake Meta server")
    print("   " + json.dumps(SENT))

    print("7. a delivery status webhook")
    status_body = json.dumps({"object": "whatsapp_business_account", "entry": [{"id": "waba-1", "changes": [{
        "field": "messages", "value": {"metadata": {"phone_number_id": PHONE_NUMBER_ID},
        "statuses": [{"id": SENT[0]["id"], "status": "delivered", "timestamp": "1766000100",
                      "recipient_id": "27821234567"}]}}]}]}).encode()
    st = http.post("/api/whatsapp/webhook", content=status_body,
                   headers={"X-Hub-Signature-256": sign(status_body)})
    print(f"   HTTP {st.status_code} {st.json()}")
    with dbsession.session_scope() as db:
        run_once(db, client)
        row = db.scalar(select(MessageDeliveryStatus))
        print(f"   recorded: {row.wa_message_id} -> {row.status}")
    print(f"\nreply audio: {workdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
