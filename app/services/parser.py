"""PDF and plain-text extraction utilities."""

from __future__ import annotations

import io
import re
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

ALLOWED_EXTENSIONS = {".pdf", ".txt"}


class DocumentParseError(ValueError):
    """Raised when an uploaded file is invalid, unsupported, or unreadable."""


def _normalize_text(raw: str) -> str:
    # Remove null bytes and normalize line endings
    cleaned = raw.replace("\x00", " ").replace("\r\n", "\n").replace("\r", "\n")
    # Collapse excessive blank lines while keeping document layout structure
    cleaned = re.sub(r"\n{4,}", "\n\n\n", cleaned)
    return cleaned.strip()


def extract_text_from_bytes(
    filename: str,
    content: bytes,
    max_bytes: int = 10 * 1024 * 1024,
) -> tuple[str, str]:
    """
    Validate and extract plain text from a PDF or TXT byte payload.

    Returns:
        tuple[str, str]: (extracted_text, file_type) where file_type is 'pdf' or 'txt'.
    """
    if not filename or not filename.strip():
        raise DocumentParseError("Filename is missing.")

    suffix = Path(filename.strip()).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        allowed_display = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise DocumentParseError(
            f"Unsupported file format '{suffix or 'unknown'}'. Allowed formats: {allowed_display}."
        )

    if not content:
        raise DocumentParseError("Uploaded file is empty (0 bytes).")

    if len(content) > max_bytes:
        max_mb = round(max_bytes / (1024 * 1024), 1)
        raise DocumentParseError(
            f"Uploaded file exceeds the maximum allowed size of {max_mb} MB."
        )

    if suffix == ".txt":
        text = _decode_text_bytes(content)
        normalized = _normalize_text(text)
        if not normalized:
            raise DocumentParseError("The uploaded TXT file contains no readable text.")
        return normalized, "txt"

    # suffix == ".pdf"
    text = _extract_pdf_bytes(content)
    normalized = _normalize_text(text)
    if not normalized:
        raise DocumentParseError(
            "No selectable text could be extracted from this PDF. "
            "Please upload a text-based PDF (not a scanned image-only PDF)."
        )
    return normalized, "pdf"


def _decode_text_bytes(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DocumentParseError("Unable to decode text file encoding.")


def _extract_pdf_bytes(content: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:  # pragma: no cover - encrypted PDF edge case
                raise DocumentParseError(
                    "Password-protected PDF files are not supported."
                ) from exc

        pages_text: list[str] = []
        for page in reader.pages:
            page_content = page.extract_text() or ""
            if page_content.strip():
                pages_text.append(page_content)
        return "\n\n".join(pages_text)
    except DocumentParseError:
        raise
    except (PdfReadError, Exception) as exc:
        raise DocumentParseError(
            f"Failed to read PDF file: {exc}"
        ) from exc
