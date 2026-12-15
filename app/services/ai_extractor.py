"""OpenRouter AI structured extraction service with deterministic heuristic mock fallback."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from app.config import Settings, get_settings
from app.schemas import ExtractedDocumentData, LineItem, _coerce_float

logger = logging.getLogger(__name__)

MAX_PROMPT_CHARS = 24_000

SYSTEM_PROMPT = """You are an expert financial and legal document data extractor.
Analyze the provided document text and return ONLY a valid JSON object matching this exact schema (no markdown fences, no commentary):

{
  "document_type": "Invoice" | "Receipt" | "Contract" | "General",
  "vendor_or_sender": "string (company, merchant, or sender name)",
  "document_date": "string in YYYY-MM-DD format if identifiable, otherwise original date string or null",
  "currency": "3-letter ISO currency code such as USD, IDR, EUR, GBP, SGD",
  "total_amount": 0.0,
  "line_items": [
    {
      "description": "item or service description",
      "qty": 1.0,
      "unit_price": 0.0,
      "line_total": 0.0
    }
  ],
  "summary": "A clear, concise 2-3 sentence summary of the document purpose, key parties, and financial obligations."
}

Rules:
1. Classify `document_type` strictly into one of: "Invoice", "Receipt", "Contract", or "General".
2. Ensure `total_amount`, `qty`, `unit_price`, and `line_total` are numeric JSON numbers (not strings with currency symbols).
3. If no line items exist (for example, a general memo), return an empty array `[]` for `line_items`.
4. Always write `summary` in 2 to 3 informative sentences.
"""


class AIExtractionError(RuntimeError):
    """Raised when AI extraction fails and fallback mode is disabled."""


@dataclass
class ExtractionResult:
    """Envelope holding validated structured data and provenance metadata."""

    data: ExtractedDocumentData
    raw_json: dict[str, Any]
    extraction_mode: Literal["openrouter", "mock_fallback"]
    ai_model: str


def _parse_llm_json(raw_content: str) -> dict[str, Any]:
    """Robustly parse JSON object from an LLM completion response."""
    cleaned = raw_content.strip()
    if not cleaned:
        raise ValueError("LLM returned an empty response.")

    # Strip markdown code fences if present
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Fallback: locate outermost JSON object braces
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = cleaned[start : end + 1]
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("Could not parse a valid JSON object from AI output.")


async def extract_document_data(
    document_text: str,
    filename: str = "",
    settings: Settings | None = None,
) -> ExtractionResult:
    """
    Extract structured fields from raw document text using OpenRouter API,
    or gracefully fall back to heuristic mock extraction when configured.
    """
    cfg = settings or get_settings()

    if cfg.force_mock_ai:
        logger.info("FORCE_MOCK_AI enabled; using heuristic mock extractor for '%s'.", filename)
        return extract_with_mock_heuristics(document_text, filename=filename)

    if not cfg.has_valid_api_key:
        if cfg.enable_mock_fallback:
            logger.info(
                "OPENROUTER_API_KEY not configured; falling back to heuristic mock extractor for '%s'.",
                filename,
            )
            return extract_with_mock_heuristics(document_text, filename=filename)
        raise AIExtractionError(
            "OPENROUTER_API_KEY is not configured and ENABLE_MOCK_FALLBACK is false."
        )

    try:
        return await _call_openrouter(document_text, filename=filename, settings=cfg)
    except Exception as exc:
        logger.warning("OpenRouter extraction failed for '%s': %s", filename, exc)
        if cfg.enable_mock_fallback:
            logger.info("Falling back to heuristic mock extractor after OpenRouter error.")
            return extract_with_mock_heuristics(
                document_text,
                filename=filename,
                fallback_reason=str(exc),
            )
        if isinstance(exc, AIExtractionError):
            raise
        raise AIExtractionError(f"OpenRouter API extraction failed: {exc}") from exc


async def _call_openrouter(
    document_text: str,
    filename: str,
    settings: Settings,
) -> ExtractionResult:
    truncated_text = document_text[:MAX_PROMPT_CHARS]
    user_prompt = (
        f"Filename: {filename or 'document'}\n\n"
        f"--- BEGIN DOCUMENT TEXT ---\n{truncated_text}\n--- END DOCUMENT TEXT ---"
    )

    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": settings.app_site_url,
        "X-Title": settings.app_name,
    }
    payload = {
        "model": settings.openrouter_model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }

    url = f"{settings.openrouter_base_url}/chat/completions"
    async with httpx.AsyncClient(timeout=settings.openrouter_timeout_seconds) as client:
        response = await client.post(url, headers=headers, json=payload)

    if response.status_code >= 400:
        detail = response.text[:400]
        raise AIExtractionError(
            f"OpenRouter returned HTTP {response.status_code}: {detail}"
        )

    body = response.json()
    choices = body.get("choices") or []
    if not choices:
        raise AIExtractionError("OpenRouter returned no completion choices.")

    content = choices[0].get("message", {}).get("content", "")
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )

    parsed_dict = _parse_llm_json(str(content))
    validated = ExtractedDocumentData.model_validate(parsed_dict)
    actual_model = body.get("model") or settings.openrouter_model

    return ExtractionResult(
        data=validated,
        raw_json=validated.model_dump(),
        extraction_mode="openrouter",
        ai_model=str(actual_model),
    )


# ---------------------------------------------------------------------------
# Smart Heuristic Mock / Fallback Extractor (Offline & No-Key Testing Mode)
# ---------------------------------------------------------------------------

_MONTH_MAP = {
    "jan": "01", "january": "01", "januari": "01",
    "feb": "02", "february": "02", "februari": "02",
    "mar": "03", "march": "03", "maret": "03",
    "apr": "04", "april": "04",
    "may": "05", "mei": "05",
    "jun": "06", "june": "06", "juni": "06",
    "jul": "07", "july": "07", "juli": "07",
    "aug": "08", "august": "08", "agustus": "08",
    "sep": "09", "sept": "09", "september": "09",
    "oct": "10", "october": "10", "oktober": "10",
    "nov": "11", "november": "11",
    "dec": "12", "december": "12", "desember": "12",
}


def extract_with_mock_heuristics(
    document_text: str,
    filename: str = "",
    fallback_reason: str | None = None,
) -> ExtractionResult:
    """
    Deterministic offline extractor that parses real fields from uploaded text
    so users and automated tests can evaluate the full pipeline without an API key.
    """
    lines = [line.strip() for line in document_text.splitlines() if line.strip()]
    lower_text = document_text.lower()

    doc_type = _detect_doc_type(lower_text, filename.lower())
    currency = _detect_currency(document_text)
    doc_date = _detect_date(document_text)
    vendor = _detect_vendor(lines, doc_type)
    line_items = _detect_line_items(lines)
    total_amount = _detect_total_amount(lines, line_items)
    summary = _build_summary(
        doc_type=doc_type,
        vendor=vendor,
        doc_date=doc_date,
        currency=currency,
        total_amount=total_amount,
        line_items=line_items,
    )

    validated = ExtractedDocumentData(
        document_type=doc_type,
        vendor_or_sender=vendor,
        document_date=doc_date,
        currency=currency,
        total_amount=total_amount,
        line_items=line_items,
        summary=summary,
    )

    raw_payload = validated.model_dump()
    if fallback_reason:
        raw_payload["_fallback_note"] = f"Processed locally ({fallback_reason[:120]})"

    return ExtractionResult(
        data=validated,
        raw_json=raw_payload,
        extraction_mode="mock_fallback",
        ai_model="mock-heuristic-v1",
    )


def _detect_doc_type(
    lower_text: str, lower_filename: str
) -> Literal["Invoice", "Receipt", "Contract", "General"]:
    combined = f"{lower_filename}\n{lower_text}"
    if any(k in combined for k in ("invoice", "faktur", "bill to", "amount due", "inv-")):
        return "Invoice"
    if any(
        k in combined
        for k in ("receipt", "struk", "kwitansi", "cashier", "payment received", "thank you for shopping")
    ):
        return "Receipt"
    if any(
        k in combined
        for k in ("contract", "agreement", "perjanjian", "hereby agree", "scope of work", "terms and conditions")
    ):
        return "Contract"
    return "General"


def _detect_currency(text: str) -> str:
    if re.search(r"\bIDR\b|\bRp\.?\s?\d", text, flags=re.IGNORECASE):
        return "IDR"
    if re.search(r"\bEUR\b|€\s?\d", text):
        return "EUR"
    if re.search(r"\bGBP\b|£\s?\d", text):
        return "GBP"
    if re.search(r"\bSGD\b|S\$\s?\d", text):
        return "SGD"
    if re.search(r"\bUSD\b|\$\s?\d", text):
        return "USD"
    return "USD"


def _detect_date(text: str) -> str | None:
    # 1) ISO YYYY-MM-DD
    iso_match = re.search(r"\b(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b", text)
    if iso_match:
        return iso_match.group(0)

    # 2) Month DD, YYYY (e.g. October 24, 2026)
    mdy_match = re.search(
        r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(20\d{2})\b",
        text,
    )
    if mdy_match:
        month_key = mdy_match.group(1).lower()
        if month_key in _MONTH_MAP:
            day = int(mdy_match.group(2))
            return f"{mdy_match.group(3)}-{_MONTH_MAP[month_key]}-{day:02d}"

    # 3) DD Month YYYY (e.g. 15 Desember 2026 / 15 December 2026)
    dmy_alpha = re.search(
        r"\b(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(20\d{2})\b",
        text,
    )
    if dmy_alpha:
        month_key = dmy_alpha.group(2).lower()
        if month_key in _MONTH_MAP:
            day = int(dmy_alpha.group(1))
            return f"{dmy_alpha.group(3)}-{_MONTH_MAP[month_key]}-{day:02d}"

    # 4) DD/MM/YYYY or MM/DD/YYYY
    slash_match = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2})\b", text)
    if slash_match:
        first, second, year = int(slash_match.group(1)), int(slash_match.group(2)), slash_match.group(3)
        if first > 12:
            return f"{year}-{second:02d}-{first:02d}"
        return f"{year}-{first:02d}-{second:02d}"

    return None


def _detect_vendor(lines: list[str], doc_type: str) -> str:
    # Check explicit labels first
    label_pattern = re.compile(
        r"^(?:from|vendor|seller|merchant|issued by|company|sender|provider|party a)\s*[:\-]\s*(.+)$",
        flags=re.IGNORECASE,
    )
    for line in lines[:20]:
        match = label_pattern.match(line)
        if match and len(match.group(1).strip()) >= 2:
            return match.group(1).strip()[:120]

    # Otherwise inspect top header lines skipping generic titles like "INVOICE" or "RECEIPT"
    skip_exact = {
        "invoice", "tax invoice", "commercial invoice", "receipt", "payment receipt",
        "sales receipt", "contract", "service agreement", "faktur", "struk",
    }
    for line in lines[:8]:
        cleaned = line.strip(" -#*=")
        if not cleaned or cleaned.lower() in skip_exact:
            continue
        if re.match(r"^(?:invoice|receipt|date|no\.?|#)\b", cleaned, flags=re.IGNORECASE):
            continue
        if len(cleaned) >= 3:
            return cleaned[:120]

    return f"Sample {doc_type} Issuer"


_SUMMARY_LINE_KEYWORDS = (
    "subtotal", "sub-total", "sub total", "total", "grand total", "amount due",
    "balance due", "tax", "vat", "ppn", "gst", "discount", "diskon", "change",
    "cash", "tendered", "kembalian", "tunai",
)


def _is_summary_or_header_line(line: str) -> bool:
    lower = line.lower().strip()
    if any(
        lower.startswith(k) or re.search(rf"\b{re.escape(k)}\s*[:$€£\d]", lower)
        for k in _SUMMARY_LINE_KEYWORDS
    ):
        return True
    if all(w in lower for w in ("description", "price")) or all(
        w in lower for w in ("item", "qty")
    ):
        return True
    return False


def _detect_line_items(lines: list[str]) -> list[LineItem]:
    items: list[LineItem] = []

    # Pattern A: Pipe or multi-space separated table row:
    # e.g. "Cloud Hosting Pro | 2 | $120.00 | $240.00" or "API Gateway Add-on   1   45.00   45.00"
    table_row_re = re.compile(
        r"^(?:[-*\d.)]+\s+)?"
        r"(?P<desc>[A-Za-z][A-Za-z0-9 &/,+()._\-]{2,80}?)"
        r"(?:\s*\|\s*|\s{2,}|\t+)"
        r"(?:qty\s*[:=]?\s*)?(?P<qty>\d+(?:\.\d+)?)\s*(?:x|pcs|hrs|hours|seats|mo|months|units)?"
        r"(?:\s*\|\s*|\s{2,}|\t+|\s+@\s*)"
        r"(?:[A-Z]{0,3}\$?|Rp\.?|€|£)?\s*(?P<unit>[\d.,]+)"
        r"(?:(?:\s*\|\s*|\s{2,}|\t+)(?:[A-Z]{0,3}\$?|Rp\.?|€|£)?\s*(?P<total>[\d.,]+))?$",
        flags=re.IGNORECASE,
    )

    # Pattern B: Inline receipt style: "2x Cappuccino Grande @ 45.000 = 90.000" or "2 x Croissant   $9.00"
    inline_qty_re = re.compile(
        r"^(?:[-*]+\s*)?(?P<qty>\d+)\s*[xX]\s+(?P<desc>[A-Za-z][A-Za-z0-9 &/,+()._\-]{2,60}?)"
        r"(?:\s+@\s*(?:[A-Z]{0,3}\$?|Rp\.?|€|£)?\s*(?P<unit>[\d.,]+))?"
        r"(?:\s*(?:=|\s{2,}|\t+)\s*(?:[A-Z]{0,3}\$?|Rp\.?|€|£)?\s*(?P<total>[\d.,]+))$",
    )

    for line in lines:
        if len(line) > 160 or _is_summary_or_header_line(line):
            continue

        match_a = table_row_re.match(line)
        if match_a:
            desc = match_a.group("desc").strip(" |-:")
            qty = _coerce_float(match_a.group("qty"), 1.0)
            unit_price = _coerce_float(match_a.group("unit"), 0.0)
            total_raw = match_a.group("total")
            line_total = (
                _coerce_float(total_raw, qty * unit_price)
                if total_raw
                else round(qty * unit_price, 2)
            )
            if unit_price > 0 or line_total > 0:
                items.append(
                    LineItem(
                        description=desc,
                        qty=qty,
                        unit_price=unit_price,
                        line_total=line_total,
                    )
                )
                continue

        match_b = inline_qty_re.match(line)
        if match_b:
            desc = match_b.group("desc").strip(" |-:")
            qty = _coerce_float(match_b.group("qty"), 1.0)
            total_val = _coerce_float(match_b.group("total"), 0.0)
            unit_raw = match_b.group("unit")
            unit_val = (
                _coerce_float(unit_raw, 0.0)
                if unit_raw
                else (round(total_val / qty, 2) if qty else total_val)
            )
            if total_val > 0 or unit_val > 0:
                items.append(
                    LineItem(
                        description=desc,
                        qty=qty,
                        unit_price=unit_val,
                        line_total=total_val or round(qty * unit_val, 2),
                    )
                )

    return items


def _detect_total_amount(lines: list[str], line_items: list[LineItem]) -> float:
    total_patterns = [
        r"(?:grand\s+total|total\s+due|amount\s+due|balance\s+due|total\s+amount|total\s+bayar|total\s+tagihan)\s*[:\-]?\s*(?:[A-Z]{2,3}|[A-Z]{0,2}\$|Rp\.?|€|£)?\s*([\d.,]+)",
        r"^total\s*[:\-]?\s*(?:[A-Z]{2,3}|[A-Z]{0,2}\$|Rp\.?|€|£)?\s*([\d.,]+)$",
        r"(?:contract\s+value|total\s+fee)\s*[:\-]?\s*(?:[A-Z]{2,3}|[A-Z]{0,2}\$|Rp\.?|€|£)?\s*([\d.,]+)",
    ]
    for pattern in total_patterns:
        regex = re.compile(pattern, flags=re.IGNORECASE)
        for line in reversed(lines):
            match = regex.search(line)
            if match:
                val = _coerce_float(match.group(1), 0.0)
                if val > 0:
                    return round(val, 2)

    if line_items:
        return round(sum(item.line_total for item in line_items), 2)
    return 0.0


def _build_summary(
    doc_type: str,
    vendor: str,
    doc_date: str | None,
    currency: str,
    total_amount: float,
    line_items: list[LineItem],
) -> str:
    date_phrase = f" dated {doc_date}" if doc_date else ""
    formatted_total = f"{currency} {total_amount:,.2f}"

    if line_items:
        top_names = ", ".join(item.description for item in line_items[:2])
        more = f" and {len(line_items) - 2} additional item(s)" if len(line_items) > 2 else ""
        return (
            f"This {doc_type.lower()} was issued by {vendor}{date_phrase} for a total of {formatted_total}. "
            f"It covers {len(line_items)} line item(s), including {top_names}{more}. "
            f"All structured financial figures have been extracted and indexed for reporting."
        )

    if total_amount > 0:
        return (
            f"This {doc_type.lower()} from {vendor}{date_phrase} records a total financial value of {formatted_total}. "
            f"Key metadata including sender details, currency, and total obligation were extracted from the source text."
        )

    return (
        f"This {doc_type.lower()} document associated with {vendor}{date_phrase} has been parsed and archived. "
        f"Review the extracted text and metadata fields for full document context."
    )
