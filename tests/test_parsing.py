from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest

from app.extraction.mock import RESPONSES_DIR, MockExtractor
from app.parsing import (
    detect_doc_type,
    field_amount,
    field_date,
    parse_amount,
    parse_analyze_result,
    parse_date,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.234,56", "1234.56"),
        ("$ 1.234.567,80", "1234567.80"),
        ("1,234.56", "1234.56"),
        ("1234,5", "1234.5"),
        ("1234.5", "1234.5"),
        ("1.234", "1234"),
        ("12.345.678", "12345678"),
        ("0.500", "0.500"),
        ("12", "12"),
        ("-1.500,00", "-1500.00"),
        ("ARS 28.450,00", "28450.00"),
    ],
)
def test_parse_amount(text: str, expected: str) -> None:
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", [None, "", "s/valor", "--", ","])
def test_parse_amount_rejects_non_numbers(text: str | None) -> None:
    assert parse_amount(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12/03/2026", date(2026, 3, 12)),
        ("Fecha: 05-11-2025", date(2025, 11, 5)),
        ("1/2/26", date(2026, 2, 1)),
        ("2026-03-12", date(2026, 3, 12)),
        ("31.12.2025", date(2025, 12, 31)),
    ],
)
def test_parse_date_is_day_first(text: str, expected: date) -> None:
    assert parse_date(text) == expected


@pytest.mark.parametrize("text", [None, "", "marzo", "32/01/2026"])
def test_parse_date_rejects_garbage(text: str | None) -> None:
    assert parse_date(text) is None


def test_field_amount_prefers_typed_value() -> None:
    field = {"type": "currency", "valueCurrency": {"amount": 1500.5}, "content": "9.999,99"}
    assert field_amount(field) == Decimal("1500.5")


def test_field_amount_falls_back_to_printed_text() -> None:
    assert field_amount({"type": "currency", "content": "$ 28.450,00"}) == Decimal("28450.00")
    assert field_amount({"type": "number", "valueNumber": 12}) == Decimal("12")
    assert field_amount(None) is None


def test_field_date_falls_back_to_printed_text() -> None:
    assert field_date({"type": "date", "content": "18/03/2026"}) == date(2026, 3, 18)
    assert field_date({"type": "date", "valueDate": "2026-03-18"}) == date(2026, 3, 18)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("A\nORIGINAL\nAcme\nFACTURA\nN° 0001-00000001", "Factura A"),
        ("FACTURA B\nN° 0001-00000001", "Factura B"),
        ("Factura\nN° 12", "Factura"),
        ("R\nREMITO\nN° 0002-00000391", "Remito"),
        ("NOTA DE CRÉDITO A", "Nota de crédito A"),
        ("presupuesto", None),
        (None, None),
    ],
)
def test_detect_doc_type(content: str | None, expected: str | None) -> None:
    assert detect_doc_type(content) == expected


def test_parse_priced_invoice_from_saved_response() -> None:
    raw = json.loads((RESPONSES_DIR / "factura_a_el_nandu.json").read_text(encoding="utf-8"))

    (invoice,) = parse_analyze_result(raw, "factura_a_el_nandu.pdf")

    assert invoice.source_file == "factura_a_el_nandu.pdf"
    assert invoice.doc_type == "Factura A"
    assert invoice.vendor_name == "Distribuidora El Ñandú Ficticio S.A."
    assert invoice.vendor_cuit == "30-71234501-9"
    assert invoice.issue_date == date(2026, 3, 12)
    assert invoice.number == "0003-00001842"
    assert invoice.subtotal == Decimal("842104.0")
    assert invoice.tax == Decimal("176841.84")
    assert invoice.total == Decimal("1018945.84")
    assert len(invoice.items) == 4
    first = invoice.items[0]
    assert first.code == "YM-0500"
    assert first.description == "Yerba mate suave 500 g x 10 un"
    assert first.quantity == Decimal("12")
    assert first.unit_price == Decimal("28450")
    assert first.amount == Decimal("341400")


def test_parse_remito_has_quantities_but_no_amounts() -> None:
    raw = MockExtractor().analyze("remito_tres_teros.pdf", b"%PDF")

    (invoice,) = parse_analyze_result(raw, "remito_tres_teros.pdf")

    assert invoice.doc_type == "Remito"
    assert invoice.total is None and invoice.subtotal is None and invoice.tax is None
    assert [item.quantity for item in invoice.items] == [
        Decimal(n) for n in ("48", "60", "100", "36", "24")
    ]
    assert all(item.unit_price is None and item.amount is None for item in invoice.items)


def test_parse_tolerates_missing_and_empty_fields() -> None:
    raw = {
        "content": "FACTURA C",
        "documents": [
            {
                "fields": {
                    "VendorName": {"type": "string", "content": "  Kiosco   Inventado  "},
                    "InvoiceTotal": {"type": "currency", "content": "1.250,00"},
                    "Items": {
                        "type": "array",
                        "valueArray": [
                            {"type": "object", "valueObject": {}},
                            {"type": "string", "content": "not an object"},
                            {
                                "type": "object",
                                "valueObject": {
                                    "Description": {"type": "string", "valueString": "Alfajor"},
                                    "Amount": {"type": "currency", "content": "1.250,00"},
                                },
                            },
                        ],
                    },
                }
            }
        ],
    }

    (invoice,) = parse_analyze_result(raw, "foto.jpg")

    assert invoice.vendor_name == "Kiosco Inventado"
    assert invoice.vendor_cuit is None and invoice.number is None and invoice.issue_date is None
    assert invoice.total == Decimal("1250.00")
    assert len(invoice.items) == 1
    assert invoice.items[0].description == "Alfajor"


def test_parse_result_without_documents() -> None:
    assert parse_analyze_result({"content": "", "documents": []}, "vacio.pdf") == []
    assert parse_analyze_result({}, "vacio.pdf") == []
