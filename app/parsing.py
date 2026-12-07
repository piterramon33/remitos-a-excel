"""Turn a raw Document Intelligence ``AnalyzeResult`` (as a dict) into ``Invoice`` objects.

The input is the JSON shape returned by the REST API and by ``AnalyzeResult.as_dict()``
in the Python SDK, so the Azure extractor and the mock extractor share this parser.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.models import Invoice, LineItem

_DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%Y-%m-%d")


def parse_amount(text: str | None) -> Decimal | None:
    """Parse a number written the Argentine way (``1.234,56``) or the US way (``1,234.56``).

    Returns ``None`` when the text does not look like a number.
    """
    if text is None:
        return None
    cleaned = re.sub(r"[^\d,.\-]", "", str(text))
    if not re.search(r"\d", cleaned):
        return None
    negative = cleaned.startswith("-")
    cleaned = cleaned.replace("-", "")

    last_comma = cleaned.rfind(",")
    last_dot = cleaned.rfind(".")
    if last_comma != -1 and last_dot != -1:
        # Both present: the right-most one is the decimal separator.
        if last_comma > last_dot:
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif last_comma != -1:
        # Only commas: decimal separator unless it looks like thousands grouping (1,234,567).
        if cleaned.count(",") > 1:
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(",", ".")
    elif last_dot != -1:
        # Only dots: "1.234" and "1.234.567" are thousands in es-AR; "12.5" is a decimal.
        parts = cleaned.split(".")
        if len(parts) > 2 or (len(parts[-1]) == 3 and len(parts[0]) <= 3 and parts[0] != "0"):
            cleaned = cleaned.replace(".", "")

    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    return -value if negative else value


def parse_date(text: str | None) -> date | None:
    """Parse ``dd/mm/yyyy`` (and a few close variants). Day always comes first."""
    if not text:
        return None
    match = re.search(r"\d{1,4}[/.\-]\d{1,2}[/.\-]\d{2,4}", str(text))
    candidate = match.group(0) if match else str(text).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    return None


def _to_decimal(number: Any) -> Decimal | None:
    if number is None or isinstance(number, bool):
        return None
    try:
        return Decimal(str(number))
    except InvalidOperation:
        return None


def field_text(field: dict[str, Any] | None) -> str | None:
    if not field:
        return None
    value = field.get("valueString") or field.get("content")
    if value is None:
        return None
    value = " ".join(str(value).split())
    return value or None


def field_amount(field: dict[str, Any] | None) -> Decimal | None:
    """Read a currency/number field, falling back to the printed text."""
    if not field:
        return None
    currency = field.get("valueCurrency")
    if isinstance(currency, dict):
        value = _to_decimal(currency.get("amount"))
        if value is not None:
            return value
    for key in ("valueNumber", "valueInteger"):
        value = _to_decimal(field.get(key))
        if value is not None:
            return value
    return parse_amount(field.get("content"))


def field_date(field: dict[str, Any] | None) -> date | None:
    if not field:
        return None
    iso = field.get("valueDate")
    if iso:
        try:
            return date.fromisoformat(str(iso)[:10])
        except ValueError:
            pass
    return parse_date(field.get("content"))


def detect_doc_type(content: str | None) -> str | None:
    """Best-effort document type from the page text (the invoice model does not return it)."""
    if not content:
        return None
    text = content.upper()
    if re.search(r"\bREMITO\b", text):
        return "Remito"
    for label, name in (
        (r"NOTA\s+DE\s+CR[EÉ]DITO", "Nota de crédito"),
        (r"NOTA\s+DE\s+D[EÉ]BITO", "Nota de débito"),
        (r"FACTURA", "Factura"),
    ):
        match = re.search(label + r"(?:[ \t]+([ABCEM])\b)?", text)
        if match:
            # The letter is usually printed alone in a box, so OCR returns it as its own line.
            letter = match.group(1) or _boxed_letter(text)
            return f"{name} {letter}" if letter else name
    return None


def _boxed_letter(text: str) -> str | None:
    match = re.search(r"^[ \t]*([ABCEM])[ \t]*$", text, flags=re.MULTILINE)
    return match.group(1) if match else None


def _parse_item(item_field: dict[str, Any]) -> LineItem | None:
    obj = item_field.get("valueObject")
    if not isinstance(obj, dict):
        return None
    item = LineItem(
        code=field_text(obj.get("ProductCode")),
        description=field_text(obj.get("Description")),
        quantity=field_amount(obj.get("Quantity")),
        unit_price=field_amount(obj.get("UnitPrice")),
        amount=field_amount(obj.get("Amount")),
    )
    if all(v is None for v in (item.code, item.description, item.quantity, item.amount)):
        return None
    return item


def parse_analyze_result(raw: dict[str, Any], source_file: str) -> list[Invoice]:
    """Return one ``Invoice`` per document found in the analyze result."""
    doc_type = detect_doc_type(raw.get("content"))
    invoices: list[Invoice] = []
    for document in raw.get("documents") or []:
        fields = document.get("fields") or {}
        items_field = fields.get("Items") or {}
        items = [
            item
            for item in (_parse_item(f) for f in items_field.get("valueArray") or [])
            if item is not None
        ]
        invoices.append(
            Invoice(
                source_file=source_file,
                doc_type=doc_type,
                vendor_name=field_text(fields.get("VendorName")),
                vendor_cuit=field_text(fields.get("VendorTaxId")),
                issue_date=field_date(fields.get("InvoiceDate")),
                number=field_text(fields.get("InvoiceId")),
                subtotal=field_amount(fields.get("SubTotal")),
                tax=field_amount(fields.get("TotalTax")),
                total=field_amount(fields.get("InvoiceTotal")),
                items=items,
            )
        )
    return invoices
