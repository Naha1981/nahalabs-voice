"""Split business documents into retrievable chunks. Sentence-aware, no external service."""
from __future__ import annotations

import re

MAX_CHARS = 700
MIN_CHARS = 40


def split_text(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    text = re.sub(r"\r\n?", "\n", (text or "").strip())
    if not text:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= max_chars:
            chunks.append(paragraph)
            continue
        sentences = re.split(r"(?<=[.!?])\s+", paragraph)
        current = ""
        for sentence in sentences:
            if not current:
                current = sentence
            elif len(current) + 1 + len(sentence) <= max_chars:
                current = f"{current} {sentence}"
            else:
                chunks.append(current)
                current = sentence
        if current:
            chunks.append(current)
    return [c for c in chunks if len(c) >= MIN_CHARS] or ([text] if text else [])
