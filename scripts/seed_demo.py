"""Seed a clearly marked demo workspace so the dashboard can be looked at with real rows."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import session as dbsession
from app.db.models import (
    BusinessProfile, Conversation, ConversationMessage, Customer, Organization, User,
)


def main() -> int:
    with dbsession.session_scope() as db:
        org = Organization(name="Diepkloof Salon (demo)", slug="diepkloof-demo", is_demo=True, plan="starter")
        db.add(org)
        db.flush()
        db.add(User(org_id=org.id, email="owner@demo.nahalabs.co.za", full_name="Demo Owner", role="owner"))
        db.add(BusinessProfile(org_id=org.id, display_name="Diepkloof Salon",
                               address="12 Chris Hani Road, Diepkloof, Soweto",
                               opening_hours={"Mon-Fri": "08:00-17:00", "Sat-Sun": "closed"}))
        customer = Customer(org_id=org.id, wa_id="27821234567", profile_name="Thabo Mokoena")
        db.add(customer)
        db.flush()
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
        convo.last_message_at = customer.last_seen_at = __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc)
        print(org.id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
