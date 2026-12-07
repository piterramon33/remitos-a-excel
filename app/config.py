"""Configuration read from environment variables (see ``.env.example``)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class Settings:
    extractor: str = "mock"
    azure_endpoint: str | None = None
    azure_key: str | None = None
    locale: str = "es-AR"
    totals_tolerance: Decimal = Decimal("0.05")
    max_files: int = 20
    max_file_mb: int = 4

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024


def _int(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, "")))
    except ValueError:
        return default


def load_settings() -> Settings:
    try:
        tolerance = Decimal(os.getenv("TOTALS_TOLERANCE", "0.05"))
    except InvalidOperation:
        tolerance = Decimal("0.05")
    return Settings(
        extractor=os.getenv("EXTRACTOR", "mock").strip().lower() or "mock",
        azure_endpoint=os.getenv("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT") or None,
        azure_key=os.getenv("AZURE_DOCUMENT_INTELLIGENCE_KEY") or None,
        locale=os.getenv("DOCUMENT_LOCALE", "es-AR"),
        totals_tolerance=tolerance,
        max_files=_int("MAX_FILES", 20),
        max_file_mb=_int("MAX_FILE_MB", 4),
    )
