"""The demo business used by the public voice page and by local runs."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth.passwords import hash_password
from app.db.models import (
    BusinessFaq, BusinessHours, BusinessProfile, BusinessService, KnowledgeChunk,
    KnowledgeDocument, Organization, User,
)
from app.knowledge import chunking
from app.knowledge import search as kb_search

POLICY = (
    "Braids need a R100 deposit to hold the chair.\n\n"
    "We do not do hair relaxing on a Sunday, because the shop is closed.\n\n"
    "A cancellation less than a day before the appointment loses the deposit."
)


def seed(db) -> str:
    org = Organization(name="Diepkloof Salon", slug="diepkloof-salon", plan="starter")
    db.add(org)
    db.flush()
    db.add(User(org_id=org.id, email="owner@diepkloof.example", full_name="Salon owner",
                role="owner", password_hash=hash_password("demo-salon-2026")))
    db.add(BusinessProfile(org_id=org.id, display_name="Diepkloof Salon",
                           description="A family hair salon in Diepkloof, Soweto.",
                           address="12 Chris Hani Road, Diepkloof, Soweto",
                           contact_phone="+27 11 000 0000"))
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
    doc = KnowledgeDocument(org_id=org.id, title="Salon policies", kind="policy", content=POLICY)
    db.add(doc)
    db.flush()
    chunks = chunking.split_text(POLICY)
    for ordinal, text in enumerate(chunks):
        db.add(KnowledgeChunk(org_id=org.id, document_id=doc.id, ordinal=ordinal, text=text,
                              tokens=" ".join(kb_search.tokenize(text))))
    doc.chunk_count = len(chunks)
    return org.id


if __name__ == "__main__":
    from app.db import session as dbsession
    from app.db.models import Base

    dbsession.configure("sqlite:///./data/nahalabs_voice.db")
    Base.metadata.create_all(dbsession.get_engine())
    with dbsession.session_scope() as session:
        print(seed(session))
