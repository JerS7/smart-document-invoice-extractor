"""FastAPI application entrypoint, error handling, health endpoint, and static SPA host."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import BASE_DIR, get_settings
from app.database import init_db
from app.routers.documents import router as documents_router
from app.schemas import HealthResponse
from app.services.ai_extractor import AIExtractionError
from app.services.parser import DocumentParseError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQL tables at application startup."""
    init_db()
    yield


app = FastAPI(
    title="Smart Document & Invoice Extractor API",
    description=(
        "Fullstack + AI REST API that extracts structured JSON metadata, line items, "
        "and executive summaries from PDF and TXT documents using OpenRouter."
    ),
    version=__version__,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(DocumentParseError)
async def handle_document_parse_error(
    _request: Request, exc: DocumentParseError
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={
            "detail": str(exc),
            "error_code": "DOCUMENT_PARSE_ERROR",
        },
    )


@app.exception_handler(AIExtractionError)
async def handle_ai_extraction_error(
    _request: Request, exc: AIExtractionError
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_502_BAD_GATEWAY,
        content={
            "detail": str(exc),
            "error_code": "AI_EXTRACTION_ERROR",
        },
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "detail": "Invalid request parameters or payload.",
            "errors": exc.errors(),
            "error_code": "VALIDATION_ERROR",
        },
    )


@app.get(
    "/api/health",
    response_model=HealthResponse,
    tags=["System"],
    summary="Check API, database, and OpenRouter configuration status",
)
def health_check() -> HealthResponse:
    settings = get_settings()
    ai_mode = (
        "openrouter"
        if (settings.has_valid_api_key and not settings.force_mock_ai)
        else "mock_fallback"
    )

    db_url = settings.normalized_database_url
    if db_url.startswith("sqlite"):
        db_backend = "sqlite"
    elif db_url.startswith("postgresql"):
        db_backend = "postgresql"
    else:
        db_backend = "other"

    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=__version__,
        ai_mode=ai_mode,
        configured_model=settings.openrouter_model,
        mock_fallback_enabled=settings.enable_mock_fallback,
        database_backend=db_backend,
    )


app.include_router(documents_router)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def serve_dashboard():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return JSONResponse(
        content={
            "message": "Smart Document & Invoice Extractor API is running.",
            "docs": "/docs",
        }
    )
