"""Comprehensive unit and API smoke tests for Smart Document & Invoice Extractor."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import BASE_DIR
from app.database import Base, get_db
from app.main import app


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    """Create an isolated TestClient backed by an in-memory SQLite database."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("ENABLE_MOCK_FALLBACK", "true")
    monkeypatch.setenv("FORCE_MOCK_AI", "false")

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=test_engine
    )
    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=test_engine)


def test_health_and_dashboard_served(client: TestClient):
    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    body = health_res.json()
    assert body["status"] == "ok"
    assert body["ai_mode"] == "mock_fallback"
    assert body["database_backend"] == "sqlite"

    dashboard_res = client.get("/")
    assert dashboard_res.status_code == 200
    assert "Smart Document &amp; Invoice Extractor" in dashboard_res.text


def test_upload_txt_invoice_with_mock_fallback(client: TestClient):
    sample_txt = (BASE_DIR / "samples" / "sample_invoice_nusantara.txt").read_bytes()
    response = client.post(
        "/api/documents/upload",
        files={"file": ("sample_invoice_nusantara.txt", sample_txt, "text/plain")},
    )
    assert response.status_code == 201
    data = response.json()

    assert data["filename"] == "sample_invoice_nusantara.txt"
    assert data["file_type"] == "txt"
    assert data["document_type"] == "Invoice"
    assert "Nusantara Digital Solusi" in data["vendor_or_sender"]
    assert data["document_date"] == "2026-11-18"
    assert data["currency"] == "IDR"
    assert data["total_amount"] == 27750000.0
    assert len(data["line_items"]) == 3
    assert data["extraction_mode"] == "mock_fallback"
    assert len(data["summary"]) > 20
    assert isinstance(data["raw_json"], dict)


def test_upload_pdf_invoice_and_fetch_detail(client: TestClient):
    pdf_path = BASE_DIR / "samples" / "sample_invoice_acme.pdf"
    assert pdf_path.exists(), "Bundled sample PDF must exist"

    response = client.post(
        "/api/documents/upload",
        files={"file": ("sample_invoice_acme.pdf", pdf_path.read_bytes(), "application/pdf")},
    )
    assert response.status_code == 201
    created = response.json()

    assert created["file_type"] == "pdf"
    assert created["document_type"] == "Invoice"
    assert "Acme Cloud Systems" in created["vendor_or_sender"]
    assert created["currency"] == "USD"
    assert created["total_amount"] == 1300.0
    assert len(created["line_items"]) == 3

    # Fetch detail by ID
    detail_res = client.get(f"/api/documents/{created['id']}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["id"] == created["id"]
    assert detail["raw_json"]["vendor_or_sender"] == created["vendor_or_sender"]


def test_openrouter_live_integration_mocked_http(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """Verify real OpenRouter request/response path when OPENROUTER_API_KEY is configured."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test-valid-key-12345")
    monkeypatch.setenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")
    monkeypatch.setenv("ENABLE_MOCK_FALLBACK", "false")

    fake_openrouter_payload = {
        "id": "gen-123",
        "model": "openai/gpt-4o-mini",
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": """```json
                    {
                      "document_type": "Contract",
                      "vendor_or_sender": "Apex Legal Partners LLP",
                      "document_date": "2026-10-05",
                      "currency": "EUR",
                      "total_amount": "4,500.00",
                      "line_items": [
                        {"description": "Annual Retainer Advisory", "qty": 1, "unit_price": 4500}
                      ],
                      "summary": "Annual legal advisory contract between Apex Legal Partners LLP and client. Total retainer obligation is EUR 4,500.00."
                    }
                    ```""",
                }
            }
        ],
    }

    mock_response = httpx.Response(
        status_code=200,
        json=fake_openrouter_payload,
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )

    with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=mock_response)) as mocked_post:
        res = client.post(
            "/api/documents/upload",
            files={
                "file": (
                    "advisory_contract.txt",
                    b"SERVICE CONTRACT\nProvider: Apex Legal Partners LLP\nTotal Fee: EUR 4,500.00",
                    "text/plain",
                )
            },
        )

    assert res.status_code == 201
    body = res.json()
    assert mocked_post.await_count == 1
    assert body["extraction_mode"] == "openrouter"
    assert body["ai_model"] == "openai/gpt-4o-mini"
    assert body["document_type"] == "Contract"
    assert body["vendor_or_sender"] == "Apex Legal Partners LLP"
    assert body["currency"] == "EUR"
    assert body["total_amount"] == 4500.0
    assert body["line_items"][0]["line_total"] == 4500.0


def test_search_filter_export_csv_xlsx_and_delete(client: TestClient):
    # Process 2 different bundled sample documents
    r1 = client.post("/api/documents/samples/sample_invoice_acme.pdf/process")
    r2 = client.post("/api/documents/samples/sample_receipt_roastery.txt/process")
    assert r1.status_code == 201
    assert r2.status_code == 201

    doc1_id = r1.json()["id"]
    doc2_id = r2.json()["id"]

    # List all
    all_docs = client.get("/api/documents").json()
    assert all_docs["total"] == 2

    # Filter by document_type=Receipt
    receipts_only = client.get("/api/documents?document_type=Receipt").json()
    assert receipts_only["total"] == 1
    assert receipts_only["items"][0]["id"] == doc2_id

    # Search by vendor keyword
    acme_search = client.get("/api/documents?search=Acme").json()
    assert acme_search["total"] == 1
    assert acme_search["items"][0]["id"] == doc1_id

    # Export CSV
    csv_res = client.get("/api/documents/export/csv")
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.headers["content-type"]
    csv_text = csv_res.content.decode("utf-8-sig")
    assert "Acme Cloud Systems" in csv_text
    assert "BLUE HARBOR ROASTERY" in csv_text.upper()

    # Export Excel (.xlsx) and verify workbook sheets & rows
    xlsx_res = client.get("/api/documents/export/xlsx")
    assert xlsx_res.status_code == 200
    assert (
        xlsx_res.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    workbook = load_workbook(io.BytesIO(xlsx_res.content))
    assert workbook.sheetnames == ["Documents Overview", "Line Items"]
    assert workbook["Documents Overview"].max_row == 3  # header + 2 docs
    assert workbook["Line Items"].max_row >= 7  # header + 6 total items

    # Delete first document
    del_res = client.delete(f"/api/documents/{doc1_id}")
    assert del_res.status_code == 200
    assert client.get(f"/api/documents/{doc1_id}").status_code == 404
    assert client.get("/api/documents").json()["total"] == 1


def test_invalid_uploads_return_400(client: TestClient):
    # Unsupported extension
    bad_ext = client.post(
        "/api/documents/upload",
        files={"file": ("malware.exe", b"binarydata", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400
    assert bad_ext.json()["error_code"] == "DOCUMENT_PARSE_ERROR"

    # Empty TXT file
    empty_txt = client.post(
        "/api/documents/upload",
        files={"file": ("empty.txt", b"   \n  ", "text/plain")},
    )
    assert empty_txt.status_code == 400
