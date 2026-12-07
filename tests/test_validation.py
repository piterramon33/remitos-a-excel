from __future__ import annotations

from decimal import Decimal

import pytest

from app import models
from app.models import Invoice, LineItem
from app.validation import (
    check_cuit,
    check_totals,
    cuit_check_digit,
    find_duplicates,
    format_cuit,
    is_valid_cuit,
    normalize_cuit,
    validate,
)

D = Decimal


def invoice(**overrides) -> Invoice:
    data = {
        "source_file": "a.pdf",
        "doc_type": "Factura A",
        "vendor_name": "Proveedor Inventado S.A.",
        "vendor_cuit": "30-99900101-3",
        "number": "0001-00000001",
    }
    data.update(overrides)
    return Invoice(**data)


def line(quantity: str, unit_price: str, amount: str) -> LineItem:
    return LineItem(quantity=D(quantity), unit_price=D(unit_price), amount=D(amount))


# ----------------------------------------------------------------- CUIT


@pytest.mark.parametrize(
    "value",
    [
        "30-99900101-3",
        "30999001013",
        "30-99900202-8",
        "30 99900303 2",
        "CUIT: 30-99900404-7",
        "C.U.I.T. 30-99900505-1",
    ],
)
def test_valid_cuits(value: str) -> None:
    assert is_valid_cuit(value)


@pytest.mark.parametrize(
    "value",
    [
        "30-99900404-3",  # wrong check digit
        "30-9990010-3",  # too short
        "30-999001013-3",  # too long
        "3A-99900101-3",
        "99-99900101-0",  # unknown prefix
        "",
        None,
    ],
)
def test_invalid_cuits(value: str | None) -> None:
    assert not is_valid_cuit(value)


def test_cuit_helpers() -> None:
    assert normalize_cuit("30-99900101-3") == "30999001013"
    assert normalize_cuit("no es un cuit") is None
    assert cuit_check_digit("3099900101") == 3
    assert cuit_check_digit("3099900909") is None  # remainder 10: no valid digit exists
    assert format_cuit("30999001013") == "30-99900101-3"
    assert format_cuit("ilegible") == "ilegible"


def test_check_cuit_alerts() -> None:
    assert check_cuit(invoice()) == []

    (bad,) = check_cuit(invoice(vendor_cuit="30-99900404-3"))
    assert bad.kind == models.INVALID_CUIT and bad.severity == "error"
    assert "dígito verificador" in bad.detail

    (missing,) = check_cuit(invoice(vendor_cuit=None))
    assert missing.kind == models.MISSING_CUIT and missing.severity == "warning"


# --------------------------------------------------------------- totals


def test_factura_a_with_vat_is_not_a_false_alert() -> None:
    inv = invoice(
        items=[line("2", "100.00", "200.00"), line("1", "50.00", "50.00")],
        subtotal=D("250.00"),
        tax=D("52.50"),
        total=D("302.50"),
    )
    assert check_totals(inv) == []


def test_lines_do_not_match_subtotal() -> None:
    inv = invoice(
        items=[line("2", "100.00", "200.00")],
        subtotal=D("250.00"),
        tax=D("52.50"),
        total=D("302.50"),
    )
    (alert,) = check_totals(inv)
    assert alert.kind == models.TOTAL_MISMATCH
    assert "200,00" in alert.detail and "250,00" in alert.detail


def test_subtotal_plus_tax_does_not_match_total() -> None:
    inv = invoice(
        items=[line("1", "250.00", "250.00")],
        subtotal=D("250.00"),
        tax=D("52.50"),
        total=D("350.00"),
    )
    (alert,) = check_totals(inv)
    assert alert.kind == models.TOTAL_MISMATCH
    assert "302,50" in alert.detail and "350,00" in alert.detail


def test_factura_b_compares_lines_with_total() -> None:
    ok = invoice(items=[line("3", "10.00", "30.00")], total=D("30.00"))
    assert check_totals(ok) == []

    wrong = invoice(items=[line("3", "10.00", "30.00")], total=D("35.00"))
    (alert,) = check_totals(wrong)
    assert alert.kind == models.TOTAL_MISMATCH


def test_rounding_differences_inside_tolerance_are_ignored() -> None:
    inv = invoice(
        items=[line("3", "33.33", "99.99")],
        subtotal=D("100.00"),
        tax=D("21.00"),
        total=D("121.01"),
    )
    assert check_totals(inv, tolerance=D("0.05")) == []
    assert len(check_totals(inv, tolerance=D("0.001"))) == 2


def test_line_quantity_times_price_mismatch_is_a_warning() -> None:
    inv = invoice(items=[line("4", "25.00", "110.00")], total=D("110.00"))
    (alert,) = check_totals(inv)
    assert alert.kind == models.LINE_MISMATCH and alert.severity == "warning"
    assert "Renglón 1" in alert.detail


def test_remito_without_amounts_is_skipped() -> None:
    inv = invoice(doc_type="Remito", items=[LineItem(description="Harina", quantity=D("100"))])
    assert check_totals(inv) == []


def test_total_without_lines_is_skipped() -> None:
    assert check_totals(invoice(total=D("100.00"))) == []


# ----------------------------------------------------------- duplicates


def test_duplicates_by_vendor_and_number() -> None:
    first = invoice(source_file="a.pdf")
    again = invoice(source_file="b.pdf", vendor_cuit="30999001013", number="N° 0001-00000001")
    other = invoice(source_file="c.pdf", number="0001-00000002")

    alerts = find_duplicates([first, again, other])

    assert {a.source_file for a in alerts} == {"a.pdf", "b.pdf"}
    assert all(a.kind == models.DUPLICATE for a in alerts)
    assert "b.pdf" in next(a for a in alerts if a.source_file == "a.pdf").detail


def test_duplicate_number_formats_are_equivalent() -> None:
    alerts = find_duplicates(
        [
            invoice(source_file="a.pdf", number="0001-00000001"),
            invoice(source_file="b.pdf", number="1-1"),
        ]
    )
    assert len(alerts) == 2


def test_same_number_from_another_vendor_is_not_a_duplicate() -> None:
    alerts = find_duplicates(
        [invoice(source_file="a.pdf"), invoice(source_file="b.pdf", vendor_cuit="30-99900202-8")]
    )
    assert alerts == []


def test_same_number_but_different_document_type_is_not_a_duplicate() -> None:
    alerts = find_duplicates(
        [invoice(source_file="a.pdf"), invoice(source_file="b.pdf", doc_type="Remito")]
    )
    assert alerts == []


def test_duplicates_fall_back_to_vendor_name_without_cuit() -> None:
    alerts = find_duplicates(
        [
            invoice(source_file="a.pdf", vendor_cuit=None, vendor_name="Lácteos Pampa S.R.L."),
            invoice(source_file="b.pdf", vendor_cuit=None, vendor_name="LACTEOS PAMPA SRL"),
        ]
    )
    assert len(alerts) == 2


def test_documents_without_number_are_never_duplicates() -> None:
    assert find_duplicates([invoice(number=None), invoice(source_file="b.pdf", number=None)]) == []


def test_validate_runs_every_check() -> None:
    bad = invoice(
        vendor_cuit="30-99900404-3",
        items=[line("1", "10.00", "10.00")],
        total=D("99.00"),
    )
    twin = invoice(source_file="b.pdf", vendor_cuit="30-99900404-3")

    kinds = [a.kind for a in validate([bad, twin])]

    assert kinds.count(models.INVALID_CUIT) == 2
    assert kinds.count(models.TOTAL_MISMATCH) == 1
    assert kinds.count(models.DUPLICATE) == 2
