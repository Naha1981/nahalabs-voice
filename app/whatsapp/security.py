"""Webhook authentication: the GET challenge and the X-Hub-Signature-256 check."""
from __future__ import annotations

import hashlib
import hmac


def verify_challenge(mode: str, token: str, expected: str) -> bool:
    return mode == "subscribe" and bool(expected) and hmac.compare_digest(token or "", expected)


def verify_signature(raw_body: bytes, header: str | None, app_secret: str) -> bool:
    if not header or not app_secret:
        return False
    if not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header.split("=", 1)[1], expected)
