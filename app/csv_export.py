"""The same four sheets as CSV files in one ZIP, for systems that import CSV."""

from __future__ import annotations

import csv
import zipfile
from datetime import date
from decimal import Decimal
from io import BytesIO, StringIO
from typing import Any

from app.excel import (
    ALERT_COLUMNS,
    HEADER_COLUMNS,
    LINE_COLUMNS,
    SUMMARY_COLUMNS,
    alert_rows,
    header_rows,
    line_rows,
    summary_rows,
)
from app.models import Alert, Invoice

CSV_FILES = ("cabeceras.csv", "renglones.csv", "alertas.csv", "resumen.csv")
# Spreadsheets run a cell that starts with one of these as a formula.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_value(value: Any) -> str:
    """Write a value the way Excel in Spanish (Argentina) reads it back.

    Decimal comma without thousands separator, dates as DD/MM/AAAA, and text that
    could run as a formula prefixed with an apostrophe.
    """
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return f"{value:f}".replace(".", ",")
    if isinstance(value, date):
        return f"{value:%d/%m/%Y}"
    text = str(value)
    if isinstance(value, str) and text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def _csv_bytes(columns: list[str], rows: list[list[Any]]) -> bytes:
    buffer = StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(columns)
    writer.writerows([csv_value(v) for v in row] for row in rows)
    # The BOM makes Excel open the file as UTF-8, so accents and the Ñ survive.
    return buffer.getvalue().encode("utf-8-sig")


def build_csv_zip(invoices: list[Invoice], alerts: list[Alert]) -> bytes:
    """Return a ZIP with cabeceras.csv, renglones.csv, alertas.csv and resumen.csv."""
    tables = (
        (HEADER_COLUMNS, header_rows(invoices, alerts)),
        (LINE_COLUMNS, line_rows(invoices)),
        (ALERT_COLUMNS, alert_rows(alerts)),
        (SUMMARY_COLUMNS, summary_rows(invoices)),
    )
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, (columns, rows) in zip(CSV_FILES, tables, strict=True):
            archive.writestr(name, _csv_bytes(columns, rows))
    return buffer.getvalue()
