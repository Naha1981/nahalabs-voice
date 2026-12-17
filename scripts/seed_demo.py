"""Seed a clearly marked demo workspace so the dashboard can be looked at with real rows."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import session as dbsession
from app.auth.passwords import hash_password
from app.db.models import (
    Booking, BusinessFaq, BusinessHours, BusinessProfile, BusinessService, Conversation,
    ConversationMessage, Customer, KnowledgeChunk, KnowledgeDocument, Lead, Organization, User,
)
from app.knowledge import chunking, search as kb_search


def main() -> int:
    with dbsession.session_scope() as db:
        org = Organization(name="Diepkloof Salon (demo)", slug="diepkloof-demo", is_demo=True, plan="starter")
        db.add(org)
        db.flush()
        db.add(User(org_id=org.id, email="owner@demo.nahalabs.co.za", full_name="Demo Owner",
                    role="owner", password_hash=hash_password("demo-salon-2026")))
        db.add(BusinessProfile(org_id=org.id, display_name="Diepkloof Salon",
                               address="12 Chris Hani Road, Diepkloof, Soweto",
                               opening_hours={"Mon-Fri": "08:00-17:00", "Sat-Sun": "closed"}))
        customer = Customer(org_id=org.id, wa_id="27821234567", profile_name="Thabo Mokoena")
        db.add(customer)
        db.flush()
        for weekday in range(7):
            closed = weekday >= 5
            db.add(BusinessHours(org_id=org.id, weekday=weekday,
                                 opens_at="" if closed else "08:00",
                                 closes_at="" if closed else "17:00", is_closed=closed))
        db.add(BusinessService(org_id=org.id, name="Haircut", description="wash, cut and dry",
                               price_cents=12000, duration_minutes=45))
        db.add(BusinessService(org_id=org.id, name="Braids", description="cornrows or box braids",
                               price_cents=35000, duration_minutes=180))
        db.add(BusinessFaq(org_id=org.id, question="Do you take card?",
                           answer="Yes, we take card and cash."))
        doc = KnowledgeDocument(org_id=org.id, title="Salon policies", kind="policy",
                                content="Braids need a R100 deposit to hold the chair. "
                                        "We do not do hair relaxing on a Sunday. "
                                        "Cancellations less than a day before lose the deposit.")
        db.add(doc)
        db.flush()
        chunks = chunking.split_text(doc.content)
        for ordinal, text in enumerate(chunks):
            db.add(KnowledgeChunk(org_id=org.id, document_id=doc.id, ordinal=ordinal, text=text,
                                  tokens=" ".join(kb_search.tokenize(text))))
        doc.chunk_count = len(chunks)
        convo = Conversation(org_id=org.id, customer_id=customer.id, language="sot")
        db.add(convo)
        db.flush()
        db.add(ConversationMessage(
            org_id=org.id, conversation_id=convo.id, direction="inbound", kind="audio",
            wa_message_id="wamid.DEMO-IN", transcript="Le butsoe neng kajeno?",
        ))
        db.add(ConversationMessage(
            org_id=org.id, conversation_id=convo.id, direction="outbound", kind="audio",
            wa_message_id="wamid.DEMO-OUT", is_mock=True,
            body="Lumela! Re butsoe ka Mantaha ho fihla ka Labohlano, ka hora ea borobeli hoseng "
                 "ho fihla ka hora ea bohlano mantsiboea. Re ka u thusa ka eng?",
        ))
        db.add(Lead(org_id=org.id, customer_id=customer.id, name="Thabo Mokoena",
                    phone="27821234567", interest="braids for a wedding on Saturday"))
        import datetime as _dt
        starts = _dt.datetime(2026, 12, 21, 9, 0, tzinfo=_dt.timezone(_dt.timedelta(hours=2)))
        db.add(Booking(org_id=org.id, customer_id=customer.id, customer_name="Thabo Mokoena",
                       customer_phone="27821234567",
                       starts_at=starts.astimezone(_dt.timezone.utc),
                       ends_at=(starts + _dt.timedelta(minutes=45)).astimezone(_dt.timezone.utc),
                       status="confirmed", created_by="owner@demo.nahalabs.co.za"))
        convo.last_message_at = customer.last_seen_at = __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc)
        print(org.id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
