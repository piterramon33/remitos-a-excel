"""The extraction interface. Everything else in the app depends only on this."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class ExtractionError(Exception):
    """A single file could not be analyzed. The message is safe to show to the user."""


class Extractor(ABC):
    """Reads one document and returns the raw analyze result.

    The result is a dict in the Document Intelligence ``AnalyzeResult`` JSON shape
    (``{"content": ..., "documents": [{"fields": {...}}]}``), which
    ``app.parsing.parse_analyze_result`` knows how to read.
    """

    name: str = "base"

    @abstractmethod
    def analyze(self, filename: str, content: bytes) -> dict[str, Any]:
        """Analyze one file. Raise ``ExtractionError`` when it cannot be processed."""
