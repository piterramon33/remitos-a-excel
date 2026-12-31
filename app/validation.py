"""Business checks: totals, VAT, dates, CUIT, duplicates, numbering gaps and remitos."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from app import models
from app.models import Alert, Invoice

DEFAULT_TOLERANCE = Decimal("0.05")
# Argentine VAT rates: general, reduced, services to companies, and the two special ones.
VAT_RATES = (Decimal("0.21"), Decimal("0.105"), Decimal("0.27"), Decimal("0.05"), Decimal("0.025"))
# Rounding VAT line by line can drift a little from rate x net: allow 0.05% of the net.
_VAT_RELATIVE_TOLERANCE = Decimal("0.0005")
# A supplier also invoices other customers, so big jumps between two of its numbers are
# normal. Only short runs of missing numbers suggest a lost or unsent comprobante.
MAX_REPORTED_GAP = 5
# A remito is usually invoiced within the month; later than this it is reported as unbilled.
BILLING_WINDOW_DAYS = 30
_MAX_LISTED_LINES = 3
_CUIT_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
_CUIT_PREFIXES = {"20", "23", "24", "25", "26", "27", "30", "33", "34"}


def normalize_cuit(value: str | None) -> str | None:
    """Return the 11 digits of a CUIT, or ``None`` when the text has another shape."""
    if not value:
        return None
    text = re.sub(r"(?i)c\.?\s*u\.?\s*i\.?\s*[tl]\.?\s*:?", "", value).strip()
    if not re.fullmatch(r"\d{2}[\s\-.]?\d{8}[\s\-.]?\d", text):
        return None
    return re.sub(r"\D", "", text)


def cuit_check_digit(first_ten: str) -> int | None:
    """Mod-11 check digit. ``None`` means no valid CUIT starts with those ten digits."""
    total = sum(int(d) * w for d, w in zip(first_ten, _CUIT_WEIGHTS, strict=True))
    remainder = 11 - (total % 11)
    if remainder == 11:
        return 0
    if remainder == 10:
        return None
    return remainder


def cuit_problem(value: str | None) -> str | None:
    """Explain what is wrong with a CUIT, or return ``None`` when it is valid."""
    digits = normalize_cuit(value)
    if digits is None:
        return "no tiene el formato XX-XXXXXXXX-X (11 dígitos)"
    if digits[:2] not in _CUIT_PREFIXES:
        return f"el prefijo {digits[:2]} no corresponde a un tipo de CUIT conocido"
    expected = cuit_check_digit(digits[:10])
    if expected is None or expected != int(digits[10]):
        return "el dígito verificador no coincide"
    return None


def is_valid_cuit(value: str | None) -> bool:
    return cuit_problem(value) is None


def format_cuit(value: str | None) -> str | None:
    digits = normalize_cuit(value)
    if digits is None:
        return value
    return f"{digits[:2]}-{digits[2:10]}-{digits[10]}"


def _money(value: Decimal) -> str:
    text = f"{value:,.2f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def _alert(invoice: Invoice, severity: str, kind: str, detail: str) -> Alert:
    return Alert(
        severity=severity,
        kind=kind,
        source_file=invoice.source_file,
        detail=detail,
        vendor_name=invoice.vendor_name,
        number=invoice.number,
    )


def check_cuit(invoice: Invoice) -> list[Alert]:
    if not invoice.vendor_cuit:
        return [
            _alert(invoice, "warning", models.MISSING_CUIT, "No se encontró el CUIT del proveedor.")
        ]
    problem = cuit_problem(invoice.vendor_cuit)
    if problem:
        return [
            _alert(
                invoice,
                "error",
                models.INVALID_CUIT,
                f"CUIT '{invoice.vendor_cuit}': {problem}.",
            )
        ]
    return []


def check_totals(invoice: Invoice, tolerance: Decimal = DEFAULT_TOLERANCE) -> list[Alert]:
    """Compare line items against the printed totals.

    Argentine "Factura A" prints net lines plus VAT, so lines are compared with the
    subtotal when there is one, and subtotal + tax with the total. Without a subtotal
    (Factura B/C, tickets) lines (+ tax, if printed) are compared with the total.
    Documents without amounts, like most remitos, are skipped.
    """
    alerts: list[Alert] = []

    for index, item in enumerate(invoice.items, start=1):
        if item.quantity is None or item.unit_price is None or item.amount is None:
            continue
        expected = item.quantity * item.unit_price
        if abs(expected - item.amount) > tolerance:
            alerts.append(
                _alert(
                    invoice,
                    "warning",
                    models.LINE_MISMATCH,
                    f"Renglón {index}: {item.quantity} x {_money(item.unit_price)} = "
                    f"{_money(expected)}, pero figura {_money(item.amount)}.",
                )
            )

    amounts = [item.amount for item in invoice.items if item.amount is not None]
    lines_sum = sum(amounts, Decimal("0")) if amounts else None
    tax = invoice.tax or Decimal("0")

    if invoice.subtotal is not None:
        if lines_sum is not None and abs(lines_sum - invoice.subtotal) > tolerance:
            alerts.append(
                _alert(
                    invoice,
                    "error",
                    models.TOTAL_MISMATCH,
                    f"Los renglones suman {_money(lines_sum)} y el subtotal dice "
                    f"{_money(invoice.subtotal)} (diferencia "
                    f"{_money(lines_sum - invoice.subtotal)}).",
                )
            )
        if invoice.total is not None and abs(invoice.subtotal + tax - invoice.total) > tolerance:
            alerts.append(
                _alert(
                    invoice,
                    "error",
                    models.TOTAL_MISMATCH,
                    f"Subtotal {_money(invoice.subtotal)} + impuestos {_money(tax)} = "
                    f"{_money(invoice.subtotal + tax)}, pero el total dice "
                    f"{_money(invoice.total)}.",
                )
            )
    elif (
        invoice.total is not None
        and lines_sum is not None
        and abs(lines_sum + tax - invoice.total) > tolerance
    ):
        alerts.append(
            _alert(
                invoice,
                "error",
                models.TOTAL_MISMATCH,
                f"Los renglones suman {_money(lines_sum)} (+ impuestos {_money(tax)}) "
                f"y el total dice {_money(invoice.total)}.",
            )
        )
    return alerts


def _percent(rate: Decimal) -> str:
    return f"{rate * 100:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " %"


def check_vat(invoice: Invoice, tolerance: Decimal = DEFAULT_TOLERANCE) -> list[Alert]:
    """Warn when the printed VAT is not one standard rate applied to the net subtotal.

    Only documents that print both a net subtotal and taxes are checked (Factura A).
    No VAT at all (exempt operations) is not flagged. A mix of rates, or perceptions
    included in the taxes, also land here, so this is a warning for a person to review.
    """
    subtotal, tax = invoice.subtotal, invoice.tax
    if subtotal is None or tax is None or subtotal <= 0 or tax == 0:
        return []
    allowed = max(tolerance, subtotal * _VAT_RELATIVE_TOLERANCE)
    if any(abs(subtotal * rate - tax) <= allowed for rate in VAT_RATES):
        return []
    effective = tax / subtotal
    rates = ", ".join(_percent(r) for r in VAT_RATES)
    return [
        _alert(
            invoice,
            "warning",
            models.NON_STANDARD_VAT,
            f"Los impuestos {_money(tax)} son el {_percent(effective)} del neto "
            f"{_money(subtotal)}, que no coincide con ninguna alícuota de IVA ({rates}). "
            "Puede haber alícuotas mezcladas o percepciones.",
        )
    ]


def check_date(invoice: Invoice, today: date) -> list[Alert]:
    """Warn when the issue date is later than today: usually a misread year."""
    if invoice.issue_date is None or invoice.issue_date <= today:
        return []
    return [
        _alert(
            invoice,
            "warning",
            models.FUTURE_DATE,
            f"La fecha de emisión {invoice.issue_date:%d/%m/%Y} es posterior a hoy "
            f"({today:%d/%m/%Y}).",
        )
    ]


def _normalize_text(value: str | None) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _normalize_number(value: str | None) -> str:
    """``N° 0001-00001234`` and ``1-1234`` identify the same comprobante."""
    groups = re.findall(r"\d+", value or "")
    if not groups:
        return _normalize_text(value)
    return "-".join(str(int(g)) for g in groups)


def duplicate_key(invoice: Invoice) -> tuple[str, str, str] | None:
    """Vendor + document type + number. ``None`` when there is not enough data."""
    if not invoice.number:
        return None
    vendor = normalize_cuit(invoice.vendor_cuit) or _normalize_text(invoice.vendor_name)
    if not vendor:
        return None
    return vendor, _normalize_text(invoice.doc_type), _normalize_number(invoice.number)


def find_duplicates(invoices: list[Invoice]) -> list[Alert]:
    groups: dict[tuple[str, str, str], list[Invoice]] = defaultdict(list)
    for invoice in invoices:
        key = duplicate_key(invoice)
        if key is not None:
            groups[key].append(invoice)

    alerts: list[Alert] = []
    for group in groups.values():
        if len(group) < 2:
            continue
        for invoice in group:
            others = ", ".join(o.source_file for o in group if o is not invoice)
            alerts.append(
                _alert(
                    invoice,
                    "error",
                    models.DUPLICATE,
                    f"Mismo proveedor y número que: {others}.",
                )
            )
    return alerts


def _sequence(invoice: Invoice) -> tuple[tuple[str, str, str], int, list[str]] | None:
    """Group key (vendor, type, punto de venta), sequence number and the digit groups."""
    groups = re.findall(r"\d+", invoice.number or "")
    vendor = normalize_cuit(invoice.vendor_cuit) or _normalize_text(invoice.vendor_name)
    if not groups or not vendor:
        return None
    point_of_sale = str(int(groups[-2])) if len(groups) > 1 else ""
    return (vendor, _normalize_text(invoice.doc_type), point_of_sale), int(groups[-1]), groups


def _format_sequence(groups: list[str], value: int) -> str:
    """Write ``value`` in the same shape as a known number, e.g. ``0001-00001235``."""
    last = str(value).zfill(len(groups[-1]))
    return "-".join([*groups[:-1], last]) if len(groups) > 1 else last


def find_number_gaps(invoices: list[Invoice], max_gap: int = MAX_REPORTED_GAP) -> list[Alert]:
    """Warn about short runs of missing numbers in the same supplier, type and punto de venta.

    Gaps longer than ``max_gap`` are ignored: they are usually comprobantes the supplier
    issued to other customers. Repeated numbers are left to ``find_duplicates``.
    """
    groups: dict[tuple[str, str, str], dict[int, tuple[Invoice, list[str]]]] = defaultdict(dict)
    for invoice in invoices:
        parsed = _sequence(invoice)
        if parsed is not None:
            key, value, digits = parsed
            groups[key].setdefault(value, (invoice, digits))

    alerts: list[Alert] = []
    for by_number in groups.values():
        numbers = sorted(by_number)
        for low, high in zip(numbers, numbers[1:], strict=False):
            missing = high - low - 1
            if not 1 <= missing <= max_gap:
                continue
            previous, digits = by_number[low]
            current, _ = by_number[high]
            first = _format_sequence(digits, low + 1)
            if missing == 1:
                what = f"Falta el comprobante {first}"
            else:
                last = _format_sequence(digits, high - 1)
                what = f"Faltan {missing} comprobantes ({first} a {last})"
            alerts.append(
                _alert(
                    current,
                    "warning",
                    models.NUMBER_GAP,
                    f"{what} entre {previous.number} ({previous.source_file}) y "
                    f"{current.number} ({current.source_file}).",
                )
            )
    return alerts


def _vendor_key(invoice: Invoice) -> str:
    return normalize_cuit(invoice.vendor_cuit) or _normalize_text(invoice.vendor_name)


def _is_remito(invoice: Invoice) -> bool:
    return _normalize_text(invoice.doc_type) == "remito"


def _is_factura(invoice: Invoice) -> bool:
    return _normalize_text(invoice.doc_type).startswith("factura")


def is_credit_note(invoice: Invoice) -> bool:
    """A nota de crédito: its amounts reduce what is owed to the supplier."""
    return _normalize_text(invoice.doc_type).startswith("notadecredito")


def _quantity(value: Decimal) -> str:
    return f"{value.normalize():f}".replace(".", ",")


def _remito_lines(remito: Invoice) -> list[tuple[str, Decimal | None, str]]:
    """(match key, quantity, label) for each line: by code, else by description."""
    lines = []
    for item in remito.items:
        key = _normalize_text(item.code) or _normalize_text(item.description)
        if not key:
            continue
        name = item.code or item.description or ""
        label = f"{name} × {_quantity(item.quantity)}" if item.quantity is not None else name
        lines.append((key, item.quantity, label))
    return lines


def _billed_quantities(factura: Invoice) -> dict[str, Decimal | None]:
    """Quantity per code (and per description) in an invoice. ``None``: printed without one."""
    totals: dict[str, Decimal | None] = {}
    for item in factura.items:
        for key in {_normalize_text(item.code), _normalize_text(item.description)} - {""}:
            if item.quantity is None:
                totals.setdefault(key, None)
            else:
                totals[key] = (totals.get(key) or Decimal(0)) + item.quantity
    return totals


def _missing_lines(
    lines: list[tuple[str, Decimal | None, str]], billed: dict[str, Decimal | None]
) -> list[str]:
    """Labels of the remito lines the invoice does not bill, or bills in a lower quantity."""

    def short(key: str, quantity: Decimal | None) -> bool:
        billed_quantity = billed.get(key)
        return quantity is not None and billed_quantity is not None and billed_quantity < quantity

    return [label for key, quantity, label in lines if key not in billed or short(key, quantity)]


def find_unbilled_remitos(
    invoices: list[Invoice], window_days: int = BILLING_WINDOW_DAYS
) -> list[Alert]:
    """Warn about remitos that no invoice of the same supplier seems to cover.

    An invoice covers a remito when it is dated from the remito's date up to
    ``window_days`` later and bills every remito line (same code, or description, and
    at least the same quantity, so one invoice may cover several remitos). Batches
    without any invoice are skipped: someone checking only remitos gets no noise.
    """
    facturas = [i for i in invoices if _is_factura(i)]
    if not facturas:
        return []

    alerts: list[Alert] = []
    for remito in invoices:
        vendor = _vendor_key(remito)
        if not _is_remito(remito) or not vendor:
            continue
        start = remito.issue_date
        end = start + timedelta(days=window_days) if start else None
        candidates = [
            f
            for f in facturas
            if _vendor_key(f) == vendor
            and (start is None or f.issue_date is None or start <= f.issue_date <= end)
        ]
        lines = _remito_lines(remito)
        missing_by_candidate = [
            (_missing_lines(lines, _billed_quantities(f)), f) for f in candidates
        ]
        if any(not missing for missing, _ in missing_by_candidate):
            continue

        period = f"entre el {start:%d/%m/%Y} y el {end:%d/%m/%Y}" if start and end else "del lote"
        if not missing_by_candidate:
            detail = f"No hay ninguna factura de este proveedor {period}."
        else:
            missing, closest = min(missing_by_candidate, key=lambda pair: len(pair[0]))
            shown = ", ".join(missing[:_MAX_LISTED_LINES])
            if len(missing) > _MAX_LISTED_LINES:
                shown += f" y {len(missing) - _MAX_LISTED_LINES} más"
            detail = (
                f"Ninguna factura de este proveedor {period} incluye todos sus renglones. "
                f"A la más parecida, {closest.number or 's/n'} ({closest.source_file}), "
                f"le falta: {shown}."
            )
        alerts.append(_alert(remito, "warning", models.UNBILLED_REMITO, detail))
    return alerts


def validate(
    invoices: list[Invoice],
    tolerance: Decimal = DEFAULT_TOLERANCE,
    today: date | None = None,
) -> list[Alert]:
    today = today or date.today()
    alerts: list[Alert] = []
    for invoice in invoices:
        alerts.extend(check_cuit(invoice))
        alerts.extend(check_totals(invoice, tolerance))
        alerts.extend(check_vat(invoice, tolerance))
        alerts.extend(check_date(invoice, today))
    alerts.extend(find_duplicates(invoices))
    alerts.extend(find_number_gaps(invoices))
    alerts.extend(find_unbilled_remitos(invoices))
    return alerts
