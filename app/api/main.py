"""FastAPI application: webhook, health, and the tenant-scoped dashboard API."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from app.config import settings
from app.db import repo
from app.db.models import (
    Conversation, ConversationMessage, Customer, MessageDeliveryStatus, Organization, User,
)
from app.db.session import session_scope
from app.whatsapp.webhook import router as webhook_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = FastAPI(title="NahaLabs Voice", version="0.1.0")
app.include_router(webhook_router)


def current_org(x_org_id: str | None = Header(default=None), x_user_email: str | None = Header(default=None)) -> str:
    """Temporary dev auth: a header selects the tenant.

    Replace with real session authentication before any customer goes live; the tenant
    scoping below stays the same either way.
    """
    if not x_org_id:
        raise HTTPException(status_code=401, detail="missing X-Org-Id")
    with session_scope() as db:
        org = db.get(Organization, x_org_id)
        if org is None:
            raise HTTPException(status_code=403, detail="unknown organisation")
        if x_user_email:
            user = db.scalar(select(User).where(User.email == x_user_email, User.org_id == org.id))
            if user is None:
                raise HTTPException(status_code=403, detail="user does not belong to this organisation")
    return x_org_id


@app.get("/dashboard")
def dashboard_page():
    from pathlib import Path

    return FileResponse(Path(__file__).parent / "static" / "dashboard.html")


@app.get("/api/organization")
def organization(org_id: str = Query(...), x_org_id: str | None = Header(default=None)):
    if x_org_id != org_id:
        raise HTTPException(status_code=403, detail="tenant mismatch")
    with session_scope() as db:
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=404, detail="unknown organisation")
        return {"id": org.id, "name": org.name, "plan": org.plan, "is_demo": org.is_demo}


@app.get("/api/customers")
def customers(org_id: str = Query(...), x_org_id: str | None = Header(default=None)):
    if x_org_id != org_id:
        raise HTTPException(status_code=403, detail="tenant mismatch")
    with session_scope() as db:
        rows = db.scalars(select(Customer).where(Customer.org_id == org_id)
                          .order_by(Customer.created_at.desc()).limit(100)).all()
        return {"customers": [
            {"id": c.id, "wa_id": c.wa_id, "profile_name": c.profile_name,
             "preferred_language": c.preferred_language,
             "last_seen_at": c.last_seen_at.isoformat() if c.last_seen_at else None}
            for c in rows
        ]}


@app.get("/healthz")
def healthz():
    with session_scope() as db:
        db.execute(select(1))
    return {
        "status": "ok",
        "asr_provider": settings.asr_provider,
        "tts_provider": settings.tts_provider,
        "llm_provider": settings.llm_provider,
        "whatsapp_configured": settings.whatsapp_configured,
    }


@app.get("/api/dashboard/metrics")
def metrics(org_id: str = Query(...), x_org_id: str | None = Header(default=None)):
    if x_org_id != org_id:
        raise HTTPException(status_code=403, detail="tenant mismatch")
    with session_scope() as db:
        conversations = db.scalar(select(func.count()).select_from(Conversation).where(Conversation.org_id == org_id)) or 0
        voice = db.scalar(
            select(func.count()).select_from(ConversationMessage).where(
                ConversationMessage.org_id == org_id, ConversationMessage.kind == "audio"
            )
        ) or 0
        text = db.scalar(
            select(func.count()).select_from(ConversationMessage).where(
                ConversationMessage.org_id == org_id, ConversationMessage.kind == "text"
            )
        ) or 0
        customers = db.scalar(select(func.count()).select_from(Customer).where(Customer.org_id == org_id)) or 0
        handovers = db.scalar(
            select(func.count()).select_from(Conversation).where(
                Conversation.org_id == org_id, Conversation.status == "handover"
            )
        ) or 0
        delivered = db.scalar(select(func.count()).select_from(MessageDeliveryStatus).where(
            MessageDeliveryStatus.status == "delivered")) or 0
        failed = db.scalar(select(func.count()).select_from(MessageDeliveryStatus).where(
            MessageDeliveryStatus.status == "failed")) or 0
    return {
        "conversations": conversations, "voice_messages": voice, "text_messages": text,
        "customers": customers, "handovers": handovers, "delivered": delivered,
        "failed": failed, "demo_data": False,
    }


@app.get("/api/conversations")
def conversations(org_id: str = Query(...), x_org_id: str | None = Header(default=None)):
    if x_org_id != org_id:
        raise HTTPException(status_code=403, detail="tenant mismatch")
    with session_scope() as db:
        rows = repo.list_conversations(db, org_id)
        return {"conversations": [
            {"id": c.id, "status": c.status, "language": c.language,
             "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None}
            for c in rows
        ]}


@app.get("/api/conversations/{conversation_id}")
def conversation(conversation_id: str, org_id: str = Query(...), x_org_id: str | None = Header(default=None)):
    if x_org_id != org_id:
        raise HTTPException(status_code=403, detail="tenant mismatch")
    with session_scope() as db:
        try:
            convo = repo.get_conversation(db, org_id, conversation_id)
        except repo.TenantViolation as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        messages = repo.list_messages(db, org_id, conversation_id)
        return {
            "id": convo.id, "status": convo.status,
            "messages": [
                {"id": m.id, "direction": m.direction, "kind": m.kind, "body": m.body,
                 "transcript": m.transcript, "is_mock": m.is_mock, "created_at": m.created_at.isoformat()}
                for m in messages
            ],
        }
