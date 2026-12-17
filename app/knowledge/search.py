"""Retrieval over one business's own knowledge.

Lexical BM25 for now: no embedding model is needed, nothing leaves the machine, and a shop with a
few hundred chunks retrieves in milliseconds. The interface takes a query and an org_id, so an
embedding provider can replace the scoring without touching the callers.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import BusinessFaq, BusinessHours, BusinessService, KnowledgeChunk, KnowledgeDocument

K1 = 1.5
B = 0.75
STOPWORDS = {
    "le", "ka", "ho", "ya", "wa", "ba", "ke", "a", "e", "o", "re", "ha", "se", "the", "and", "of",
    "is", "are", "to", "in", "for", "on", "at", "do", "you", "we", "i", "it", "my", "your",
}
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-zA-Z0-9']+", (text or "").lower())
    return [w for w in words if len(w) > 1 and w not in STOPWORDS]


@dataclass
class Hit:
    source_type: str
    source_id: str
    label: str
    text: str
    score: float

    def as_dict(self) -> dict:
        return {"type": self.source_type, "id": self.source_id, "label": self.label,
                "score": round(self.score, 3)}


def search_chunks(db: Session, org_id: str, query: str, limit: int = 4) -> list[Hit]:
    rows = db.execute(
        select(KnowledgeChunk, KnowledgeDocument.title)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(KnowledgeChunk.org_id == org_id)
    ).all()
    if not rows:
        return []
    query_terms = tokenize(query)
    if not query_terms:
        return []
    docs = [(row[0], row[1], Counter(tokenize(row[0].tokens or row[0].text))) for row in rows]
    lengths = [sum(tf.values()) for _, _, tf in docs]
    avgdl = sum(lengths) / len(lengths) if lengths else 1.0
    df = Counter()
    for _, _, tf in docs:
        for term in set(query_terms):
            if tf.get(term):
                df[term] += 1
    n = len(docs)
    scored: list[Hit] = []
    for (chunk, title, tf), dl in zip(docs, lengths):
        score = 0.0
        for term in query_terms:
            f = tf.get(term, 0)
            if not f:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * (f * (K1 + 1)) / (f + K1 * (1 - B + B * dl / (avgdl or 1.0)))
        if score > 0:
            scored.append(Hit("document", chunk.id, f"{title} (part {chunk.ordinal + 1})", chunk.text, score))
    scored.sort(key=lambda h: h.score, reverse=True)
    return scored[:limit]


def search_faqs(db: Session, org_id: str, query: str, limit: int = 3) -> list[Hit]:
    terms = set(tokenize(query))
    if not terms:
        return []
    hits = []
    for faq in db.scalars(select(BusinessFaq).where(BusinessFaq.org_id == org_id,
                                                    BusinessFaq.is_active.is_(True))).all():
        overlap = len(terms & set(tokenize(f"{faq.question} {faq.answer}")))
        if overlap:
            hits.append(Hit("faq", faq.id, faq.question, f"Q: {faq.question}\nA: {faq.answer}", float(overlap)))
    hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:limit]


def search_services(db: Session, org_id: str, query: str, limit: int = 20) -> list[Hit]:
    terms = set(tokenize(query))
    hits = []
    for svc in db.scalars(select(BusinessService).where(BusinessService.org_id == org_id,
                                                       BusinessService.is_active.is_(True))).all():
        price = "price on request" if svc.price_cents is None else f"R{svc.price_cents / 100:.2f}"
        duration = f", {svc.duration_minutes} min" if svc.duration_minutes else ""
        text = f"{svc.name}: {price}{duration}. {svc.description}".strip()
        overlap = len(terms & set(tokenize(f"{svc.name} {svc.description}")))
        hits.append(Hit("service", svc.id, svc.name, text, float(overlap)))
    hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:limit]


def hours_text(db: Session, org_id: str) -> tuple[str, list[Hit]]:
    rows = db.scalars(select(BusinessHours).where(BusinessHours.org_id == org_id)
                      .order_by(BusinessHours.weekday)).all()
    if not rows:
        return "", []
    parts, sources = [], []
    for row in rows:
        day = WEEKDAYS[row.weekday] if 0 <= row.weekday < 7 else str(row.weekday)
        if row.is_closed:
            parts.append(f"{day}: closed")
        else:
            parts.append(f"{day}: {row.opens_at}-{row.closes_at}")
        sources.append(Hit("hours", row.id, day, parts[-1], 0.0))
    return "; ".join(parts), sources
