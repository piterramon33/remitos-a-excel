"""Record the mock responses from the real Azure Document Intelligence service.

    az login
    python scripts/record_mock_responses.py https://<name>.cognitiveservices.azure.com/

Sends every PDF in ``samples/`` to the ``prebuilt-invoice`` model and saves the result
in ``app/extraction/mock_responses/``, keeping only what the parser reads (``content``
and the documents' fields) and dropping page geometry, so the files stay small.

Authentication uses your ``az login`` session; your user needs the Cognitive Services
User role on the resource. Only run it on fictional documents: the output is committed.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = ROOT / "samples"
RESPONSES_DIR = ROOT / "app" / "extraction" / "mock_responses"
_GEOMETRY_KEYS = {"boundingRegions", "spans"}


def trim(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep the parts of an ``AnalyzeResult`` the parser uses, without page geometry."""

    def strip(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k not in _GEOMETRY_KEYS}
        if isinstance(value, list):
            return [strip(v) for v in value]
        return value

    kept = {k: raw[k] for k in ("apiVersion", "modelId", "content") if k in raw}
    kept["documents"] = [
        strip({k: doc[k] for k in ("docType", "fields", "confidence") if k in doc})
        for doc in raw.get("documents") or []
    ]
    return kept


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("endpoint", help="Document Intelligence endpoint URL")
    parser.add_argument("--locale", default="es-AR")
    parser.add_argument(
        "--cli-timeout",
        type=int,
        default=120,
        help="seconds to wait for `az` when getting a token (the default of 10 is too short "
        "on slow connections)",
    )
    args = parser.parse_args()

    from azure.ai.documentintelligence import DocumentIntelligenceClient
    from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
    from azure.identity import AzureCliCredential

    client = DocumentIntelligenceClient(
        args.endpoint, AzureCliCredential(process_timeout=args.cli_timeout)
    )
    RESPONSES_DIR.mkdir(parents=True, exist_ok=True)
    for pdf in sorted(SAMPLES_DIR.glob("*.pdf")):
        poller = client.begin_analyze_document(
            "prebuilt-invoice",
            AnalyzeDocumentRequest(bytes_source=pdf.read_bytes()),
            locale=args.locale,
        )
        result = trim(poller.result().as_dict())
        (RESPONSES_DIR / f"{pdf.stem}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"ok  {pdf.stem}")


if __name__ == "__main__":
    main()
