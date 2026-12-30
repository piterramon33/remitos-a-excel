"""``python -m app CARPETA``: convert a folder from the command line."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app import models
from app.cli import EXIT_ERROR, EXIT_OK, find_documents, main
from app.csv_export import CSV_FILES
from tests.conftest import SAMPLES_DIR


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A copy of the samples in a temp folder, in mock mode, with no .env around."""
    monkeypatch.setenv("EXTRACTOR", "mock")
    monkeypatch.delenv("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT", raising=False)
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "remitos"
    target.mkdir()
    for sample in SAMPLES_DIR.glob("*.pdf"):
        shutil.copy(sample, target / sample.name)
    return target


def _outputs(folder: Path, suffix: str) -> list[Path]:
    return sorted(folder.glob(f"comprobantes_*.{suffix}"))


def test_folder_becomes_a_workbook_next_to_the_documents(folder, capsys) -> None:
    assert main([str(folder)]) == EXIT_OK

    [output] = _outputs(folder, "xlsx")
    wb = load_workbook(output)
    assert wb.sheetnames == ["Cabeceras", "Renglones", "Alertas", "Resumen"]
    assert wb["Cabeceras"].max_row == 6

    printed = capsys.readouterr().out
    assert "Procesando 5 archivos" in printed
    assert "5 comprobantes, 20 renglones, 4 alertas (4 errores, 0 avisos)." in printed
    assert models.INVALID_CUIT in printed
    assert f"Listo: {output}" in printed


def test_csv_format_writes_the_zip(folder) -> None:
    assert main([str(folder), "--formato", "csv"]) == EXIT_OK

    [output] = _outputs(folder, "zip")
    with zipfile.ZipFile(output) as archive:
        assert sorted(archive.namelist()) == sorted(CSV_FILES)


def test_output_path_can_be_chosen(folder, tmp_path) -> None:
    output = tmp_path / "salidas" / "marzo.xlsx"
    assert main([str(folder), "--salida", str(output)]) == EXIT_OK
    assert output.is_file()
    assert _outputs(folder, "xlsx") == []


def test_existing_output_is_kept_unless_asked(folder, tmp_path, capsys) -> None:
    output = tmp_path / "marzo.xlsx"
    output.write_bytes(b"no tocar")

    assert main([str(folder), "--salida", str(output)]) == EXIT_ERROR
    assert output.read_bytes() == b"no tocar"
    assert "--sobrescribir" in capsys.readouterr().err

    assert main([str(folder), "--salida", str(output), "--sobrescribir"]) == EXIT_OK
    assert output.read_bytes().startswith(b"PK")


def test_only_supported_files_in_the_folder_itself_are_read(folder) -> None:
    (folder / "notas.txt").write_text("no es un comprobante", encoding="utf-8")
    (folder / "viejo").mkdir()
    shutil.copy(SAMPLES_DIR / "remito_tres_teros.pdf", folder / "viejo" / "otro.pdf")

    names = [p.name for p in find_documents(folder)]
    assert len(names) == 5
    assert "notas.txt" not in names
    assert "otro.pdf" not in names


def test_a_file_the_extractor_cannot_read_becomes_an_alert(folder, capsys) -> None:
    (folder / "desconocido.pdf").write_bytes(b"%PDF-1.4 nada")

    assert main([str(folder)]) == EXIT_OK
    printed = capsys.readouterr().out
    assert "Procesando 6 archivos" in printed
    assert f"{models.EXTRACTION_ERROR} · desconocido.pdf" in printed


def test_missing_folder_is_an_error(tmp_path, capsys) -> None:
    assert main([str(tmp_path / "no_existe")]) == EXIT_ERROR
    assert "No existe la carpeta" in capsys.readouterr().err


def test_folder_without_documents_is_an_error(tmp_path, capsys) -> None:
    (tmp_path / "notas.txt").write_text("hola", encoding="utf-8")
    assert main([str(tmp_path)]) == EXIT_ERROR
    assert "No hay documentos" in capsys.readouterr().err


def test_azure_mode_without_endpoint_is_an_error(folder, monkeypatch, capsys) -> None:
    monkeypatch.setenv("EXTRACTOR", "azure")
    assert main([str(folder)]) == EXIT_ERROR
    assert "AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT" in capsys.readouterr().err
    assert _outputs(folder, "xlsx") == []


def test_unknown_format_is_rejected_by_the_parser(folder) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([str(folder), "--formato", "pdf"])
    assert exit_info.value.code == 2
