"""WhatsApp Cloud API webhook.

Rules this endpoint follows:
- the GET handshake answers only with the configured verify token;
- the POST body must carry a valid X-Hub-Signature-256;
- every message is deduplicated on its WhatsApp id before anything else happens;
- the handler writes a job row and returns 200 immediately. No model runs here.
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from app.config import settings
from app.db import repo
from app.db.session import session_scope
from app.whatsapp import security
from app.whatsapp.parser import parse_webhook

log = logging.getLogger("nahalabs.webhook")
router = APIRouter()


@router.get("/api/whatsapp/webhook")
async def verify(request: Request):
    params = request.query_params
    if security.verify_challenge(params.get("hub.mode", ""), params.get("hub.verify_token", ""),
                                 settings.whatsapp_verify_token):
        return PlainTextResponse(params.get("hub.challenge", ""))
    return PlainTextResponse("verification failed", status_code=403)


@router.post("/api/whatsapp/webhook")
async def receive(request: Request):
    raw = await request.body()
    signature = request.headers.get("x-hub-signature-256")
    if not security.verify_signature(raw, signature, settings.meta_app_secret):
        log.warning("webhook rejected: bad or missing signature")
        return JSONResponse({"error": "invalid signature"}, status_code=403)
    try:
        payload = json.loads(raw or b"{}")
    except json.JSONDecodeError:
        return JSONResponse({"error": "invalid json"}, status_code=400)

    messages, statuses = parse_webhook(payload)
    queued = duplicates = unrouted = 0
    with session_scope() as db:
        for message in messages:
            tenant = repo.resolve_tenant(db, message.phone_number_id)
            org_id = tenant[0].id if tenant else None
            event, created = repo.record_webhook_event(
                db, message.wa_message_id, "message", message.raw, org_id
            )
            if not created:
                duplicates += 1
                continue
            if tenant is None:
                # Unknown phone number: keep the event for diagnosis, never process it.
                event.status = "unrouted"
                unrouted += 1
                continue
            event.status = "queued"
            repo.enqueue(db, "process_message", {
                "wa_message_id": message.wa_message_id,
                "phone_number_id": message.phone_number_id,
                "from_wa_id": message.from_wa_id,
                "kind": message.kind,
                "text": message.text,
                "media_id": message.media_id,
                "mime_type": message.mime_type,
                "profile_name": message.profile_name,
            }, org_id=org_id)
            queued += 1

        for st in statuses:
            event, created = repo.record_webhook_event(
                db, f"status:{st.wa_message_id}:{st.status}", "status",
                {"id": st.wa_message_id, "status": st.status}, None,
            )
            if created:
                repo.enqueue(db, "record_status", {
                    "wa_message_id": st.wa_message_id,
                    "status": st.status,
                    "recipient": st.recipient,
                    "error_code": st.error_code,
                    "error_title": st.error_title,
                }, org_id=event.org_id)
                queued += 1
            else:
                duplicates += 1

    return JSONResponse({"status": "received", "queued": queued,
                         "duplicates": duplicates, "unrouted": unrouted}, status_code=200)
