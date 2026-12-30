"""FastAPI application entrypoint, dependency wiring, and routes."""

from __future__ import annotations

from fastapi import FastAPI

from app.config import Settings, get_settings
from app.repositories import BaseExpenseRepository
from app.repositories.drive_repo import (
    BaseDriveRepository,
    GoogleDriveRepository,
    NoopDriveRepository,
)
from app.repositories.memory_repo import InMemoryExpenseRepository
from app.repositories.sheets_repo import GoogleSheetsRepository
from app.routers import expenses, ingest, metadata, ota, summary
from app.services.decision_classifier import CategoryClassifierProtocol, GeminiDecisionClassifier
from app.services.gemini_extractor import GeminiExtractorProtocol, GeminiInteractionsExtractor


def create_app(
    settings: Settings | None = None,
    repo: BaseExpenseRepository | None = None,
    drive: BaseDriveRepository | None = None,
    gemini: GeminiExtractorProtocol | None = None,
    classifier: CategoryClassifierProtocol | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    app = FastAPI(
        title="Family Business Expense Tracker API",
        version="1.0.0",
        description="Serverless FastAPI ingestion, Gemini 3.5 Flash-Lite extraction, and tax summary API.",
    )

    if repo is None:
        if cfg.storage_backend == "sheets" and cfg.spreadsheet_id:
            repo = GoogleSheetsRepository(
                spreadsheet_id=cfg.spreadsheet_id,
                cache_ttl_seconds=cfg.metadata_cache_ttl_seconds,
            )
        else:
            repo = InMemoryExpenseRepository()

    if drive is None:
        if cfg.storage_backend == "sheets" and (cfg.drive_folder_id or cfg.receipts_gcs_bucket):
            drive = GoogleDriveRepository(
                folder_id=cfg.drive_folder_id,
                webhook_url=cfg.drive_webhook_url,
                webhook_secret=cfg.drive_webhook_secret,
                oauth_refresh_token=cfg.drive_oauth_refresh_token,
                oauth_client_id=cfg.drive_oauth_client_id,
                oauth_client_secret=cfg.drive_oauth_client_secret,
                gcs_bucket=cfg.receipts_gcs_bucket,
            )
        else:
            drive = NoopDriveRepository()

    if gemini is None and cfg.gemini_api_key:
        gemini = GeminiInteractionsExtractor(
            api_key=cfg.gemini_api_key,
            model=cfg.gemini_model,
        )

    if classifier is None and cfg.gemini_api_key:
        classifier = GeminiDecisionClassifier(
            api_key=cfg.gemini_api_key,
            model=cfg.gemini_decision_model,
        )

    app.state.settings = cfg
    app.state.repo = repo
    app.state.drive = drive
    app.state.gemini = gemini
    app.state.classifier = classifier

    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: cfg

    app.include_router(ingest.router)
    app.include_router(metadata.router)
    app.include_router(expenses.router)
    app.include_router(summary.router)
    app.include_router(ota.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "environment": cfg.environment,
            "storage_backend": cfg.storage_backend,
            "gemini_model": cfg.gemini_model,
            "decision_model": cfg.gemini_decision_model,
        }

    return app


app = create_app()
