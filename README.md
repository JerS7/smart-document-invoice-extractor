# Smart Document & Invoice Extractor

A production-ready **Fullstack + AI** web application that extracts structured financial and operational data from unstructured **PDF** and **TXT** documents (invoices, receipts, contracts, and general business documents).

Built with **FastAPI**, **SQLAlchemy** (SQLite locally, PostgreSQL-ready), **OpenRouter LLM API**, and a clean, zero-framework **HTML + CSS + Vanilla JavaScript** dashboard.

---

## Key Features

- **Drag-and-Drop Document Upload**: Supports text-based `.pdf` (parsed via `pypdf`) and `.txt` files with strict file-type and size validation.
- **AI-Powered Structured Extraction (OpenRouter)**: Converts raw document text into validated JSON via Pydantic schemas:
  - `document_type` (`Invoice` | `Receipt` | `Contract` | `General`)
  - `vendor_or_sender`
  - `document_date`
  - `currency` (ISO 4217 code, e.g., `USD`, `IDR`, `EUR`)
  - `total_amount`
  - `line_items` (description, quantity, unit price, line total)
  - `summary` (concise 2–3 sentence executive summary)
- **Zero-Key Mock / Heuristic Fallback Mode**: Works out of the box even without an `OPENROUTER_API_KEY`—ideal for instant local demos, automated CI tests, and offline evaluation.
- **SQL Persistence**: Stores extracted metadata, itemized line items, raw extracted text, and raw JSON output in **SQLite** by default, with one-line `DATABASE_URL` migration to **PostgreSQL**.
- **Interactive Web Dashboard**:
  - Live document history with instant keyword search and `document_type` filtering.
  - Detailed inspector featuring formatted `line_items` table, raw JSON toggle + one-click copy, and source text viewer.
  - One-click bundled sample documents (`.pdf` & `.txt`) for immediate testing.
  - Record deletion and **Export to CSV** & **Multi-Sheet Excel (`.xlsx`)** (`Documents Overview` + `Line Items`).
- **Container-Ready**: Includes `Dockerfile`, `docker-compose.yml` (with an optional PostgreSQL profile), and `.env.example`.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Backend API** | Python 3.12+, FastAPI, Uvicorn, Pydantic v2 |
| **AI Integration** | OpenRouter Chat Completions API (`httpx` async client) + Heuristic Offline Fallback |
| **Document Parsing** | `pypdf` (PDF text extraction) & multi-encoding UTF-8/Latin-1 TXT parser |
| **Database & ORM** | SQLAlchemy 2.0 (SQLite default, PostgreSQL supported via `DATABASE_URL`) |
| **Tabular Export** | `csv` (UTF-8 BOM) & `openpyxl` (styled multi-sheet `.xlsx` workbooks) |
| **Frontend UI** | Semantic HTML5, Modern Responsive CSS3, Vanilla JavaScript (ES6+) |
| **Testing & Infra** | `pytest`, Docker, Docker Compose |

---

## Architecture & Data Flow

```mermaid
flowchart LR
    A["Browser Dashboard\n(Drag & Drop PDF / TXT)"] -->|POST /api/documents/upload| B["FastAPI Router\n& Input Validator"]
    B --> C["Document Parser\n(pypdf / TXT Decoder)"]
    C -->|Normalized Plain Text| D{"OpenRouter API Key\nConfigured?"}
    D -->|Yes| E["OpenRouter LLM API\n(OPENROUTER_MODEL)"]
    D -->|No / Fallback| F["Heuristic Mock Extractor\n(Offline Parser)"]
    E -->|Raw LLM JSON| G["Pydantic Schema Validator\n(ExtractedDocumentData)"]
    F -->|Structured Dict| G
    G --> H[("SQL Database\nSQLite / PostgreSQL")]
    H --> I["Dashboard UI\nHistory • Detail • Raw JSON"]
    H --> J["Export Service\nCSV & Multi-Sheet Excel (.xlsx)"]
```

