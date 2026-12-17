"""Login rate limiting and same-origin checks for cookie-authenticated writes."""
from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import LoginAttempt, utcnow

MAX_FAILURES = 5
WINDOW_MINUTES = 15


def assert_not_locked(db: Session, email: str, ip: str) -> None:
    since = utcnow() - timedelta(minutes=WINDOW_MINUTES)
    failures = db.scalar(
        select(func.count()).select_from(LoginAttempt).where(
            LoginAttempt.email == email.lower(), LoginAttempt.ip == ip[:60],
            LoginAttempt.success.is_(False), LoginAttempt.created_at >= since,
        )
    ) or 0
    if failures >= MAX_FAILURES:
        raise HTTPException(status_code=429, detail="too many failed sign-in attempts, try again later")


def record_attempt(db: Session, email: str, ip: str, success: bool) -> None:
    db.add(LoginAttempt(email=email.lower()[:200], ip=ip[:60], success=success))


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def assert_same_origin(request: Request) -> None:
    """Cookie-authenticated writes must come from our own origin."""
    origin = request.headers.get("origin") or request.headers.get("referer") or ""
    if not origin:
        return  # same-origin fetches from older browsers; SameSite=Lax still applies
    host = request.headers.get("host", "")
    if host and host not in origin:
        raise HTTPException(status_code=403, detail="cross-origin request refused")
