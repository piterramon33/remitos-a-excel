"""The Resumen sheet: totals per supplier and month."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.excel import NO_DATE, NO_VENDOR, SUMMARY_COLUMNS, summary_rows
from app.models import Invoice

CUIT_A = "30-99900101-3"
CUIT_B = "30-71234567-1"


def _invoice(
    source: str,
    *,
    vendor: str | None = "Proveedor A",
    cuit: str | None = CUIT_A,
    day: date | None = date(2026, 3, 10),
    number: str | None = None,
    doc_type: str = "Factura A",
    subtotal: str | None = "100.00",
    tax: str | None = "21.00",
    total: str | None = "121.00",
) -> Invoice:
    return Invoice(
        source_file=source,
        doc_type=doc_type,
        vendor_name=vendor,
        vendor_cuit=cuit,
        issue_date=day,
        number=number,
        subtotal=Decimal(subtotal) if subtotal else None,
        tax=Decimal(tax) if tax else None,
        total=Decimal(total) if total else None,
    )


def _as_dicts(invoices: list[Invoice]) -> list[dict]:
    return [dict(zip(SUMMARY_COLUMNS, row, strict=True)) for row in summary_rows(invoices)]


def test_same_supplier_and_month_are_added_up() -> None:
    rows = _as_dicts(
        [
            _invoice("a.pdf", number="0001-00000001"),
            _invoice("b.pdf", number="0001-00000002", day=date(2026, 3, 25)),
        ]
    )
    assert rows == [
        {
            "Proveedor": "Proveedor A",
            "CUIT": CUIT_A,
            "Mes": "2026-03",
            "Comprobantes": 2,
            "Sin importe": 0,
            "Subtotal": Decimal("200.00"),
            "Impuestos": Decimal("42.00"),
            "Total": Decimal("242.00"),
        }
    ]


def test_months_get_their_own_rows_in_order() -> None:
    rows = _as_dicts(
        [
            _invoice("abril.pdf", day=date(2026, 4, 2)),
            _invoice("marzo.pdf", day=date(2026, 3, 2)),
        ]
    )
    assert [r["Mes"] for r in rows] == ["2026-03", "2026-04"]


def test_suppliers_are_matched_by_cuit_even_if_the_name_differs() -> None:
    rows = _as_dicts(
        [
            _invoice("a.pdf", vendor="Proveedor A S.A."),
            _invoice("b.pdf", vendor="PROVEEDOR A SA", cuit="30999001013"),
        ]
    )
    assert len(rows) == 1
    assert rows[0]["Proveedor"] == "Proveedor A S.A."
    assert rows[0]["Comprobantes"] == 2


def test_different_suppliers_are_sorted_by_name() -> None:
    rows = _as_dicts(
        [
            _invoice("z.pdf", vendor="Zeta SRL", cuit=CUIT_B),
            _invoice("a.pdf", vendor="alfa SA"),
        ]
    )
    assert [r["Proveedor"] for r in rows] == ["alfa SA", "Zeta SRL"]


def test_a_repeated_comprobante_is_counted_once() -> None:
    rows = _as_dicts(
        [
            _invoice("original.pdf", number="0003-00001842"),
            _invoice("reenviada.pdf", number="3-1842"),
        ]
    )
    assert rows[0]["Comprobantes"] == 1
    assert rows[0]["Total"] == Decimal("121.00")


def test_documents_without_amounts_are_counted_apart() -> None:
    rows = _as_dicts(
        [
            _invoice("factura.pdf"),
            _invoice("remito.pdf", doc_type="Remito", subtotal=None, tax=None, total=None),
        ]
    )
    assert rows[0]["Comprobantes"] == 2
    assert rows[0]["Sin importe"] == 1
    assert rows[0]["Total"] == Decimal("121.00")


def test_only_remitos_leave_the_amounts_empty() -> None:
    rows = _as_dicts([_invoice("remito.pdf", subtotal=None, tax=None, total=None)])
    assert rows[0]["Subtotal"] is None
    assert rows[0]["Total"] is None


def test_missing_supplier_and_date_go_last_with_a_label() -> None:
    rows = _as_dicts(
        [
            _invoice("sin_datos.pdf", vendor=None, cuit=None, day=None),
            _invoice("ok.pdf"),
        ]
    )
    assert rows[-1]["Proveedor"] == NO_VENDOR
    assert rows[-1]["Mes"] == NO_DATE
    assert rows[0]["Proveedor"] == "Proveedor A"


def test_no_invoices_means_no_rows() -> None:
    assert summary_rows([]) == []


def test_credit_notes_subtract_from_the_month() -> None:
    rows = _as_dicts(
        [
            _invoice("factura.pdf", number="0001-00000010"),
            _invoice(
                "nota.pdf",
                number="0001-00000003",
                doc_type="Nota de crédito A",
                subtotal="40.00",
                tax="8.40",
                total="48.40",
            ),
        ]
    )
    assert rows[0]["Comprobantes"] == 2
    assert rows[0]["Subtotal"] == Decimal("60.00")
    assert rows[0]["Impuestos"] == Decimal("12.60")
    assert rows[0]["Total"] == Decimal("72.60")


def test_a_credit_note_printed_with_a_minus_sign_is_not_added_back() -> None:
    rows = _as_dicts(
        [
            _invoice("factura.pdf"),
            _invoice(
                "nota.pdf", doc_type="NOTA DE CREDITO B", subtotal=None, tax=None, total="-21.00"
            ),
        ]
    )
    assert rows[0]["Total"] == Decimal("100.00")


def test_a_month_with_only_a_credit_note_is_negative() -> None:
    rows = _as_dicts([_invoice("nota.pdf", doc_type="Nota de crédito C", subtotal=None, tax=None)])
    assert rows[0]["Total"] == Decimal("-121.00")


def test_debit_notes_add_like_invoices() -> None:
    rows = _as_dicts(
        [
            _invoice("factura.pdf", number="0001-00000001"),
            _invoice("debito.pdf", number="0001-00000002", doc_type="Nota de débito A"),
        ]
    )
    assert rows[0]["Total"] == Decimal("242.00")
