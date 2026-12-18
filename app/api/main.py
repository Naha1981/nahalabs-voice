"""FastAPI application: webhook, auth, dashboard API and the knowledge base."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent import tools as agent_tools
from app.api.deps import current_org, require_writer
from app.auth import guard
from app.auth.routes import router as auth_router
from app.config import settings
from app.db import repo
from app.db.models import (
    BusinessFaq, BusinessHours, BusinessProfile, BusinessService, Conversation, ConversationMessage,
    Booking, Customer, KnowledgeChunk, KnowledgeDocument, Lead, MessageDeliveryStatus,
    Organization, RetrievalLog, User,
)
from app.db.session import get_db, session_scope
from app.knowledge import chunking
from app.knowledge import search as kb_search
from app.whatsapp.webhook import router as webhook_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = FastAPI(title="NahaLabs Voice", version="0.2.0")
app.include_router(webhook_router)
app.include_router(auth_router)


@app.get("/")
def root():
    """A stranger who opens the bare URL lands on the sign-in page, not a 404."""
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/dashboard")


@app.get("/dashboard")
def dashboard_page():
    return FileResponse(Path(__file__).parent / "static" / "dashboard.html")


@app.get("/healthz")
def healthz():
    with session_scope() as db:
        db.execute(select(1))
    import importlib.util

    from app.providers.registry import configured_keys

    # Say plainly whether this host can run the speech models at all. A 512 MB dashboard host
    # cannot; the voice engine lives on the model host.
    speech_ready = all(importlib.util.find_spec(m) is not None for m in ("torch", "transformers"))
    keys = configured_keys()
    chain = [name for name in ("groq", "google", "openrouter") if keys[name]]
    return {
        "status": "ok",
        "asr_provider": settings.asr_provider,
        "tts_provider": settings.tts_provider,
        "llm_provider": settings.llm_provider,
        "llm_chain": chain,  # provider names only, never keys
        "llm_is_mock": settings.llm_provider == "mock" or not chain,
        "speech_ready": speech_ready,
        "whatsapp_configured": settings.whatsapp_configured,
    }


@app.get("/api/dashboard/metrics")
def metrics(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    org_id = org.id
    conversations = db.scalar(select(func.count()).select_from(Conversation).where(Conversation.org_id == org_id)) or 0
    voice = db.scalar(select(func.count()).select_from(ConversationMessage).where(
        ConversationMessage.org_id == org_id, ConversationMessage.kind == "audio")) or 0
    text = db.scalar(select(func.count()).select_from(ConversationMessage).where(
        ConversationMessage.org_id == org_id, ConversationMessage.kind == "text")) or 0
    customers = db.scalar(select(func.count()).select_from(Customer).where(Customer.org_id == org_id)) or 0
    handovers = db.scalar(select(func.count()).select_from(Conversation).where(
        Conversation.org_id == org_id, Conversation.status == "handover")) or 0
    delivered = db.scalar(select(func.count()).select_from(MessageDeliveryStatus).where(
        MessageDeliveryStatus.status == "delivered")) or 0
    failed = db.scalar(select(func.count()).select_from(MessageDeliveryStatus).where(
        MessageDeliveryStatus.status == "failed")) or 0
    documents = db.scalar(select(func.count()).select_from(KnowledgeDocument).where(
        KnowledgeDocument.org_id == org_id)) or 0
    return {"conversations": conversations, "voice_messages": voice, "text_messages": text,
            "customers": customers, "handovers": handovers, "delivered": delivered,
            "failed": failed, "knowledge_documents": documents,
            "is_demo": org.is_demo, "demo_data": False}


@app.get("/api/conversations")
def conversations(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    rows = repo.list_conversations(db, org.id)
    return {"conversations": [
        {"id": c.id, "status": c.status, "language": c.language,
         "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None}
        for c in rows]}


@app.get("/api/conversations/{conversation_id}")
def conversation(conversation_id: str, org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    try:
        convo = repo.get_conversation(db, org.id, conversation_id)
    except repo.TenantViolation as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    messages = repo.list_messages(db, org.id, conversation_id)
    return {"id": convo.id, "status": convo.status, "messages": [
        {"id": m.id, "direction": m.direction, "kind": m.kind, "body": m.body,
         "transcript": m.transcript, "is_mock": m.is_mock, "created_at": m.created_at.isoformat()}
        for m in messages]}


@app.get("/api/customers")
def customers(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    rows = db.scalars(select(Customer).where(Customer.org_id == org.id)
                      .order_by(Customer.created_at.desc()).limit(100)).all()
    return {"customers": [
        {"id": c.id, "wa_id": c.wa_id, "profile_name": c.profile_name,
         "preferred_language": c.preferred_language,
         "last_seen_at": c.last_seen_at.isoformat() if c.last_seen_at else None} for c in rows]}


@app.get("/api/organization")
def organization(org: Organization = Depends(current_org)):
    return {"id": org.id, "name": org.name, "plan": org.plan, "is_demo": org.is_demo}


class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    price_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    duration_minutes: int | None = Field(default=None, ge=0, le=1440)


class FaqIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(min_length=1, max_length=4000)


class DocumentIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: str = Field(default="text", max_length=30)
    content: str = Field(min_length=1, max_length=200_000)


class HoursIn(BaseModel):
    weekday: int = Field(ge=0, le=6)
    opens_at: str = Field(default="", max_length=5)
    closes_at: str = Field(default="", max_length=5)
    is_closed: bool = False


class ProfileIn(BaseModel):
    display_name: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=4000)
    address: str = Field(default="", max_length=500)
    contact_phone: str = Field(default="", max_length=40)
    contact_email: str = Field(default="", max_length=200)


def _profile(db: Session, org_id: str) -> BusinessProfile:
    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.org_id == org_id))
    if profile is None:
        profile = BusinessProfile(org_id=org_id)
        db.add(profile)
        db.flush()
    return profile


@app.get("/api/business/profile")
def get_profile(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    p = _profile(db, org.id)
    return {"display_name": p.display_name, "description": p.description, "address": p.address,
            "contact_phone": p.contact_phone, "contact_email": p.contact_email, "timezone": p.timezone}


@app.put("/api/business/profile")
def put_profile(body: ProfileIn, request: Request, org: Organization = Depends(current_org),
                user: User = Depends(require_writer), db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    p = _profile(db, org.id)
    for field, value in body.model_dump().items():
        setattr(p, field, value)
    repo.audit(db, org.id, user.email, "business_profile.updated", p.id)
    return {"ok": True}


@app.get("/api/business/hours")
def get_hours(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    rows = db.scalars(select(BusinessHours).where(BusinessHours.org_id == org.id)
                      .order_by(BusinessHours.weekday)).all()
    return {"hours": [{"weekday": r.weekday, "opens_at": r.opens_at, "closes_at": r.closes_at,
                       "is_closed": r.is_closed} for r in rows]}


@app.put("/api/business/hours")
def put_hours(body: list[HoursIn], request: Request, org: Organization = Depends(current_org),
              user: User = Depends(require_writer), db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    existing = {r.weekday: r for r in db.scalars(
        select(BusinessHours).where(BusinessHours.org_id == org.id)).all()}
    for item in body:
        row = existing.get(item.weekday)
        if row is None:
            row = BusinessHours(org_id=org.id, weekday=item.weekday)
            db.add(row)
        row.opens_at, row.closes_at, row.is_closed = item.opens_at, item.closes_at, item.is_closed
    repo.audit(db, org.id, user.email, "business_hours.updated", org.id)
    return {"ok": True, "days": len(body)}


@app.get("/api/business/services")
def get_services(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    rows = db.scalars(select(BusinessService).where(BusinessService.org_id == org.id)
                      .order_by(BusinessService.name)).all()
    return {"services": [{"id": s.id, "name": s.name, "description": s.description,
                          "price_cents": s.price_cents, "duration_minutes": s.duration_minutes,
                          "is_active": s.is_active} for s in rows]}


@app.post("/api/business/services", status_code=201)
def add_service(body: ServiceIn, request: Request, org: Organization = Depends(current_org),
                user: User = Depends(require_writer), db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    svc = BusinessService(org_id=org.id, **body.model_dump())
    db.add(svc)
    db.flush()
    repo.audit(db, org.id, user.email, "service.created", svc.id)
    return {"id": svc.id}


@app.get("/api/business/faqs")
def get_faqs(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    rows = db.scalars(select(BusinessFaq).where(BusinessFaq.org_id == org.id)
                      .order_by(BusinessFaq.created_at)).all()
    return {"faqs": [{"id": f.id, "question": f.question, "answer": f.answer,
                      "is_active": f.is_active} for f in rows]}


@app.post("/api/business/faqs", status_code=201)
def add_faq(body: FaqIn, request: Request, org: Organization = Depends(current_org),
            user: User = Depends(require_writer), db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    faq = BusinessFaq(org_id=org.id, **body.model_dump())
    db.add(faq)
    db.flush()
    repo.audit(db, org.id, user.email, "faq.created", faq.id)
    return {"id": faq.id}


@app.get("/api/knowledge/documents")
def list_documents(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    rows = db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.org_id == org.id)
                      .order_by(KnowledgeDocument.created_at.desc())).all()
    return {"documents": [{"id": d.id, "title": d.title, "kind": d.kind,
                           "chunk_count": d.chunk_count,
                           "created_at": d.created_at.isoformat()} for d in rows]}


@app.post("/api/knowledge/documents", status_code=201)
def add_document(body: DocumentIn, request: Request, org: Organization = Depends(current_org),
                 user: User = Depends(require_writer), db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    doc = KnowledgeDocument(org_id=org.id, title=body.title.strip(), kind=body.kind,
                            content=body.content, uploaded_by=user.email)
    db.add(doc)
    db.flush()
    chunks = chunking.split_text(body.content)
    for ordinal, text in enumerate(chunks):
        db.add(KnowledgeChunk(org_id=org.id, document_id=doc.id, ordinal=ordinal, text=text,
                              tokens=" ".join(kb_search.tokenize(text))))
    doc.chunk_count = len(chunks)
    repo.audit(db, org.id, user.email, "knowledge_document.created", doc.id)
    return {"id": doc.id, "chunk_count": len(chunks)}


@app.get("/api/knowledge/search")
def knowledge_search(q: str = Query(min_length=1, max_length=500), org: Organization = Depends(current_org),
                     db: Session = Depends(get_db)):
    hits = (kb_search.search_chunks(db, org.id, q) + kb_search.search_faqs(db, org.id, q)
            + kb_search.search_services(db, org.id, q))
    hours, hour_hits = kb_search.hours_text(db, org.id)
    return {"query": q, "hits": [h.as_dict() for h in hits], "hours": hours,
            "hours_sources": [h.as_dict() for h in hour_hits]}


@app.get("/api/knowledge/retrievals")
def retrievals(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    rows = db.scalars(select(RetrievalLog).where(RetrievalLog.org_id == org.id)
                      .order_by(RetrievalLog.created_at.desc()).limit(20)).all()
    return {"retrievals": [{"id": r.id, "query": r.query, "sources": r.sources,
                            "created_at": r.created_at.isoformat()} for r in rows]}


class HandoverIn(BaseModel):
    reason: str = Field(default="", max_length=1000)


@app.post("/api/conversations/{conversation_id}/handover")
def handover(conversation_id: str, body: HandoverIn, request: Request,
             org: Organization = Depends(current_org), user: User = Depends(require_writer),
             db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    try:
        convo = repo.get_conversation(db, org.id, conversation_id)
    except repo.TenantViolation as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    convo.status = "handover"
    convo.assigned_to = user.id
    convo.handover_reason = body.reason
    repo.audit(db, org.id, user.email, "conversation.handover", convo.id, body.reason)
    return {"ok": True, "status": convo.status}


# ---------------------------------------------------------------- leads and bookings

class LeadIn(BaseModel):
    name: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=40)
    interest: str = Field(min_length=1, max_length=2000)


class BookingIn(BaseModel):
    customer_name: str = Field(min_length=1, max_length=120)
    customer_phone: str = Field(default="", max_length=40)
    starts_at: str = Field(min_length=10, max_length=40)
    service_id: str | None = None
    notes: str = Field(default="", max_length=1000)


@app.get("/api/leads")
def list_leads(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    rows = db.scalars(select(Lead).where(Lead.org_id == org.id)
                      .order_by(Lead.created_at.desc()).limit(100)).all()
    return {"leads": [{"id": l.id, "name": l.name, "phone": l.phone, "interest": l.interest,
                       "status": l.status, "created_at": l.created_at.isoformat()} for l in rows]}


@app.post("/api/leads", status_code=201)
def add_lead(body: LeadIn, request: Request, org: Organization = Depends(current_org),
             user: User = Depends(require_writer), db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    try:
        result = agent_tools.create_customer_lead(db, org.id, body.interest, body.name, body.phone,
                                                  actor=user.email)
    except agent_tools.ToolError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    repo.audit(db, org.id, user.email, "lead.created", result["lead_id"])
    return result


@app.get("/api/bookings")
def list_bookings(org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    rows = db.scalars(select(Booking).where(Booking.org_id == org.id)
                      .order_by(Booking.starts_at.desc()).limit(100)).all()
    from datetime import timezone as _tz
    from zoneinfo import ZoneInfo

    sast = ZoneInfo("Africa/Johannesburg")

    def local(value):
        aware = value if value.tzinfo else value.replace(tzinfo=_tz.utc)
        return aware.astimezone(sast).isoformat()

    return {"bookings": [{"id": b.id, "customer_name": b.customer_name, "customer_phone": b.customer_phone,
                          "starts_at": b.starts_at.isoformat(), "starts_at_local": local(b.starts_at),
                          "ends_at": b.ends_at.isoformat(), "status": b.status,
                          "service_id": b.service_id, "notes": b.notes}
                         for b in rows]}


@app.get("/api/bookings/availability")
def availability(day: str = Query(min_length=10, max_length=10), service_id: str | None = None,
                 org: Organization = Depends(current_org), db: Session = Depends(get_db)):
    try:
        return agent_tools.check_booking_availability(db, org.id, day, service_id)
    except agent_tools.ToolError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/bookings", status_code=201)
def add_booking(body: BookingIn, request: Request, org: Organization = Depends(current_org),
                user: User = Depends(require_writer), db: Session = Depends(get_db)):
    """A booking made from the dashboard. The customer agreed in the conversation, so it is confirmed."""
    guard.assert_same_origin(request)
    try:
        result = agent_tools.create_booking(db, org.id, body.customer_name, body.customer_phone,
                                            body.starts_at, body.service_id, body.notes,
                                            customer_confirmed=True, actor=user.email)
        agent_tools.confirm_booking(db, org.id, result["booking_id"], actor=user.email)
    except agent_tools.ToolError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    repo.audit(db, org.id, user.email, "booking.created", result["booking_id"])
    return result


@app.post("/api/bookings/{booking_id}/confirm")
def confirm(booking_id: str, request: Request, org: Organization = Depends(current_org),
            user: User = Depends(require_writer), db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    try:
        return agent_tools.confirm_booking(db, org.id, booking_id, actor=user.email)
    except agent_tools.ToolError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/bookings/{booking_id}/cancel")
def cancel(booking_id: str, request: Request, org: Organization = Depends(current_org),
           user: User = Depends(require_writer), db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    try:
        return agent_tools.cancel_booking(db, org.id, booking_id, actor=user.email)
    except agent_tools.ToolError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
