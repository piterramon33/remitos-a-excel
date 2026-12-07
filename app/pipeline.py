"""Files in, invoices and alerts out. Independent from FastAPI so it is easy to test."""

from __future__ import annotations

import logging
from pathlib import Path

from app import models
from app.config import Settings
from app.extraction.base import ExtractionError, Extractor
from app.models import Alert, Invoice
from app.parsing import parse_analyze_result
from app.validation import validate

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".heif", ".heic"}


def _error(filename: str, detail: str) -> Alert:
    return Alert(
        severity="error", kind=models.EXTRACTION_ERROR, source_file=filename, detail=detail
    )


def process_files(
    files: list[tuple[str, bytes]], extractor: Extractor, settings: Settings
) -> tuple[list[Invoice], list[Alert]]:
    """Extract, parse and validate a batch. A bad file becomes an alert, not a failure."""
    invoices: list[Invoice] = []
    errors: list[Alert] = []

    for raw_name, content in files:
        filename = Path(raw_name.replace("\\", "/")).name or "archivo"
        if Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
            errors.append(_error(filename, "Tipo de archivo no soportado. Usá PDF, JPG o PNG."))
            continue
        if not content:
            errors.append(_error(filename, "El archivo está vacío."))
            continue
        if len(content) > settings.max_file_bytes:
            errors.append(
                _error(filename, f"El archivo supera el máximo de {settings.max_file_mb} MB.")
            )
            continue

        try:
            raw = extractor.analyze(filename, content)
        except ExtractionError as exc:
            errors.append(_error(filename, str(exc)))
            continue
        except Exception:
            logger.exception("Unexpected error while extracting %s", filename)
            errors.append(_error(filename, "Error inesperado al leer el archivo."))
            continue

        found = parse_analyze_result(raw, filename)
        if not found:
            errors.append(_error(filename, "No se reconoció ningún comprobante en el archivo."))
        invoices.extend(found)

    alerts = errors + validate(invoices, settings.totals_tolerance)
    return invoices, alerts
