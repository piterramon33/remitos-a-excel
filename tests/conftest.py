from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = ROOT / "samples"

_AZURE_VARS = ("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT", "AZURE_DOCUMENT_INTELLIGENCE_KEY")


@pytest.fixture
def sample_files() -> list[tuple[str, bytes]]:
    files = [(p.name, p.read_bytes()) for p in sorted(SAMPLES_DIR.glob("*.pdf"))]
    assert len(files) == 5, "run scripts/generate_samples.py to create the sample PDFs"
    return files


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    """API client in mock mode: no Azure variables, no network."""
    monkeypatch.setenv("EXTRACTOR", "mock")
    for name in _AZURE_VARS:
        monkeypatch.delenv(name, raising=False)

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
