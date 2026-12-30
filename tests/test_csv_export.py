"""The CSV option: a ZIP with one CSV per sheet, readable by Excel in Spanish."""

from __future__ import annotations

import csv
import zipfile
from datetime import date
from decimal import Decimal
from io import BytesIO, StringIO

import pytest

from app.csv_export import CSV_FILES, build_csv_zip, csv_value
from app.excel import ALERT_COLUMNS, HEADER_COLUMNS, LINE_COLUMNS, SUMMARY_COLUMNS
from app.models import Invoice, LineItem


def _upload(files: list[tuple[str, bytes]]) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("files", (name, content, "application/pdf")) for name, content in files]


def _read_zip(content: bytes) -> dict[str, list[list[str]]]:
    tables: dict[str, list[list[str]]] = {}
    with zipfile.ZipFile(BytesIO(content)) as archive:
        for name in archive.namelist():
            raw = archive.read(name)
            assert raw.startswith(b"\xef\xbb\xbf"), f"{name} has no UTF-8 BOM"
            text = raw.decode("utf-8-sig")
            tables[name] = list(csv.reader(StringIO(text), delimiter=";"))
    return tables


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ""),
        (Decimal("1018945.84"), "1018945,84"),
        (Decimal("12"), "12"),
        (date(2026, 3, 12), "12/03/2026"),
        (4, "4"),
        ("Factura A", "Factura A"),
        ("0003-00001842", "0003-00001842"),
        ("=1+1", "'=1+1"),
        ("+54 11", "'+54 11"),
        ("-algo", "'-algo"),
        ("@SUM(A1)", "'@SUM(A1)"),
    ],
)
def test_csv_value(value, expected) -> None:
    assert csv_value(value) == expected


def test_convert_samples_as_csv_returns_a_zip_with_four_tables(client, sample_files) -> None:
    response = client.post("/api/convert?format=csv", files=_upload(sample_files))

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"].endswith('.zip"')
    assert response.headers["x-comprobantes"] == "5"
    assert response.headers["x-alertas"] == "5"

    tables = _read_zip(response.content)
    assert sorted(tables) == sorted(CSV_FILES)
    assert tables["cabeceras.csv"][0] == HEADER_COLUMNS
    assert tables["renglones.csv"][0] == LINE_COLUMNS
    assert tables["alertas.csv"][0] == ALERT_COLUMNS
    assert tables["resumen.csv"][0] == SUMMARY_COLUMNS
    assert len(tables["cabeceras.csv"]) == 6
    assert len(tables["renglones.csv"]) == 21
    assert len(tables["alertas.csv"]) == 6
    assert len(tables["resumen.csv"]) == 5

    headers = {
        row[0]: dict(zip(HEADER_COLUMNS, row, strict=True)) for row in tables["cabeceras.csv"][1:]
    }
    nandu = headers["factura_a_el_nandu.pdf"]
    assert nandu["Proveedor"] == "Distribuidora El Ñandú Ficticio S.A."
    assert nandu["Fecha"] == "12/03/2026"
    assert nandu["Total"] == "1018945,84"
    assert headers["remito_tres_teros.pdf"]["Total"] == ""


def test_unknown_format_is_rejected(client, sample_files) -> None:
    response = client.post("/api/convert?format=pdf", files=_upload(sample_files[:1]))
    assert response.status_code == 422


def test_csv_never_turns_scanned_text_into_formulas() -> None:
    hostile = Invoice(
        source_file="x.pdf",
        vendor_name='=HYPERLINK("http://example.invalid","click")',
        items=[LineItem(description="=1+1")],
    )
    tables = _read_zip(build_csv_zip([hostile], []))
    assert tables["cabeceras.csv"][1][2].startswith("'=HYPERLINK")
    assert tables["renglones.csv"][1][5] == "'=1+1"