### Step-by-Step Pipeline
1. **Ingestion & Validation**: The client uploads a `.pdf` or `.txt` file to `POST /api/documents/upload` (or triggers a bundled sample). FastAPI validates file extension, byte length (`MAX_UPLOAD_SIZE_MB`), and readability.
2. **Text Extraction**: `app/services/parser.py` extracts selectable text across all PDF pages using `pypdf` or decodes plain-text encodings cleanly.
3. **Structured AI Extraction**: `app/services/ai_extractor.py` sends the extracted text with a strict JSON schema prompt to OpenRouter (`OPENROUTER_MODEL`). If `OPENROUTER_API_KEY` is omitted (or `FORCE_MOCK_AI=true`), the deterministic heuristic fallback extractor parses vendor, date, currency, line items, total, and summary locally.
4. **Schema Normalization & Persistence**: Pydantic normalizes numeric strings, currency symbols, line-item totals, and document categories before SQLAlchemy persists the record to SQLite or PostgreSQL.
5. **Presentation & Export**: The Vanilla JS dashboard queries `/api/documents` for filtered history, renders itemized tables and raw JSON, and streams `.csv` or two-sheet `.xlsx` exports on demand.

---

## Project Structure

```text
smart-document-invoice-extractor/
├── app/
│   ├── __init__.py
│   ├── main.py                 # FastAPI app setup, error handlers, static SPA mount
│   ├── config.py               # Environment settings loader (.env)
│   ├── database.py             # SQLAlchemy engine & session (SQLite / PostgreSQL)
│   ├── models.py               # DocumentRecord ORM table definition
│   ├── schemas.py              # Pydantic validation & response schemas
│   ├── routers/
│   │   └── documents.py        # REST endpoints (upload, list, detail, delete, export, samples)
│   └── services/
│       ├── parser.py           # PDF (pypdf) & TXT text extraction
│       ├── ai_extractor.py     # OpenRouter client + offline heuristic fallback
│       └── exporter.py         # CSV & styled multi-sheet Excel (.xlsx) builders
├── static/
│   ├── index.html              # Responsive single-page dashboard
│   ├── css/styles.css          # Modern UI styles
│   └── js/app.js               # Frontend state, drag-and-drop, filters, detail view
├── samples/
│   ├── sample_invoice_acme.pdf       # Sample B2B Cloud Invoice (PDF, USD)
│   ├── sample_invoice_nusantara.txt  # Sample IT Consulting Invoice (TXT, IDR)
│   └── sample_receipt_roastery.txt   # Sample Retail Cafe Receipt (TXT, USD)
├── tests/
│   └── test_api.py             # Unit & end-to-end API integration test suite
├── .env.example
├── .gitignore
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── README.md
```

---

## REST API Endpoints

Interactive OpenAPI / Swagger documentation is available automatically at **`http://localhost:8000/docs`**.

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Returns service health, active AI mode (`openrouter` vs `mock_fallback`), configured model, and DB backend. |
| `POST` | `/api/documents/upload` | Uploads a `.pdf` or `.txt` file (`multipart/form-data`), runs extraction, stores in SQL DB, and returns full record. |
| `GET` | `/api/documents` | Lists processed documents. Supports `?search=keyword`, `?document_type=Invoice\|Receipt\|Contract\|General`, `limit`, `offset`. |
| `GET` | `/api/documents/{id}` | Retrieves full document metadata, `line_items`, `raw_json`, and extracted `raw_text`. |
| `DELETE` | `/api/documents/{id}` | Permanently deletes a document record by ID. |
| `GET` | `/api/documents/export/csv` | Downloads filtered (or single `?document_id={id}`) records as a UTF-8 CSV file. |
| `GET` | `/api/documents/export/xlsx` | Downloads filtered (or single `?document_id={id}`) records + line items as a two-sheet `.xlsx` Excel workbook. |
| `GET` | `/api/documents/samples` | Lists bundled sample files available in `samples/`. |
| `POST` | `/api/documents/samples/{name}/process` | Processes a bundled sample document through the full extraction pipeline. |
| `GET` | `/api/documents/samples/{name}/download` | Downloads a raw sample `.pdf` or `.txt` file. |

### Example `POST /api/documents/upload` Response

