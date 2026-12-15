"""The committed mock responses are recordings from the real service, trimmed."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from app.extraction.mock import RESPONSES_DIR

ROOT = Path(__file__).resolve().parent.parent


def _load_recorder():
    path = ROOT / "scripts" / "record_mock_responses.py"
    spec = importlib.util.spec_from_file_location("record_mock_responses", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_trim_keeps_fields_and_drops_geometry() -> None:
    raw = {
        "apiVersion": "2024-11-30",
        "modelId": "prebuilt-invoice",
        "content": "FACTURA",
        "pages": [{"pageNumber": 1}],
        "paragraphs": [{"content": "FACTURA"}],
        "documents": [
            {
                "docType": "invoice",
                "confidence": 0.9,
                "boundingRegions": [{"pageNumber": 1}],
                "spans": [{"offset": 0, "length": 7}],
                "fields": {
                    "InvoiceId": {
                        "type": "string",
                        "valueString": "0001-00000001",
                        "boundingRegions": [{"pageNumber": 1}],
                        "spans": [{"offset": 0, "length": 13}],
                    }
                },
            }
        ],
    }

    trimmed = _load_recorder().trim(raw)

    assert set(trimmed) == {"apiVersion", "modelId", "content", "documents"}
    (document,) = trimmed["documents"]
    assert set(document) == {"docType", "confidence", "fields"}
    assert document["fields"]["InvoiceId"] == {"type": "string", "valueString": "0001-00000001"}


def test_committed_responses_are_trimmed_recordings() -> None:
    files = sorted(RESPONSES_DIR.glob("*.json"))
    assert len(files) == 5
    for path in files:
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
        assert data["modelId"] == "prebuilt-invoice"
        assert "pages" not in data
        assert "boundingRegions" not in text
