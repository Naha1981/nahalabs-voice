"""Register, sign in, sign out, and who am I."""
from __future__ import annotations

import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import BusinessProfile, Organization, User
from app.db.session import get_db
from app.auth import guard, sessions
from app.auth.passwords import WeakPassword, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterIn(BaseModel):
    email: str = Field(min_length=5, max_length=200)
    password: str = Field(min_length=10, max_length=200)
    full_name: str = Field(default="", max_length=200)
    business_name: str = Field(min_length=1, max_length=200)


class LoginIn(BaseModel):
    email: str = Field(min_length=5, max_length=200)
    password: str = Field(min_length=1, max_length=200)


def _slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "business"
    return f"{base}-{secrets.token_hex(3)}"


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        sessions.SESSION_COOKIE, token, max_age=sessions.SESSION_HOURS * 3600,
        httponly=True, samesite="lax", secure=settings.cookie_secure, path="/",
    )


@router.post("/register")
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    email = body.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="that email is already registered")
    try:
        password_hash = hash_password(body.password)
    except WeakPassword as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    org = Organization(name=body.business_name.strip(), slug=_slug(body.business_name), plan="trial")
    db.add(org)
    db.flush()
    db.add(BusinessProfile(org_id=org.id, display_name=org.name))
    user = User(org_id=org.id, email=email, full_name=body.full_name.strip(),
                role="owner", password_hash=password_hash)
    db.add(user)
    db.flush()
    token, _ = sessions.create_session(db, user, guard.client_ip(request),
                                       request.headers.get("user-agent", ""))
    _set_cookie(response, token)
    return {"user": {"id": user.id, "email": user.email, "role": user.role},
            "organisation": {"id": org.id, "name": org.name, "plan": org.plan}}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    email = body.email.strip().lower()
    ip = guard.client_ip(request)
    guard.assert_not_locked(db, email, ip)
    user = db.scalar(select(User).where(User.email == email))
    ok = bool(user and user.is_active and verify_password(body.password, user.password_hash))
    guard.record_attempt(db, email, ip, ok)
    if not ok:
        # Commit the failed attempt before raising: a rollback would erase the rate-limit record.
        db.commit()
        # One message for a wrong email and a wrong password: never confirm which.
        raise HTTPException(status_code=401, detail="email or password is wrong")
    token, _ = sessions.create_session(db, user, ip, request.headers.get("user-agent", ""))
    _set_cookie(response, token)
    org = db.get(Organization, user.org_id)
    return {"user": {"id": user.id, "email": user.email, "role": user.role, "full_name": user.full_name},
            "organisation": {"id": org.id, "name": org.name, "plan": org.plan, "is_demo": org.is_demo}}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    guard.assert_same_origin(request)
    token = request.cookies.get(sessions.SESSION_COOKIE, "")
    if token:
        sessions.revoke_session(db, token)
    response.delete_cookie(sessions.SESSION_COOKIE, path="/")
    return {"signed_out": True}


@router.get("/me")
def me(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get(sessions.SESSION_COOKIE, "")
    user = sessions.resolve_session(db, token)
    if user is None:
        raise HTTPException(status_code=401, detail="not signed in")
    org = db.get(Organization, user.org_id)
    return {"user": {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role},
            "organisation": {"id": org.id, "name": org.name, "plan": org.plan, "is_demo": org.is_demo}}
