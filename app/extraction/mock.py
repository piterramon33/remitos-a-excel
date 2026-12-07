"""Offline extractor: replays saved responses for the files in ``samples/``.

No network and no Azure account. Responses are matched by file name (without
extension), so ``factura_a_el_nandu.pdf`` is answered with
``mock_responses/factura_a_el_nandu.json``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.extraction.base import ExtractionError, Extractor

RESPONSES_DIR = Path(__file__).parent / "mock_responses"


class MockExtractor(Extractor):
    name = "mock"

    def __init__(self, responses_dir: Path = RESPONSES_DIR) -> None:
        self._responses = {p.stem.lower(): p for p in responses_dir.glob("*.json")}

    def available(self) -> list[str]:
        return sorted(self._responses)

    def analyze(self, filename: str, content: bytes) -> dict[str, Any]:
        stem = Path(filename).stem.lower()
        path = self._responses.get(stem)
        if path is None:
            raise ExtractionError(
                "El modo mock solo conoce los comprobantes de la carpeta samples/. "
                "Configurá EXTRACTOR=azure para procesar archivos propios."
            )
        return json.loads(path.read_text(encoding="utf-8"))
