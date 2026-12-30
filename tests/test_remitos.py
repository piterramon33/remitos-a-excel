"""REMITO_SIN_FACTURA: a remito that no invoice of the same supplier seems to cover."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app import models
from app.models import Invoice, LineItem
from app.validation import find_unbilled_remitos, validate

CUIT = "30-99900303-2"
OTHER_CUIT = "30-99900101-3"


def _item(code: str | None, quantity: str | None, description: str | None = None) -> LineItem:
    return LineItem(
        code=code,
        description=description,
        quantity=Decimal(quantity) if quantity is not None else None,
    )


def remito(*items: LineItem, day: date = date(2026, 3, 20), **overrides) -> Invoice:
    data = {
        "source_file": "remito.pdf",
        "doc_type": "Remito",
        "vendor_name": "Tres Teros S.A.",
        "vendor_cuit": CUIT,
        "issue_date": day,
        "number": "0002-00000391",
        "items": list(items),
    }
    data.update(overrides)
    return Invoice(**data)


def factura(*items: LineItem, day: date = date(2026, 3, 31), **overrides) -> Invoice:
    data = {
        "source_file": "factura.pdf",
        "doc_type": "Factura A",
        "vendor_name": "Tres Teros S.A.",
        "vendor_cuit": CUIT,
        "issue_date": day,
        "number": "0001-00000077",
        "items": list(items),
    }
    data.update(overrides)
    return Invoice(**data)


DELIVERED = (_item("GA-0170", "48"), _item("AR-1000", "60"))


def _kinds(alerts) -> list[str]:
    return [a.kind for a in alerts]


def test_remito_billed_by_an_invoice_of_the_same_supplier_is_fine() -> None:
    assert find_unbilled_remitos([remito(*DELIVERED), factura(*DELIVERED)]) == []


def test_codes_match_regardless_of_case_and_punctuation() -> None:
    billed = (_item("ga 0170", "48"), _item("AR1000", "60"))
    assert find_unbilled_remitos([remito(*DELIVERED), factura(*billed)]) == []


def test_one_invoice_can_cover_several_remitos() -> None:
    first = remito(_item("GA-0170", "48"), source_file="r1.pdf", number="0002-1")
    second = remito(_item("GA-0170", "12"), source_file="r2.pdf", number="0002-2")
    assert find_unbilled_remitos([first, second, factura(_item("GA-0170", "60"))]) == []


def test_lines_without_code_are_matched_by_description() -> None:
    delivered = remito(_item(None, "5", "Aceite de girasol 900 ml"))
    billed = factura(_item(None, "5", "ACEITE DE GIRASOL 900 ML"))
    assert find_unbilled_remitos([delivered, billed]) == []


def test_remito_without_any_invoice_of_its_supplier_is_reported() -> None:
    other = factura(*DELIVERED, vendor_name="Otro S.A.", vendor_cuit=OTHER_CUIT)
    [alert] = find_unbilled_remitos([remito(*DELIVERED), other])

    assert alert.kind == models.UNBILLED_REMITO
    assert alert.severity == "warning"
    assert alert.source_file == "remito.pdf"
    assert alert.number == "0002-00000391"
    assert alert.detail == (
        "No hay ninguna factura de este proveedor entre el 20/03/2026 y el 19/04/2026."
    )


def test_invoice_missing_a_line_is_named_in_the_alert() -> None:
    [alert] = find_unbilled_remitos([remito(*DELIVERED), factura(_item("GA-0170", "48"))])
    assert alert.detail == (
        "Ninguna factura de este proveedor entre el 20/03/2026 y el 19/04/2026 incluye todos "
        "sus renglones. A la más parecida, 0001-00000077 (factura.pdf), le falta: AR-1000 × 60."
    )


def test_invoice_with_a_lower_quantity_does_not_cover_the_remito() -> None:
    billed = factura(_item("GA-0170", "40"), _item("AR-1000", "60"))
    [alert] = find_unbilled_remitos([remito(*DELIVERED), billed])
    assert alert.detail.endswith("le falta: GA-0170 × 48.")


def test_the_closest_invoice_is_the_one_named() -> None:
    far = factura(_item("XX-1", "1"), source_file="lejos.pdf", number="0001-1")
    near = factura(_item("GA-0170", "48"), source_file="cerca.pdf", number="0001-2")
    [alert] = find_unbilled_remitos([remito(*DELIVERED), far, near])
    assert "0001-2 (cerca.pdf)" in alert.detail


def test_long_lists_of_missing_lines_are_shortened() -> None:
    delivered = remito(*(_item(f"C-{n}", "1") for n in range(5)))
    [alert] = find_unbilled_remitos([delivered, factura(_item("OTRO", "1"))])
    assert alert.detail.endswith("le falta: C-0 × 1, C-1 × 1, C-2 × 1 y 2 más.")


def test_invoice_before_the_remito_or_too_late_does_not_count() -> None:
    before = factura(*DELIVERED, day=date(2026, 3, 19))
    late = factura(*DELIVERED, day=date(2026, 4, 20))
    alerts = find_unbilled_remitos([remito(*DELIVERED), before, late])
    assert _kinds(alerts) == [models.UNBILLED_REMITO]
    assert alerts[0].detail.startswith("No hay ninguna factura")


def test_the_window_includes_its_last_day() -> None:
    last_day = factura(*DELIVERED, day=date(2026, 4, 19))
    assert find_unbilled_remitos([remito(*DELIVERED), last_day]) == []


def test_missing_dates_do_not_rule_an_invoice_out() -> None:
    undated = factura(*DELIVERED, issue_date=None)
    assert find_unbilled_remitos([remito(*DELIVERED), undated]) == []


def test_remito_without_date_says_it_looked_in_the_batch() -> None:
    [alert] = find_unbilled_remitos([remito(*DELIVERED, issue_date=None), factura()])
    assert "este proveedor del lote" in alert.detail


def test_supplier_is_matched_by_name_when_the_cuit_is_missing() -> None:
    delivered = remito(*DELIVERED, vendor_cuit=None)
    billed = factura(*DELIVERED, vendor_cuit=None, vendor_name="TRES TEROS S.A.")
    assert find_unbilled_remitos([delivered, billed]) == []


def test_a_credit_note_is_not_an_invoice() -> None:
    credit = factura(*DELIVERED, doc_type="Nota de crédito A")
    other = factura(vendor_cuit=OTHER_CUIT, vendor_name="Otro S.A.")
    assert _kinds(find_unbilled_remitos([remito(*DELIVERED), credit, other])) == [
        models.UNBILLED_REMITO
    ]


def test_batches_with_only_remitos_are_not_checked() -> None:
    assert find_unbilled_remitos([remito(*DELIVERED), remito(source_file="otro.pdf")]) == []


def test_remito_without_supplier_is_skipped() -> None:
    nameless = remito(*DELIVERED, vendor_cuit=None, vendor_name=None)
    assert find_unbilled_remitos([nameless, factura()]) == []


def test_validate_includes_the_check() -> None:
    alerts = validate([remito(*DELIVERED), factura(_item("GA-0170", "48"))], today=date(2026, 6, 1))
    assert models.UNBILLED_REMITO in _kinds(alerts)
