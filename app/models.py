"""SQLAlchemy ORM models for extracted documents."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class DocumentRecord(Base):
    """Persisted record of an uploaded document and its AI-extracted data."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)

    document_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    vendor_or_sender: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    document_date: Mapped[str | None] = mapped_column(String(64), nullable=True)
    currency: Mapped[str] = mapped_column(String(16), nullable=False, default="USD")
    total_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    line_items: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)

    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    raw_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    extraction_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="openrouter"
    )
    ai_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, index=True
    )
