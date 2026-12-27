from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app import models
from app.models import Invoice, LineItem
from app.validation import (
    check_cuit,
    check_date,
    check_totals,
    check_vat,
    cuit_check_digit,
    find_duplicates,
    find_number_gaps,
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


# ------------------------------------------------------------------ VAT


@pytest.mark.parametrize(
    ("subtotal", "tax"),
    [
        ("1000.00", "210.00"),  # 21 %
        ("1000.00", "105.00"),  # 10,5 %
        ("1000.00", "270.00"),  # 27 %
        ("1000.00", "50.00"),  # 5 %
        ("1000.00", "25.00"),  # 2,5 %
        ("842104.00", "176841.84"),  # a real sample: 21 % to the cent
        ("100000.00", "21030.00"),  # 21 % with line-by-line rounding drift (0,03 %)
    ],
)
def test_standard_vat_rates_are_accepted(subtotal: str, tax: str) -> None:
    assert check_vat(invoice(subtotal=D(subtotal), tax=D(tax))) == []


def test_vat_that_matches_no_rate_is_a_warning() -> None:
    (alert,) = check_vat(invoice(subtotal=D("1000.00"), tax=D("180.00")))
    assert alert.kind == models.NON_STANDARD_VAT and alert.severity == "warning"
    assert "18 %" in alert.detail and "1.000,00" in alert.detail and "180,00" in alert.detail


def test_vat_check_skips_documents_without_net_or_vat() -> None:
    assert check_vat(invoice(total=D("121.00"))) == []  # Factura B: no net subtotal
    assert check_vat(invoice(subtotal=D("100.00"))) == []  # no taxes printed
    assert check_vat(invoice(subtotal=D("100.00"), tax=D("0"))) == []  # exempt
    assert check_vat(invoice(subtotal=D("0"), tax=D("10.00"))) == []


# ---------------------------------------------------------------- dates


def test_future_issue_date_is_a_warning() -> None:
    today = date(2026, 3, 20)
    (alert,) = check_date(invoice(issue_date=date(2027, 3, 12)), today)
    assert alert.kind == models.FUTURE_DATE and alert.severity == "warning"
    assert "12/03/2027" in alert.detail and "20/03/2026" in alert.detail


def test_past_today_and_missing_dates_are_fine() -> None:
    today = date(2026, 3, 20)
    assert check_date(invoice(issue_date=date(2026, 3, 12)), today) == []
    assert check_date(invoice(issue_date=today), today) == []
    assert check_date(invoice(issue_date=None), today) == []


def test_validate_includes_vat_and_date_checks() -> None:
    inv = invoice(subtotal=D("1000.00"), tax=D("180.00"), issue_date=date(2030, 1, 1))
    kinds = [a.kind for a in validate([inv], today=date(2026, 3, 20))]
    assert models.NON_STANDARD_VAT in kinds and models.FUTURE_DATE in kinds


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


# ----------------------------------------------------------- numbering gaps


def test_one_missing_number_is_reported_on_the_later_document() -> None:
    alerts = find_number_gaps(
        [
            invoice(source_file="a.pdf", number="0001-00001234"),
            invoice(source_file="c.pdf", number="0001-00001236"),
        ]
    )
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.kind == models.NUMBER_GAP
    assert alert.severity == "warning"
    assert alert.source_file == "c.pdf"
    assert "Falta el comprobante 0001-00001235" in alert.detail
    assert "a.pdf" in alert.detail


def test_several_missing_numbers_are_listed_as_a_range() -> None:
    alerts = find_number_gaps(
        [
            invoice(source_file="b.pdf", number="0001-00000010"),
            invoice(source_file="a.pdf", number="0001-00000006"),
        ]
    )
    assert len(alerts) == 1
    assert "Faltan 3 comprobantes (0001-00000007 a 0001-00000009)" in alerts[0].detail


def test_consecutive_numbers_and_long_jumps_are_fine() -> None:
    alerts = find_number_gaps(
        [
            invoice(source_file="a.pdf", number="0001-00000001"),
            invoice(source_file="b.pdf", number="0001-00000002"),
            invoice(source_file="c.pdf", number="0001-00000100"),
        ]
    )
    assert alerts == []


def test_gap_limit_is_inclusive() -> None:
    docs = [
        invoice(source_file="a.pdf", number="1-1"),
        invoice(source_file="b.pdf", number="1-7"),
    ]
    assert len(find_number_gaps(docs)) == 1
    assert find_number_gaps(docs, max_gap=4) == []


def test_gaps_are_counted_per_vendor_type_and_point_of_sale() -> None:
    alerts = find_number_gaps(
        [
            invoice(source_file="a.pdf", number="0001-00000001"),
            invoice(source_file="b.pdf", number="0002-00000003"),
            invoice(source_file="c.pdf", number="0001-00000003", doc_type="Remito"),
            invoice(source_file="d.pdf", number="0001-00000003", vendor_cuit="30-99900202-8"),
        ]
    )
    assert alerts == []


def test_duplicates_do_not_create_gaps() -> None:
    alerts = find_number_gaps(
        [
            invoice(source_file="a.pdf", number="0001-00000001"),
            invoice(source_file="b.pdf", number="1-1"),
            invoice(source_file="c.pdf", number="0001-00000002"),
        ]
    )
    assert alerts == []


def test_documents_without_number_or_vendor_are_skipped() -> None:
    alerts = find_number_gaps(
        [
            invoice(source_file="a.pdf", number=None),
            invoice(source_file="b.pdf", vendor_cuit=None, vendor_name=None, number="1-3"),
            invoice(source_file="c.pdf", number="1-5"),
        ]
    )
    assert alerts == []


def test_validate_includes_number_gaps() -> None:
    alerts = validate(
        [
            invoice(source_file="a.pdf", number="0001-00000001"),
            invoice(source_file="b.pdf", number="0001-00000003"),
        ],
        today=date(2026, 3, 20),
    )
    assert any(a.kind == models.NUMBER_GAP for a in alerts)
