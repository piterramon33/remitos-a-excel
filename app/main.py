"""FastAPI app: a drag-and-drop page and one endpoint that returns the Excel or CSV files."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import load_settings
from app.csv_export import build_csv_zip
from app.excel import build_workbook
from app.extraction import get_extractor
from app.pipeline import process_files

STATIC_DIR = Path(__file__).parent / "static"
SAMPLES_DIR = Path(__file__).parent.parent / "samples"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ZIP_MEDIA_TYPE = "application/zip"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    app.state.settings = settings
    app.state.extractor = get_extractor(settings)
    yield


app = FastAPI(
    title="remitos-a-excel",
    version=__version__,
    description="Facturas y remitos en PDF o foto, convertidos a un Excel ordenado.",
    lifespan=lifespan,
)

if SAMPLES_DIR.is_dir():
    app.mount("/samples", StaticFiles(directory=SAMPLES_DIR), name="samples")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health(request: Request) -> dict[str, str]:
    return {"status": "ok", "extractor": request.app.state.extractor.name}


@app.get("/api/samples")
def list_samples() -> dict[str, list[str]]:
    """Names of the bundled fictional documents, used by the "try the samples" button."""
    if not SAMPLES_DIR.is_dir():
        return {"samples": []}
    return {"samples": sorted(p.name for p in SAMPLES_DIR.glob("*.pdf"))}


@app.post(
    "/api/convert",
    response_class=Response,
    responses={
        200: {
            "content": {XLSX_MEDIA_TYPE: {}, ZIP_MEDIA_TYPE: {}},
            "description": "The Excel workbook, or a ZIP with one CSV per sheet.",
        }
    },
)
def convert(
    request: Request,
    files: list[UploadFile] = File(...),
    format: Literal["xlsx", "csv"] = Query("xlsx", description="xlsx, or csv for a ZIP of CSVs"),
) -> Response:
    """Extract every uploaded document and return the three sheets as Excel or CSV."""
    settings = request.app.state.settings
    if len(files) > settings.max_files:
        raise HTTPException(
            status_code=400,
            detail=f"Se pueden procesar hasta {settings.max_files} archivos por vez.",
        )

    payload: list[tuple[str, bytes]] = []
    for upload in files:
        # Read one byte past the limit: enough to know it is too big without loading it all.
        content = upload.file.read(settings.max_file_bytes + 1)
        payload.append((upload.filename or "archivo", content))

    invoices, alerts = process_files(payload, request.app.state.extractor, settings)
    if format == "csv":
        output, media_type, extension = build_csv_zip(invoices, alerts), ZIP_MEDIA_TYPE, "zip"
    else:
        output, media_type, extension = build_workbook(invoices, alerts), XLSX_MEDIA_TYPE, "xlsx"

    filename = f"comprobantes_{datetime.now():%Y%m%d_%H%M%S}.{extension}"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Comprobantes": str(len(invoices)),
        "X-Renglones": str(sum(len(i.items) for i in invoices)),
        "X-Alertas": str(len(alerts)),
    }
    return Response(content=output, media_type=media_type, headers=headers)
