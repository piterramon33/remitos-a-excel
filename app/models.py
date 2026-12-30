"""Plain data structures shared by parsing, validation and the Excel writer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass
class LineItem:
    code: str | None = None
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


@dataclass
class Invoice:
    """One comprobante (factura, remito, ...) extracted from one file."""

    source_file: str
    doc_type: str | None = None
    vendor_name: str | None = None
    vendor_cuit: str | None = None
    issue_date: date | None = None
    number: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    items: list[LineItem] = field(default_factory=list)


@dataclass
class Alert:
    severity: str  # "error" | "warning"
    kind: str
    source_file: str
    detail: str
    vendor_name: str | None = None
    number: str | None = None


# Alert kinds
TOTAL_MISMATCH = "TOTAL_NO_CIERRA"
LINE_MISMATCH = "RENGLON_NO_CIERRA"
INVALID_CUIT = "CUIT_INVALIDO"
MISSING_CUIT = "CUIT_FALTANTE"
DUPLICATE = "DUPLICADO"
NUMBER_GAP = "NUMERACION_SALTEADA"
UNBILLED_REMITO = "REMITO_SIN_FACTURA"
FUTURE_DATE = "FECHA_FUTURA"
NON_STANDARD_VAT = "IVA_NO_ESTANDAR"
EXTRACTION_ERROR = "ERROR_EXTRACCION"
