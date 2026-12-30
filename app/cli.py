"""Command line: convert every document in a folder without opening the page.

    python -m app CARPETA [--formato xlsx|csv] [--salida ARCHIVO] [--sobrescribir]

The result is written next to the documents, as ``comprobantes_AAAAMMDD_HHMMSS.xlsx``
(or ``.zip`` for CSV), unless ``--salida`` says otherwise. It reads the same
environment variables as the web app, and a ``.env`` file in the current folder.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from app.config import load_settings
from app.csv_export import build_csv_zip
from app.excel import build_workbook
from app.extraction import get_extractor
from app.pipeline import ALLOWED_EXTENSIONS, process_files

EXIT_OK = 0
EXIT_ERROR = 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app",
        description="Convierte las facturas y remitos de una carpeta en un Excel ordenado.",
    )
    parser.add_argument("carpeta", type=Path, help="carpeta con los PDF o las fotos")
    parser.add_argument(
        "--formato",
        choices=("xlsx", "csv"),
        default="xlsx",
        help="xlsx (por defecto) o csv, que genera un ZIP con un CSV por hoja",
    )
    parser.add_argument(
        "--salida",
        type=Path,
        help="archivo a generar; por defecto, uno con fecha y hora dentro de la carpeta",
    )
    parser.add_argument(
        "--sobrescribir",
        action="store_true",
        help="reemplazar el archivo de --salida si ya existe",
    )
    return parser


def _count(n: int, singular: str, plural: str | None = None) -> str:
    return f"{n} {singular if n == 1 else plural or singular + 's'}"


def find_documents(folder: Path) -> list[Path]:
    """Supported files directly inside ``folder`` (not in subfolders), sorted by name."""
    return sorted(
        (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ALLOWED_EXTENSIONS),
        key=lambda p: p.name.lower(),
    )


def main(argv: Sequence[str] | None = None) -> int:
    # A Windows console or a redirect may not cover every character a document holds.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = _parser().parse_args(argv)
    load_dotenv(Path.cwd() / ".env")

    folder: Path = args.carpeta
    if not folder.is_dir():
        print(f"No existe la carpeta {folder}.", file=sys.stderr)
        return EXIT_ERROR

    documents = find_documents(folder)
    if not documents:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        print(f"No hay documentos en {folder}. Se aceptan: {allowed}.", file=sys.stderr)
        return EXIT_ERROR

    extension = "zip" if args.formato == "csv" else "xlsx"
    output: Path = (
        args.salida or folder / f"comprobantes_{datetime.now():%Y%m%d_%H%M%S}.{extension}"
    )
    if output.exists() and not args.sobrescribir:
        print(f"{output} ya existe. Usá --sobrescribir para reemplazarlo.", file=sys.stderr)
        return EXIT_ERROR

    settings = load_settings()
    try:
        extractor = get_extractor(settings)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_ERROR

    print(f"Procesando {len(documents)} archivos de {folder} (modo {extractor.name})...")
    files = []
    for path in documents:
        # One byte past the limit is enough for the pipeline to report the file as too big.
        with path.open("rb") as handle:
            files.append((path.name, handle.read(settings.max_file_bytes + 1)))

    invoices, alerts = process_files(files, extractor, settings)
    content = (
        build_csv_zip(invoices, alerts) if extension == "zip" else build_workbook(invoices, alerts)
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(content)

    lines = sum(len(i.items) for i in invoices)
    errors = sum(1 for a in alerts if a.severity == "error")
    print(
        f"{_count(len(invoices), 'comprobante')}, {_count(lines, 'renglón', 'renglones')}, "
        f"{_count(len(alerts), 'alerta')} ({_count(errors, 'error', 'errores')}, "
        f"{_count(len(alerts) - errors, 'aviso')})."
    )
    for alert in alerts:
        print(f"  [{alert.severity}] {alert.kind} · {alert.source_file}: {alert.detail}")
    print(f"Listo: {output}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
