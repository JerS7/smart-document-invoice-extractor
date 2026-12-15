"""Pydantic schemas for request validation, AI structured output, and API responses."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DocumentType = Literal["Invoice", "Receipt", "Contract", "General"]


def _coerce_float(value: Any, default: float = 0.0) -> float:
    """Safely parse numbers from float, int, or formatted currency strings."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return default
        # Keep digits, minus, dots, and commas
        cleaned = re.sub(r"[^\d,.\-]", "", cleaned)
        if not cleaned or cleaned in {"-", ".", ","}:
            return default
        # Handle European/Indonesian thousand/decimal separators intelligently
        if "," in cleaned and "." in cleaned:
            if cleaned.rfind(",") > cleaned.rfind("."):
                # e.g. 1.250.000,50 -> 1250000.50
                cleaned = cleaned.replace(".", "").replace(",", ".")
            else:
                # e.g. 1,250,000.50 -> 1250000.50
                cleaned = cleaned.replace(",", "")
        elif "," in cleaned:
            parts = cleaned.split(",")
            if len(parts[-1]) == 3 and len(parts) >= 2:
                cleaned = cleaned.replace(",", "")
            else:
                cleaned = cleaned.replace(",", ".")
        elif cleaned.count(".") > 1:
            # e.g. Rp 1.500.000 -> 1500000
            cleaned = cleaned.replace(".", "")

        try:
            return float(cleaned)
        except ValueError:
            return default
    return default


class LineItem(BaseModel):
    """Single itemized entry extracted from an invoice, receipt, or contract."""

    description: str = Field(default="Unspecified Item", min_length=1)
    qty: float = Field(default=1.0)
    unit_price: float = Field(default=0.0)
    line_total: float = Field(default=0.0)

    @model_validator(mode="before")
    @classmethod
    def normalize_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        normalized = dict(data)

        # Map common LLM key variations for description
        desc = (
            normalized.get("description")
            or normalized.get("deskripsi")
            or normalized.get("item")
            or normalized.get("name")
            or "Unspecified Item"
        )
        normalized["description"] = str(desc).strip() or "Unspecified Item"

        # Map common LLM key variations for qty
        raw_qty = (
            normalized.get("qty")
            if "qty" in normalized
            else normalized.get("quantity", normalized.get("jumlah", 1.0))
        )
        qty_val = _coerce_float(raw_qty, default=1.0)
        if qty_val == 0:
            qty_val = 1.0
        normalized["qty"] = qty_val

        # Map common LLM key variations for unit_price / price
        raw_price = (
            normalized.get("unit_price")
            if "unit_price" in normalized
            else normalized.get(
                "price",
                normalized.get("harga", normalized.get("amount", 0.0)),
            )
        )
        price_val = _coerce_float(raw_price, default=0.0)
        normalized["unit_price"] = price_val

        raw_total = normalized.get("line_total", normalized.get("total", normalized.get("subtotal")))
        if raw_total is not None:
            normalized["line_total"] = round(_coerce_float(raw_total, qty_val * price_val), 2)
        else:
            normalized["line_total"] = round(qty_val * price_val, 2)

        return normalized


class ExtractedDocumentData(BaseModel):
    """Structured output schema produced by OpenRouter AI or fallback extractor."""

    document_type: DocumentType = "General"
    vendor_or_sender: str = Field(default="Unknown Sender")
    document_date: str | None = Field(default=None)
    currency: str = Field(default="USD")
    total_amount: float = Field(default=0.0)
    line_items: list[LineItem] = Field(default_factory=list)
    summary: str = Field(default="No summary available.")

    @field_validator("document_type", mode="before")
    @classmethod
    def normalize_document_type(cls, value: Any) -> DocumentType:
        if not value:
            return "General"
        lowered = str(value).strip().lower()
        if any(k in lowered for k in ("invoice", "faktur", "tagihan", "bill")):
            return "Invoice"
        if any(k in lowered for k in ("receipt", "struk", "kwitansi", "kuitansi")):
            return "Receipt"
        if any(k in lowered for k in ("contract", "kontrak", "agreement", "perjanjian", "mou")):
            return "Contract"
        return "General"

    @field_validator("vendor_or_sender", mode="before")
    @classmethod
    def clean_vendor(cls, value: Any) -> str:
        text = str(value or "").strip()
        return text[:255] if text else "Unknown Sender"

    @field_validator("document_date", mode="before")
    @classmethod
    def clean_date(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        if not text or text.lower() in {"null", "none", "n/a", "unknown", "-"}:
            return None
        return text[:64]

    @field_validator("currency", mode="before")
    @classmethod
    def clean_currency(cls, value: Any) -> str:
        if not value:
            return "USD"
        text = str(value).strip().upper()
        symbol_map = {
            "$": "USD",
            "US$": "USD",
            "RP": "IDR",
            "IDR": "IDR",
            "€": "EUR",
            "£": "GBP",
            "¥": "JPY",
            "S$": "SGD",
        }
        if text in symbol_map:
            return symbol_map[text]
        cleaned = re.sub(r"[^A-Z]", "", text)
        return (cleaned[:10] if cleaned else "USD")

    @field_validator("total_amount", mode="before")
    @classmethod
    def clean_total_amount(cls, value: Any) -> float:
        return round(_coerce_float(value, default=0.0), 2)

    @field_validator("line_items", mode="before")
    @classmethod
    def clean_line_items(cls, value: Any) -> list[Any]:
        if not isinstance(value, list):
            return []
        return [item for item in value if isinstance(item, (dict, LineItem))]

    @field_validator("summary", mode="before")
    @classmethod
    def clean_summary(cls, value: Any) -> str:
        text = str(value or "").strip()
        return text if text else "Document processed successfully."

    @model_validator(mode="after")
    def reconcile_total_if_missing(self) -> ExtractedDocumentData:
        if self.total_amount == 0.0 and self.line_items:
            self.total_amount = round(
                sum(item.line_total for item in self.line_items), 2
            )
        return self


class DocumentSummaryResponse(BaseModel):
    """Compact representation used for the history list view."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    file_type: str
    document_type: str
    vendor_or_sender: str
    document_date: str | None
    currency: str
    total_amount: float
    line_items_count: int
    summary: str
    extraction_mode: str
    ai_model: str | None
    created_at: datetime


class DocumentDetailResponse(BaseModel):
    """Detailed representation of an extracted document including line items and raw JSON."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    file_type: str
    document_type: str
    vendor_or_sender: str
    document_date: str | None
    currency: str
    total_amount: float
    line_items: list[LineItem]
    summary: str
    raw_text: str
    raw_json: dict[str, Any]
    extraction_mode: str
    ai_model: str | None
    created_at: datetime


class DocumentListResponse(BaseModel):
    """Paginated/filtered document list response."""

    total: int
    items: list[DocumentSummaryResponse]


class SampleFileInfo(BaseModel):
    """Metadata for a bundled sample document."""

    filename: str
    label: str
    description: str
    file_type: str


class HealthResponse(BaseModel):
    """System & AI integration status payload."""

    status: str
    app_name: str
    version: str
    ai_mode: Literal["openrouter", "mock_fallback"]
    configured_model: str
    mock_fallback_enabled: bool
    database_backend: Literal["sqlite", "postgresql", "other"]
