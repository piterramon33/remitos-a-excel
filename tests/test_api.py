"""End to end in mock mode: upload the sample documents, open the returned workbook."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app import models
from app.config import Settings
from app.excel import ALERT_COLUMNS, HEADER_COLUMNS, LINE_COLUMNS, SUMMARY_COLUMNS, build_workbook
from app.extraction import get_extractor
from app.models import Invoice, LineItem

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _upload(files: list[tuple[str, bytes]]) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("files", (name, content, "application/pdf")) for name, content in files]


def _rows(sheet) -> list[dict]:
    rows = list(sheet.iter_rows(values_only=True))
    return [dict(zip(rows[0], row, strict=True)) for row in rows[1:]]


def test_health_reports_mock_mode(client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "extractor": "mock"}


def test_index_page_is_served(client) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "Remitos a Excel" in response.text


def test_samples_are_listed_and_downloadable(client) -> None:
    names = client.get("/api/samples").json()["samples"]
    assert len(names) == 5
    pdf = client.get(f"/samples/{names[0]}")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_convert_samples_returns_workbook_with_four_sheets(client, sample_files) -> None:
    response = client.post("/api/convert", files=_upload(sample_files))

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX
    assert response.headers["content-disposition"].endswith('.xlsx"')
    assert response.headers["x-comprobantes"] == "5"
    assert response.headers["x-renglones"] == "20"
    assert response.headers["x-alertas"] == "5"

    wb = load_workbook(BytesIO(response.content))
    assert wb.sheetnames == ["Cabeceras", "Renglones", "Alertas", "Resumen"]
    assert [c.value for c in wb["Cabeceras"][1]] == HEADER_COLUMNS
    assert [c.value for c in wb["Renglones"][1]] == LINE_COLUMNS
    assert [c.value for c in wb["Alertas"][1]] == ALERT_COLUMNS
    assert [c.value for c in wb["Resumen"][1]] == SUMMARY_COLUMNS

    headers = {row["Archivo"]: row for row in _rows(wb["Cabeceras"])}
    assert len(headers) == 5
    nandu = headers["factura_a_el_nandu.pdf"]
    assert nandu["Tipo"] == "Factura A"
    assert nandu["Proveedor"] == "Distribuidora El Ñandú Ficticio S.A."
    assert nandu["CUIT"] == "30-99900101-3"
    assert nandu["Fecha"] == datetime(2026, 3, 12)
    assert nandu["Número"] == "0003-00001842"
    assert nandu["Total"] == pytest.approx(1018945.84)
    assert nandu["Renglones"] == 4
    assert headers["remito_tres_teros.pdf"]["Total"] is None

    lines = _rows(wb["Renglones"])
    assert len(lines) == 20
    assert lines[0]["Código"] == "YM-0500"
    assert lines[0]["Cantidad"] == 12
    assert lines[0]["Precio unitario"] == pytest.approx(28450)
    assert lines[0]["Subtotal"] == pytest.approx(341400)

    alerts = _rows(wb["Alertas"])
    by_kind: dict[str, set[str]] = {}
    for alert in alerts:
        by_kind.setdefault(alert["Tipo"], set()).add(alert["Archivo"])
    assert by_kind == {
        models.TOTAL_MISMATCH: {"factura_a_lacteos_pampa.pdf"},
        models.INVALID_CUIT: {"factura_b_bebidas_litoral.pdf"},
        models.DUPLICATE: {"factura_a_el_nandu.pdf", "factura_a_el_nandu_reenviada.pdf"},
        models.UNBILLED_REMITO: {"remito_tres_teros.pdf"},
    }

    # The re-sent El Ñandú invoice is counted once, and the remito has no amounts.
    summary = {row["Proveedor"]: row for row in _rows(wb["Resumen"])}
    assert len(summary) == 4
    assert {row["Mes"] for row in summary.values()} == {"2026-03"}
    nandu_month = summary["Distribuidora El Ñandú Ficticio S.A."]
    assert nandu_month["Comprobantes"] == 1
    assert nandu_month["Total"] == pytest.approx(1018945.84)
    teros = summary["Almacen Mayorista Tres Teros Inventados S.A."]
    assert teros["Sin importe"] == 1
    assert teros["Total"] is None


def test_unknown_and_unsupported_files_become_alerts(client, sample_files) -> None:
    files = [
        sample_files[0],
        ("otra_factura.pdf", b"%PDF-1.4 not a known sample"),
        ("notas.txt", b"hola"),
        ("vacio.pdf", b""),
    ]

    response = client.post("/api/convert", files=_upload(files))

    assert response.status_code == 200
    assert response.headers["x-comprobantes"] == "1"
    alerts = _rows(load_workbook(BytesIO(response.content))["Alertas"])
    errors = {a["Archivo"]: a["Detalle"] for a in alerts if a["Tipo"] == models.EXTRACTION_ERROR}
    assert set(errors) == {"otra_factura.pdf", "notas.txt", "vacio.pdf"}
    assert "mock" in errors["otra_factura.pdf"]
    assert "no soportado" in errors["notas.txt"]


def test_oversized_file_is_reported(client, sample_files) -> None:
    client.app.state.settings = Settings(max_file_mb=1)
    name = sample_files[0][0]
    big = b"%PDF" + b"0" * (1024 * 1024 + 10)

    response = client.post("/api/convert", files=_upload([(name, big)]))

    assert response.status_code == 200
    (alert,) = _rows(load_workbook(BytesIO(response.content))["Alertas"])
    assert alert["Tipo"] == models.EXTRACTION_ERROR and "1 MB" in alert["Detalle"]


def test_too_many_files_is_rejected(client, sample_files) -> None:
    client.app.state.settings = Settings(max_files=2)
    response = client.post("/api/convert", files=_upload(sample_files))
    assert response.status_code == 400


def test_request_without_files_is_rejected(client) -> None:
    assert client.post("/api/convert").status_code == 422


def test_workbook_never_turns_scanned_text_into_formulas() -> None:
    hostile = Invoice(
        source_file="x.pdf",
        vendor_name='=HYPERLINK("http://example.invalid","click")',
        items=[LineItem(description="=1+1", quantity=None)],
    )

    wb = load_workbook(BytesIO(build_workbook([hostile], [])))

    vendor_cell = wb["Cabeceras"]["C2"]
    description_cell = wb["Renglones"]["F2"]
    assert vendor_cell.data_type == "s" and vendor_cell.value.startswith("=HYPERLINK")
    assert description_cell.data_type == "s" and description_cell.value == "=1+1"


def test_azure_mode_requires_an_endpoint() -> None:
    with pytest.raises(RuntimeError, match="AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT"):
        get_extractor(Settings(extractor="azure"))
    with pytest.raises(RuntimeError, match="Unknown EXTRACTOR"):
        get_extractor(Settings(extractor="otro"))


def test_azure_extractor_can_be_built_without_network() -> None:
    extractor = get_extractor(
        Settings(
            extractor="azure",
            azure_endpoint="https://example.cognitiveservices.azure.com/",
            azure_key="not-a-real-key",
        )
    )
    assert extractor.name == "azure"
