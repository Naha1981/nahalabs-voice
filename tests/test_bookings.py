"""Bookings and leads: real availability, no booking without confirmation, no cross-tenant access."""
import pytest

from app.agent import tools
from app.db import session as dbsession
from app.db.models import Booking, BookingEvent, BusinessHours, BusinessService

MONDAY = "2026-12-21"  # a Monday, after the seeded week
SUNDAY = "2026-12-20"


def _open_week(db, org_id):
    for weekday in range(7):
        closed = weekday >= 5
        db.add(BusinessHours(org_id=org_id, weekday=weekday, opens_at="" if closed else "08:00",
                             closes_at="" if closed else "17:00", is_closed=closed))


def _service(db, org_id):
    service = BusinessService(org_id=org_id, name="Haircut", price_cents=12000, duration_minutes=45)
    db.add(service)
    db.flush()
    return service


def test_availability_uses_the_business_hours(app_env):
    with dbsession.session_scope() as db:
        _open_week(db, app_env["org_id"])
        service = _service(db, app_env["org_id"])
        result = tools.check_booking_availability(db, app_env["org_id"], MONDAY, service.id)
    assert result["open"] is True
    assert result["duration_minutes"] == 45
    assert result["slots"] and result["slots"][0].startswith("2026-12-21T08:00")


def test_closed_day_has_no_slots(app_env):
    with dbsession.session_scope() as db:
        _open_week(db, app_env["org_id"])
        result = tools.check_booking_availability(db, app_env["org_id"], SUNDAY)
    assert result["open"] is False
    assert result["slots"] == []


def test_a_booking_needs_the_customer_to_confirm_first(app_env):
    with dbsession.session_scope() as db:
        _open_week(db, app_env["org_id"])
        with pytest.raises(tools.ToolError) as excinfo:
            tools.create_booking(db, app_env["org_id"], "Thabo", "27821234567",
                                 f"{MONDAY}T09:00:00+02:00")
        assert excinfo.value.code == "needs_confirmation"
    with dbsession.session_scope() as db:
        assert db.query(Booking).count() == 0


def test_booking_outside_hours_is_refused(app_env):
    with dbsession.session_scope() as db:
        _open_week(db, app_env["org_id"])
        with pytest.raises(tools.ToolError) as excinfo:
            tools.create_booking(db, app_env["org_id"], "Thabo", "27821234567",
                                 f"{MONDAY}T19:00:00+02:00", customer_confirmed=True)
        assert excinfo.value.code == "outside_hours"


def test_double_booking_the_same_slot_is_refused(app_env):
    with dbsession.session_scope() as db:
        _open_week(db, app_env["org_id"])
        first = tools.create_booking(db, app_env["org_id"], "Thabo", "27821234567",
                                     f"{MONDAY}T09:00:00+02:00", customer_confirmed=True)
        assert first["status"] == "pending"
    with dbsession.session_scope() as db:
        with pytest.raises(tools.ToolError) as excinfo:
            tools.create_booking(db, app_env["org_id"], "Naledi", "27820000000",
                                 f"{MONDAY}T09:15:00+02:00", customer_confirmed=True)
        assert excinfo.value.code == "taken"


def test_confirm_and_cancel_write_history(app_env):
    with dbsession.session_scope() as db:
        _open_week(db, app_env["org_id"])
        created = tools.create_booking(db, app_env["org_id"], "Thabo", "27821234567",
                                       f"{MONDAY}T10:00:00+02:00", customer_confirmed=True)
        booking_id = created["booking_id"]
    with dbsession.session_scope() as db:
        assert tools.confirm_booking(db, app_env["org_id"], booking_id)["status"] == "confirmed"
    with dbsession.session_scope() as db:
        assert tools.cancel_booking(db, app_env["org_id"], booking_id, "changed plans")["status"] == "cancelled"
        kinds = [e.kind for e in db.query(BookingEvent).order_by(BookingEvent.created_at).all()]
        assert kinds == ["created", "confirmed", "cancelled"]


def test_one_business_cannot_touch_another_business_booking(app_env):
    with dbsession.session_scope() as db:
        _open_week(db, app_env["org_id"])
        created = tools.create_booking(db, app_env["org_id"], "Thabo", "27821234567",
                                       f"{MONDAY}T11:00:00+02:00", customer_confirmed=True)
    with dbsession.session_scope() as db:
        with pytest.raises(tools.ToolError) as excinfo:
            tools.confirm_booking(db, app_env["other_org_id"], created["booking_id"])
        assert excinfo.value.code == "not_found"


def test_leads_are_recorded(app_env):
    with dbsession.session_scope() as db:
        lead = tools.create_customer_lead(db, app_env["org_id"], "asked about braids for a wedding",
                                          "Thabo", "27821234567")
        assert lead["status"] == "new"


def test_endpoints_need_a_writer_and_a_session(app_env, signed_in):
    with dbsession.session_scope() as db:
        _open_week(db, app_env["org_id"])
    assert signed_in.post("/api/leads", json={"interest": "braids"}).status_code == 201
    assert signed_in.get("/api/leads").json()["leads"][0]["interest"] == "braids"
    created = signed_in.post("/api/bookings", json={
        "customer_name": "Thabo", "customer_phone": "27821234567",
        "starts_at": f"{MONDAY}T12:00:00+02:00"})
    assert created.status_code == 201, created.text
    booking_id = created.json()["booking_id"]
    assert signed_in.get("/api/bookings").json()["bookings"][0]["status"] == "confirmed"
    assert signed_in.post(f"/api/bookings/{booking_id}/cancel").status_code == 200
    availability = signed_in.get("/api/bookings/availability", params={"day": MONDAY}).json()
    assert availability["open"] is True


def test_a_booked_slot_disappears_from_availability(app_env):
    """Regression: the day lookup compared SAST bounds against UTC rows and offered taken slots."""
    with dbsession.session_scope() as db:
        _open_week(db, app_env["org_id"])
        tools.create_booking(db, app_env["org_id"], "Thabo", "27821234567",
                             f"{MONDAY}T09:00:00+02:00", customer_confirmed=True)
    with dbsession.session_scope() as db:
        slots = tools.check_booking_availability(db, app_env["org_id"], MONDAY, limit=10)["slots"]
    assert not any(s.startswith(f"{MONDAY}T09:") for s in slots), slots
    assert any(s.startswith(f"{MONDAY}T10:00") for s in slots)