```json
{
  "id": 1,
  "filename": "sample_invoice_acme.pdf",
  "file_type": "pdf",
  "document_type": "Invoice",
  "vendor_or_sender": "Acme Cloud Systems Inc.",
  "document_date": "2026-12-01",
  "currency": "USD",
  "total_amount": 1300.0,
  "line_items": [
    {
      "description": "Dedicated Kubernetes Production Cluster",
      "qty": 2.0,
      "unit_price": 350.0,
      "line_total": 700.0
    },
    {
      "description": "Managed PostgreSQL High-Availability Node",
      "qty": 1.0,
      "unit_price": 240.0,
      "line_total": 240.0
    },
    {
      "description": "Enterprise Vector Search & AI Gateway",
      "qty": 3.0,
      "unit_price": 120.0,
      "line_total": 360.0
    }
  ],
  "summary": "This invoice was issued by Acme Cloud Systems Inc. dated 2026-12-01 for a total of USD 1,300.00. It covers 3 line item(s), including Dedicated Kubernetes Production Cluster, Managed PostgreSQL High-Availability Node and 1 additional item(s).",
  "extraction_mode": "openrouter",
  "ai_model": "openai/gpt-4o-mini",
  "created_at": "2026-12-15T08:00:00Z"
}
```

---

## Environment Configuration (`.env`)

Copy `.env.example` to `.env` in the project root:

```bash
cp .env.example .env
```

| Variable | Default | Description |
| :--- | :--- | :--- |
| `OPENROUTER_API_KEY` | *(empty)* | Your [OpenRouter API key](https://openrouter.ai/keys). Never hardcode keys in source files. If left empty, Mock Fallback mode activates automatically when `ENABLE_MOCK_FALLBACK=true`. |
| `OPENROUTER_MODEL` | `openai/gpt-4o-mini` | Any OpenRouter JSON-capable model slug (e.g., `openai/gpt-4o-mini`, `google/gemini-2.0-flash-001`, `anthropic/claude-3.5-haiku`). |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter API base URL. |
| `OPENROUTER_TIMEOUT_SECONDS` | `45` | HTTP request timeout for LLM completion calls. |
| `FORCE_MOCK_AI` | `false` | Set `true` to always use offline heuristic extraction even if an API key is present. |
| `ENABLE_MOCK_FALLBACK` | `true` | Automatically fall back to heuristic extraction when no API key is configured or OpenRouter is unreachable. Set `false` to enforce strict `502` errors instead. |
| `DATABASE_URL` | `sqlite:///./data/extractor.db` | SQLAlchemy connection URL. Supports local SQLite or PostgreSQL (`postgresql://user:pass@host:5432/dbname`). |
| `MAX_UPLOAD_SIZE_MB` | `10` | Maximum allowed upload file size in megabytes. |

---

## Getting Started (Local Development)

### 1. Create Virtual Environment & Install Dependencies

```bash
cd smart-document-invoice-extractor

# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure `.env`

```bash
# Windows PowerShell
Copy-Item .env.example .env

# macOS / Linux
cp .env.example .env
```

*(Optional)* Edit `.env` and set `OPENROUTER_API_KEY=sk-or-v1-...` to enable live LLM extraction. Without a key, the app runs seamlessly in **Mock / Heuristic Fallback Mode**.

### 3. Run the Application

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- **Web Dashboard**: [http://localhost:8000](http://localhost:8000)
- **Swagger API Docs**: [http://localhost:8000/docs](http://localhost:8000/docs)

### 4. Run Automated Tests

```bash
pytest -v
```

---

## Running with Docker & Docker Compose

### Option A: Default Stack (FastAPI + Persistent SQLite Volume)

```bash
cp .env.example .env
docker compose up --build
```

Open [http://localhost:8000](http://localhost:8000). SQLite data persists inside the `extractor_data` Docker volume.

### Option B: Production Stack with PostgreSQL

1. Update `DATABASE_URL` in `.env`:
   ```env
   DATABASE_URL=postgresql://postgres:postgres@db:5432/smart_extractor
   ```
2. Launch with the `postgres` Compose profile:
   ```bash
   docker compose --profile postgres up --build
   ```

---

## License

MIT License. Built as a Fullstack + AI Engineering Portfolio Project.
