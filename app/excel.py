"""Build the output workbook: Cabeceras, Renglones, Alertas and Resumen."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.models import Alert, Invoice
from app.validation import duplicate_key, format_cuit, is_credit_note, normalize_cuit

SHEET_HEADERS = "Cabeceras"
SHEET_LINES = "Renglones"
SHEET_ALERTS = "Alertas"
SHEET_SUMMARY = "Resumen"

HEADER_COLUMNS = [
    "Archivo", "Tipo", "Proveedor", "CUIT", "Fecha", "Número",
    "Subtotal", "Impuestos", "Total", "Renglones", "Alertas",
]  # fmt: skip
LINE_COLUMNS = [
    "Archivo", "Proveedor", "Número", "Renglón", "Código", "Descripción",
    "Cantidad", "Precio unitario", "Subtotal",
]  # fmt: skip
ALERT_COLUMNS = ["Severidad", "Tipo", "Archivo", "Proveedor", "Número", "Detalle"]
SUMMARY_COLUMNS = [
    "Proveedor", "CUIT", "Mes", "Comprobantes", "Sin importe",
    "Subtotal", "Impuestos", "Total",
]  # fmt: skip
NO_VENDOR = "(sin proveedor)"
NO_DATE = "(sin fecha)"

_MONEY_FORMAT = "#,##0.00"
_QUANTITY_FORMAT = "#,##0.###"
_DATE_FORMAT = "DD/MM/YYYY"
_HEADER_FILL = PatternFill("solid", start_color="1F3A5F")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_ERROR_FILL = PatternFill("solid", start_color="F8D7DA")
_WARNING_FILL = PatternFill("solid", start_color="FFF3CD")
_MAX_WIDTH = 70


def _write_row(ws: Worksheet, values: list[Any], formats: dict[int, str] | None = None) -> int:
    ws.append(values)
    row = ws.max_row
    for column, value in enumerate(values, start=1):
        cell = ws.cell(row=row, column=column)
        # Text read from a scanned document must never be evaluated as a formula.
        if isinstance(value, str) and value.startswith("="):
            cell.data_type = "s"
        if formats and column in formats and value is not None:
            cell.number_format = formats[column]
    return row


def _finish_sheet(ws: Worksheet, columns: list[str]) -> None:
    for cell in ws[1]:
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(ws.max_row, 1)}"
    for index, title in enumerate(columns, start=1):
        longest = len(title)
        for row in ws.iter_rows(min_row=2, min_col=index, max_col=index, values_only=True):
            if row[0] is not None:
                longest = max(longest, len(str(row[0])))
        ws.column_dimensions[get_column_letter(index)].width = min(longest + 3, _MAX_WIDTH)


def header_rows(invoices: list[Invoice], alerts: list[Alert]) -> list[list[Any]]:
    alerts_per_file = Counter(alert.source_file for alert in alerts)
    return [
        [
            invoice.source_file,
            invoice.doc_type,
            invoice.vendor_name,
            format_cuit(invoice.vendor_cuit),
            invoice.issue_date,
            invoice.number,
            invoice.subtotal,
            invoice.tax,
            invoice.total,
            len(invoice.items),
            alerts_per_file.get(invoice.source_file, 0),
        ]
        for invoice in invoices
    ]


def line_rows(invoices: list[Invoice]) -> list[list[Any]]:
    return [
        [
            invoice.source_file,
            invoice.vendor_name,
            invoice.number,
            index,
            item.code,
            item.description,
            item.quantity,
            item.unit_price,
            item.amount,
        ]
        for invoice in invoices
        for index, item in enumerate(invoice.items, start=1)
    ]


def alert_rows(alerts: list[Alert]) -> list[list[Any]]:
    return [
        [
            alert.severity,
            alert.kind,
            alert.source_file,
            alert.vendor_name,
            alert.number,
            alert.detail,
        ]
        for alert in alerts
    ]


def _sum(values: list[Decimal | None]) -> Decimal | None:
    present = [v for v in values if v is not None]
    return sum(present, Decimal(0)) if present else None


def _signed(invoice: Invoice, value: Decimal | None) -> Decimal | None:
    """Credit notes subtract, whether the document prints the amount with a sign or not."""
    if value is None or not is_credit_note(invoice):
        return value
    return -abs(value)


def summary_rows(invoices: list[Invoice]) -> list[list[Any]]:
    """One row per supplier and month, with each repeated comprobante counted once.

    Suppliers are matched by CUIT when it reads well, else by name. Documents
    without amounts (remitos) count in "Comprobantes" and "Sin importe" only.
    Credit notes count as documents and subtract their amounts.
    """
    seen: set[tuple[str, str, str]] = set()
    groups: dict[tuple[str, str], list[Invoice]] = {}
    for invoice in invoices:
        key = duplicate_key(invoice)
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        vendor = normalize_cuit(invoice.vendor_cuit) or (invoice.vendor_name or "").strip().lower()
        month = f"{invoice.issue_date:%Y-%m}" if invoice.issue_date else NO_DATE
        groups.setdefault((vendor, month), []).append(invoice)

    rows = []
    for (_, month), members in groups.items():
        name = next((m.vendor_name for m in members if m.vendor_name), None) or NO_VENDOR
        cuit = next((m.vendor_cuit for m in members if m.vendor_cuit), None)
        rows.append(
            [
                name,
                format_cuit(cuit),
                month,
                len(members),
                sum(1 for m in members if m.total is None),
                _sum([_signed(m, m.subtotal) for m in members]),
                _sum([_signed(m, m.tax) for m in members]),
                _sum([_signed(m, m.total) for m in members]),
            ]
        )
    rows.sort(key=lambda row: (row[0] == NO_VENDOR, row[0].lower(), row[2]))
    return rows


def build_workbook(invoices: list[Invoice], alerts: list[Alert]) -> bytes:
    """Return the .xlsx file as bytes."""
    wb = Workbook()

    ws = wb.active
    ws.title = SHEET_HEADERS
    ws.append(HEADER_COLUMNS)
    for values in header_rows(invoices, alerts):
        _write_row(
            ws, values, {5: _DATE_FORMAT, 7: _MONEY_FORMAT, 8: _MONEY_FORMAT, 9: _MONEY_FORMAT}
        )
    _finish_sheet(ws, HEADER_COLUMNS)

    ws = wb.create_sheet(SHEET_LINES)
    ws.append(LINE_COLUMNS)
    for values in line_rows(invoices):
        _write_row(ws, values, {7: _QUANTITY_FORMAT, 8: _MONEY_FORMAT, 9: _MONEY_FORMAT})
    _finish_sheet(ws, LINE_COLUMNS)

    ws = wb.create_sheet(SHEET_ALERTS)
    ws.append(ALERT_COLUMNS)
    for alert, values in zip(alerts, alert_rows(alerts), strict=True):
        row = _write_row(ws, values)
        fill = _ERROR_FILL if alert.severity == "error" else _WARNING_FILL
        for cell in ws[row]:
            cell.fill = fill
    _finish_sheet(ws, ALERT_COLUMNS)

    ws = wb.create_sheet(SHEET_SUMMARY)
    ws.append(SUMMARY_COLUMNS)
    for values in summary_rows(invoices):
        _write_row(ws, values, {6: _MONEY_FORMAT, 7: _MONEY_FORMAT, 8: _MONEY_FORMAT})
    _finish_sheet(ws, SUMMARY_COLUMNS)

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
