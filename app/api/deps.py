"""Request dependencies: who is signed in, and may they write."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.auth import sessions
from app.db.models import Organization, User
from app.db.session import get_db

WRITER_ROLES = {"owner", "admin", "employee"}
READ_ROLES = {"owner", "admin", "employee", "viewer", "super_admin"}


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(sessions.SESSION_COOKIE, "")
    user = sessions.resolve_session(db, token)
    if user is None:
        raise HTTPException(status_code=401, detail="not signed in")
    return user


def current_org(user: User = Depends(current_user), db: Session = Depends(get_db)) -> Organization:
    org = db.get(Organization, user.org_id)
    if org is None or org.status != "active":
        raise HTTPException(status_code=403, detail="organisation is not active")
    return org


def require_writer(user: User = Depends(current_user)) -> User:
    if user.role not in WRITER_ROLES:
        raise HTTPException(status_code=403, detail="your role cannot make changes")
    return user
