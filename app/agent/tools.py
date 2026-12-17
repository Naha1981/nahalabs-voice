"""Structured tools for the AI employee.

Every tool takes an org_id, validates its own arguments, and refuses rather than guessing.
A booking is only written when the customer has explicitly confirmed it, and the row is
committed before any confirmation message is sent.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Booking, BookingEvent, BusinessHours, BusinessService, Customer, Lead, LeadEvent,
)
from app.knowledge import search as kb

SAST = ZoneInfo("Africa/Johannesburg")
SLOT_STEP_MINUTES = 30


class ToolError(RuntimeError):
    """A tool refused. The message is safe to speak to the customer."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _local_now() -> datetime:
    return datetime.now(SAST)


def get_business_hours(db: Session, org_id: str) -> dict:
    rows = db.scalars(select(BusinessHours).where(BusinessHours.org_id == org_id)
                      .order_by(BusinessHours.weekday)).all()
    if not rows:
        return {"known": False, "days": [], "timezone": "Africa/Johannesburg"}
    return {
        "known": True,
        "timezone": "Africa/Johannesburg",
        "days": [{"weekday": r.weekday, "opens_at": r.opens_at, "closes_at": r.closes_at,
                  "is_closed": r.is_closed} for r in rows],
    }


def search_knowledge_base(db: Session, org_id: str, query: str, limit: int = 4) -> dict:
    if not query or len(query.strip()) < 2:
        raise ToolError("empty_query", "the question was empty")
    hits = kb.search_chunks(db, org_id, query, limit)
    faqs = kb.search_faqs(db, org_id, query, 2)
    services = [h for h in kb.search_services(db, org_id, query) if h.score > 0][:3]
    results = [h.as_dict() | {"text": h.text} for h in hits + faqs + services]
    return {"query": query, "results": results, "found": bool(results)}


def get_service_information(db: Session, org_id: str, name: str = "") -> dict:
    rows = db.scalars(select(BusinessService).where(BusinessService.org_id == org_id,
                                                   BusinessService.is_active.is_(True))).all()
    if not rows:
        raise ToolError("no_services", "this business has not listed any services yet")
    if name:
        needle = name.strip().lower()
        rows = [r for r in rows if needle in r.name.lower()] or rows
    return {"services": [{"id": r.id, "name": r.name, "description": r.description,
                          "price_cents": r.price_cents, "duration_minutes": r.duration_minutes}
                         for r in rows]}


def _hours_for(db: Session, org_id: str, weekday: int) -> BusinessHours | None:
    return db.scalar(select(BusinessHours).where(BusinessHours.org_id == org_id,
                                                 BusinessHours.weekday == weekday))


def check_booking_availability(db: Session, org_id: str, day: str, service_id: str | None = None,
                               limit: int = 6) -> dict:
    try:
        target = date.fromisoformat(day)
    except ValueError as exc:
        raise ToolError("bad_date", "the date must look like 2026-12-20") from exc
    hours = _hours_for(db, org_id, target.weekday())
    if hours is None or hours.is_closed:
        return {"date": day, "open": False, "slots": []}
    duration = 45
    if service_id:
        service = db.get(BusinessService, service_id)
        if service is not None and service.org_id != org_id:
            raise ToolError("not_found", "that service is not on this business")
        if service is not None and service.duration_minutes:
            duration = service.duration_minutes
    try:
        opens = time.fromisoformat(hours.opens_at)
        closes = time.fromisoformat(hours.closes_at)
    except ValueError:
        return {"date": day, "open": False, "slots": []}

    # Day bounds in UTC, because that is how bookings are stored.
    day_start = datetime.combine(target, time(0), tzinfo=SAST).astimezone(timezone.utc)
    day_end = datetime.combine(target, time(23, 59, 59), tzinfo=SAST).astimezone(timezone.utc)
    existing = db.scalars(select(Booking).where(
        Booking.org_id == org_id, Booking.status != "cancelled",
        Booking.starts_at >= day_start, Booking.starts_at <= day_end)).all()

    def _as_sast(value: datetime) -> datetime:
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(SAST)

    taken = [(_as_sast(b.starts_at), _as_sast(b.ends_at)) for b in existing]

    slots = []
    cursor = datetime.combine(target, opens, tzinfo=SAST)
    end_of_day = datetime.combine(target, closes, tzinfo=SAST)
    now = _local_now()
    while cursor + timedelta(minutes=duration) <= end_of_day:
        overlaps = any(cursor < end and cursor + timedelta(minutes=duration) > start
                       for start, end in taken)
        if not overlaps and cursor > now:
            slots.append(cursor.isoformat())
        cursor += timedelta(minutes=SLOT_STEP_MINUTES)
    return {"date": day, "open": True, "duration_minutes": duration, "slots": slots[:limit]}


