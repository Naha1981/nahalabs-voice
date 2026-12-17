"""Engine and session helpers. The engine is built lazily so tests can point at a temp database."""
from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

_engine = None
_sessionmaker: sessionmaker | None = None


def configure(url: str) -> None:
    """Point the application at a different database (used by tests)."""
    global _engine, _sessionmaker
    _engine = None
    _sessionmaker = None
    settings.database_url = url
    get_engine()


def get_engine():
    global _engine
    if _engine is None:
        url = settings.database_url
        if url.startswith("sqlite"):
            from sqlalchemy.pool import NullPool

            # NullPool keeps no idle handles, so a second writer never waits on a pooled lock.
            _engine = create_engine(
                url, connect_args={"check_same_thread": False, "timeout": 30},
                poolclass=NullPool, future=True,
            )
        else:
            _engine = create_engine(url, future=True)
    return _engine


def get_sessionmaker() -> sessionmaker:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = sessionmaker(bind=get_engine(), expire_on_commit=False, class_=Session)
    return _sessionmaker


def get_db():
    """FastAPI dependency: one session per request, committed on success."""
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope():
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
