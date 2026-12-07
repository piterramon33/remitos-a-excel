"""Pick the extractor from configuration."""

from __future__ import annotations

from app.config import Settings
from app.extraction.base import Extractor


def get_extractor(settings: Settings) -> Extractor:
    if settings.extractor == "mock":
        from app.extraction.mock import MockExtractor

        return MockExtractor()
    if settings.extractor == "azure":
        if not settings.azure_endpoint:
            raise RuntimeError(
                "EXTRACTOR=azure requires AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT to be set."
            )
        from app.extraction.azure_di import AzureDocumentIntelligenceExtractor

        return AzureDocumentIntelligenceExtractor(
            endpoint=settings.azure_endpoint,
            key=settings.azure_key,
            locale=settings.locale,
        )
    raise RuntimeError(f"Unknown EXTRACTOR '{settings.extractor}'. Use 'mock' or 'azure'.")