def create_booking(db: Session, org_id: str, customer_name: str, customer_phone: str,
                   starts_at: str, service_id: str | None = None, notes: str = "",
                   customer_confirmed: bool = False, conversation_id: str | None = None,
                   actor: str = "agent") -> dict:
    if not customer_confirmed:
        raise ToolError("needs_confirmation",
                        "the customer has not confirmed this time yet, so nothing was booked")
    if not customer_name.strip():
        raise ToolError("missing_name", "the customer's name is needed before booking")
    try:
        start = datetime.fromisoformat(starts_at)
    except ValueError as exc:
        raise ToolError("bad_time", "the time must look like 2026-12-20T09:00:00+02:00") from exc
    if start.tzinfo is None:
        start = start.replace(tzinfo=SAST)
    start = start.astimezone(SAST)
    if start <= _local_now():
        raise ToolError("past", "that time has already passed")

    hours = _hours_for(db, org_id, start.weekday())
    if hours is None or hours.is_closed:
        raise ToolError("closed", "the business is closed that day")
    if not (time.fromisoformat(hours.opens_at) <= start.time() <= time.fromisoformat(hours.closes_at)):
        raise ToolError("outside_hours", "that time is outside opening hours")

    duration = 45
    if service_id:
        service = db.get(BusinessService, service_id)
        if service is None or service.org_id != org_id:
            raise ToolError("not_found", "that service is not on this business")
        duration = service.duration_minutes or duration
    end = start + timedelta(minutes=duration)

    # Compare and store in UTC: a SAST-aware value and a UTC-aware value do not compare
    # correctly once SQLite has written them as strings.
    start_utc, end_utc = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    clash = db.scalar(select(Booking).where(
        Booking.org_id == org_id, Booking.status != "cancelled",
        Booking.starts_at < end_utc, Booking.ends_at > start_utc))
    if clash is not None:
        raise ToolError("taken", "that time is already booked, offer another one")

    customer = db.scalar(select(Customer).where(Customer.org_id == org_id,
                                               Customer.wa_id == customer_phone))
    booking = Booking(org_id=org_id, customer_id=customer.id if customer else None,
                      conversation_id=conversation_id, service_id=service_id,
                      customer_name=customer_name.strip(), customer_phone=customer_phone,
                      starts_at=start_utc, ends_at=end_utc,
                      status="pending", notes=notes, created_by=actor)
    db.add(booking)
    db.flush()
    db.add(BookingEvent(org_id=org_id, booking_id=booking.id, kind="created",
                        detail=f"{start.isoformat()} for {customer_name.strip()}", actor=actor))
    return {"booking_id": booking.id, "starts_at": start.isoformat(), "ends_at": end.isoformat(),
            "status": booking.status, "service_id": service_id, "duration_minutes": duration}


def confirm_booking(db: Session, org_id: str, booking_id: str, actor: str = "agent") -> dict:
    booking = db.get(Booking, booking_id)
    if booking is None or booking.org_id != org_id:
        raise ToolError("not_found", "that booking is not on this business")
    if booking.status == "cancelled":
        raise ToolError("cancelled", "that booking was cancelled")
    booking.status = "confirmed"
    booking.confirmed_at = datetime.now(timezone.utc)
    db.add(BookingEvent(org_id=org_id, booking_id=booking.id, kind="confirmed",
                        detail="confirmed after the row was stored", actor=actor))
    return {"booking_id": booking.id, "status": booking.status}


def cancel_booking(db: Session, org_id: str, booking_id: str, reason: str = "",
                   actor: str = "agent") -> dict:
    booking = db.get(Booking, booking_id)
    if booking is None or booking.org_id != org_id:
        raise ToolError("not_found", "that booking is not on this business")
    booking.status = "cancelled"
    db.add(BookingEvent(org_id=org_id, booking_id=booking.id, kind="cancelled",
                        detail=reason, actor=actor))
    return {"booking_id": booking.id, "status": booking.status}


def create_customer_lead(db: Session, org_id: str, interest: str, name: str = "", phone: str = "",
                         customer_id: str | None = None, conversation_id: str | None = None,
                         actor: str = "agent") -> dict:
    if not interest.strip():
        raise ToolError("missing_interest", "there is nothing to record as a lead")
    lead = Lead(org_id=org_id, customer_id=customer_id, conversation_id=conversation_id,
                name=name.strip(), phone=phone.strip(), interest=interest.strip())
    db.add(lead)
    db.flush()
    db.add(LeadEvent(org_id=org_id, lead_id=lead.id, kind="created", detail=interest.strip(), actor=actor))
    return {"lead_id": lead.id, "status": lead.status}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    callable: str


TOOL_SPECS = [
    ToolSpec("get_business_hours", "The business's real opening hours.", "get_business_hours"),
    ToolSpec("search_knowledge_base", "Search this business's own documents, answers and services.", "search_knowledge_base"),
    ToolSpec("get_service_information", "Prices and durations for the business's services.", "get_service_information"),
    ToolSpec("check_booking_availability", "Real free slots for a date.", "check_booking_availability"),
    ToolSpec("create_booking", "Store a booking. Needs the customer's explicit confirmation.", "create_booking"),
    ToolSpec("create_customer_lead", "Record what a customer is interested in.", "create_customer_lead"),
]
