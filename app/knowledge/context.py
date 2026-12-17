"""Build the business context that goes into the prompt, and keep the sources for traceability."""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import BusinessProfile
from app.knowledge.search import hours_text, search_chunks, search_faqs, search_services

MAX_CONTEXT_CHARS = 4000


@dataclass
class BusinessContext:
    business_name: str
    text: str
    sources: list[dict] = field(default_factory=list)
    has_knowledge: bool = False

    def as_prompt_dict(self) -> dict:
        return {"business_name": self.business_name, "business_info": self.text}


def build(db: Session, org_id: str, query: str) -> BusinessContext:
    profile = db.scalar(select(BusinessProfile).where(BusinessProfile.org_id == org_id))
    name = (profile.display_name if profile else "") or "the business"
    lines: list[str] = []
    sources: list[dict] = []

    if profile:
        for label, value in (("Description", profile.description), ("Address", profile.address),
                             ("Phone", profile.contact_phone)):
            if value:
                lines.append(f"{label}: {value}")

    hours, hour_hits = hours_text(db, org_id)
    if hours:
        lines.append(f"Opening hours: {hours}")
        sources.extend(h.as_dict() for h in hour_hits)

    for hit in search_services(db, org_id, query):
        lines.append(f"Service: {hit.text}")
        sources.append(hit.as_dict())
    for hit in search_faqs(db, org_id, query):
        lines.append(hit.text)
        sources.append(hit.as_dict())
    for hit in search_chunks(db, org_id, query):
        lines.append(f"From {hit.label}: {hit.text}")
        sources.append(hit.as_dict())

    text = "\n".join(lines)[:MAX_CONTEXT_CHARS]
    return BusinessContext(business_name=name, text=text or "No business information has been added yet.",
                           sources=sources, has_knowledge=bool(text))
