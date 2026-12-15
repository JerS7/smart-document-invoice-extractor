"""SQLAlchemy database engine and session management (SQLite & PostgreSQL ready)."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Base declarative class for ORM models."""


def _ensure_sqlite_directory(database_url: str) -> None:
    """Ensure parent directory exists for file-based SQLite URLs."""
    if not database_url.startswith("sqlite:///") or database_url == "sqlite:///:memory:":
        return
    raw_path = database_url.removeprefix("sqlite:///")
    # Strip query params if any
    raw_path = raw_path.split("?", 1)[0]
    if not raw_path or raw_path == ":memory:":
        return
    db_file = Path(raw_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)


def build_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine compatible with both SQLite and PostgreSQL."""
    settings = get_settings()
    url = database_url or settings.normalized_database_url
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)

    if url.startswith("sqlite"):
        _ensure_sqlite_directory(url)
        return create_engine(
            url,
            connect_args={"check_same_thread": False},
        )

    return create_engine(
        url,
        pool_pre_ping=True,
    )


engine = build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db() -> None:
    """Create database tables if they do not already exist."""
    from app import models  # noqa: F401 - ensure models are registered on Base

    Base.metadata.create_all(bind=engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
