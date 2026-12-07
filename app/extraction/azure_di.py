"""Azure AI Document Intelligence extractor (prebuilt invoice model)."""

from __future__ import annotations

import logging
from typing import Any

from app.extraction.base import ExtractionError, Extractor

logger = logging.getLogger(__name__)

MODEL_ID = "prebuilt-invoice"


class AzureDocumentIntelligenceExtractor(Extractor):
    name = "azure"

    def __init__(self, endpoint: str, key: str | None = None, locale: str = "es-AR") -> None:
        # Imported here so the mock mode works without touching the Azure SDK.
        from azure.ai.documentintelligence import DocumentIntelligenceClient

        if key:
            from azure.core.credentials import AzureKeyCredential

            credential: Any = AzureKeyCredential(key)
        else:
            # Managed identity in Azure, `az login` on a developer machine.
            from azure.identity import DefaultAzureCredential

            credential = DefaultAzureCredential()

        self._client = DocumentIntelligenceClient(endpoint=endpoint, credential=credential)
        self._locale = locale

    def analyze(self, filename: str, content: bytes) -> dict[str, Any]:
        from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
        from azure.core.exceptions import AzureError

        try:
            poller = self._client.begin_analyze_document(
                MODEL_ID,
                AnalyzeDocumentRequest(bytes_source=content),
                locale=self._locale,
            )
            result = poller.result()
        except AzureError as exc:
            logger.warning("Document Intelligence failed for %s: %s", filename, exc)
            message = getattr(exc, "message", None) or exc.__class__.__name__
            raise ExtractionError(f"Azure Document Intelligence: {message}") from exc
        return result.as_dict()
