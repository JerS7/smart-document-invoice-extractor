"""REST API endpoints for document upload, AI extraction, history, deletion, and export."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import BASE_DIR, get_settings
from app.database import get_db
from app.models import DocumentRecord
from app.schemas import (
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentSummaryResponse,
    LineItem,
    SampleFileInfo,
)
from app.services.ai_extractor import extract_document_data
from app.services.exporter import export_documents_to_csv, export_documents_to_xlsx
from app.services.parser import DocumentParseError, extract_text_from_bytes

router = APIRouter(prefix="/api/documents", tags=["Documents"])

SAMPLES_DIR = BASE_DIR / "samples"

SAMPLE_CATALOG: dict[str, dict[str, str]] = {
    "sample_invoice_acme.pdf": {
        "label": "B2B Software Invoice (PDF)",
        "description": "Multi-item PDF invoice from Acme Cloud Systems Inc. in USD.",
    },
    "sample_invoice_nusantara.txt": {
        "label": "IT Consulting Invoice (TXT - IDR)",
        "description": "Indonesian Rupiah service invoice from PT Nusantara Digital Solusi.",
    },
    "sample_receipt_roastery.txt": {
        "label": "Specialty Cafe Receipt (TXT)",
        "description": "Itemized retail coffee & pastry receipt in USD.",
    },
}


def _to_summary_response(record: DocumentRecord) -> DocumentSummaryResponse:
    return DocumentSummaryResponse(
        id=record.id,
        filename=record.filename,
        file_type=record.file_type,
        document_type=record.document_type,
        vendor_or_sender=record.vendor_or_sender,
        document_date=record.document_date,
        currency=record.currency,
        total_amount=record.total_amount,
        line_items_count=len(record.line_items or []),
        summary=record.summary,
        extraction_mode=record.extraction_mode,
        ai_model=record.ai_model,
        created_at=record.created_at,
    )


def _to_detail_response(record: DocumentRecord) -> DocumentDetailResponse:
    validated_items = [LineItem.model_validate(item) for item in (record.line_items or [])]
    return DocumentDetailResponse(
        id=record.id,
        filename=record.filename,
        file_type=record.file_type,
        document_type=record.document_type,
        vendor_or_sender=record.vendor_or_sender,
        document_date=record.document_date,
        currency=record.currency,
        total_amount=record.total_amount,
        line_items=validated_items,
        summary=record.summary,
        raw_text=record.raw_text,
        raw_json=record.raw_json or {},
        extraction_mode=record.extraction_mode,
        ai_model=record.ai_model,
        created_at=record.created_at,
    )


async def _process_and_persist_document(
    filename: str,
    content: bytes,
    db: Session,
) -> DocumentRecord:
    settings = get_settings()
    extracted_text, file_type = extract_text_from_bytes(
        filename=filename,
        content=content,
        max_bytes=settings.max_upload_bytes,
    )

    outcome = await extract_document_data(
        document_text=extracted_text,
        filename=filename,
        settings=settings,
    )

    serialized_items = [item.model_dump() for item in outcome.data.line_items]
    record = DocumentRecord(
        filename=Path(filename).name,
        file_type=file_type,
        document_type=outcome.data.document_type,
        vendor_or_sender=outcome.data.vendor_or_sender,
        document_date=outcome.data.document_date,
        currency=outcome.data.currency,
        total_amount=outcome.data.total_amount,
        line_items=serialized_items,
        summary=outcome.data.summary,
        raw_text=extracted_text,
        raw_json=outcome.raw_json,
        extraction_mode=outcome.extraction_mode,
        ai_model=outcome.ai_model,
    )

    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def _build_filtered_query(
    db: Session,
    search: str | None = None,
    document_type: str | None = None,
    document_id: int | None = None,
):
    query = db.query(DocumentRecord)

    if document_id is not None:
        query = query.filter(DocumentRecord.id == document_id)

    if document_type and document_type.strip().lower() != "all":
        query = query.filter(DocumentRecord.document_type == document_type.strip())

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                DocumentRecord.filename.ilike(pattern),
                DocumentRecord.vendor_or_sender.ilike(pattern),
                DocumentRecord.summary.ilike(pattern),
                DocumentRecord.document_date.ilike(pattern),
            )
        )

    return query.order_by(DocumentRecord.created_at.desc(), DocumentRecord.id.desc())


@router.post(
    "/upload",
    response_model=DocumentDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and extract structured data from a PDF or TXT document",
)
async def upload_document(
    file: UploadFile = File(..., description="PDF or TXT document to process"),
    db: Session = Depends(get_db),
) -> DocumentDetailResponse:
    if not file.filename:
        raise DocumentParseError("Uploaded file must include a valid filename.")

    content = await file.read()
    record = await _process_and_persist_document(
        filename=file.filename,
        content=content,
        db=db,
    )
    return _to_detail_response(record)


@router.get(
    "",
    response_model=DocumentListResponse,
    summary="List processed documents with optional search and type filter",
)
def list_documents(
    search: str | None = Query(
        default=None, description="Search by vendor, filename, summary, or date"
    ),
    document_type: str | None = Query(
        default=None,
        description="Filter by document_type (Invoice, Receipt, Contract, General)",
    ),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> DocumentListResponse:
    base_query = _build_filtered_query(
        db=db,
        search=search,
        document_type=document_type,
    )
    total = base_query.count()
    records = base_query.offset(offset).limit(limit).all()
    return DocumentListResponse(
        total=total,
        items=[_to_summary_response(rec) for rec in records],
    )


@router.get(
    "/export/csv",
    summary="Export processed documents to CSV",
)
def export_csv(
    search: str | None = Query(default=None),
    document_type: str | None = Query(default=None),
    document_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    records = _build_filtered_query(
        db=db,
        search=search,
        document_type=document_type,
        document_id=document_id,
    ).all()

    csv_bytes = export_documents_to_csv(records)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = (
        f"document_{document_id}_export.csv"
        if document_id
        else f"extracted_documents_{timestamp}.csv"
    )
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/export/xlsx",
    summary="Export processed documents and line items to Excel (.xlsx)",
)
def export_xlsx(
    search: str | None = Query(default=None),
    document_type: str | None = Query(default=None),
    document_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    records = _build_filtered_query(
        db=db,
        search=search,
        document_type=document_type,
        document_id=document_id,
    ).all()

    xlsx_bytes = export_documents_to_xlsx(records)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = (
        f"document_{document_id}_export.xlsx"
        if document_id
        else f"extracted_documents_{timestamp}.xlsx"
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/samples",
    response_model=list[SampleFileInfo],
    summary="List bundled dummy documents for quick one-click testing",
)
def list_sample_files() -> list[SampleFileInfo]:
    if not SAMPLES_DIR.exists():
        return []

    samples: list[SampleFileInfo] = []
    for file_path in sorted(SAMPLES_DIR.iterdir()):
        if not file_path.is_file() or file_path.suffix.lower() not in {".pdf", ".txt"}:
            continue
        meta = SAMPLE_CATALOG.get(file_path.name, {})
        samples.append(
            SampleFileInfo(
                filename=file_path.name,
                label=meta.get("label", file_path.name),
                description=meta.get(
                    "description", f"Sample {file_path.suffix.upper().lstrip('.')} document"
                ),
                file_type=file_path.suffix.lower().lstrip("."),
            )
        )
    return samples


@router.get(
    "/samples/{sample_name}/download",
    summary="Download a bundled sample document",
)
def download_sample_file(sample_name: str) -> FileResponse:
    safe_name = Path(sample_name).name
    sample_path = SAMPLES_DIR / safe_name
    if not sample_path.is_file() or sample_path.suffix.lower() not in {".pdf", ".txt"}:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sample file '{safe_name}' not found.",
        )
    media_type = "application/pdf" if sample_path.suffix.lower() == ".pdf" else "text/plain"
    return FileResponse(path=sample_path, filename=safe_name, media_type=media_type)


@router.post(
    "/samples/{sample_name}/process",
    response_model=DocumentDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Run extraction directly on a bundled sample document",
)
async def process_sample_file(
    sample_name: str,
    db: Session = Depends(get_db),
) -> DocumentDetailResponse:
    safe_name = Path(sample_name).name
    sample_path = SAMPLES_DIR / safe_name
    if not sample_path.is_file() or sample_path.suffix.lower() not in {".pdf", ".txt"}:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sample file '{safe_name}' not found.",
        )

    content = sample_path.read_bytes()
    record = await _process_and_persist_document(
        filename=safe_name,
        content=content,
        db=db,
    )
    return _to_detail_response(record)


@router.get(
    "/{document_id}",
    response_model=DocumentDetailResponse,
    summary="Retrieve full extracted details, line items, and raw JSON for a document",
)
def get_document_detail(
    document_id: int,
    db: Session = Depends(get_db),
) -> DocumentDetailResponse:
    record = db.query(DocumentRecord).filter(DocumentRecord.id == document_id).first()
    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document with ID {document_id} not found.",
        )
    return _to_detail_response(record)


@router.delete(
    "/{document_id}",
    summary="Delete a processed document record",
)
def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    record = db.query(DocumentRecord).filter(DocumentRecord.id == document_id).first()
    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document with ID {document_id} not found.",
        )
    db.delete(record)
    db.commit()
    return {
        "message": "Document deleted successfully.",
        "id": document_id,
    }
