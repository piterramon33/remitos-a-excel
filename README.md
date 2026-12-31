# remitos-a-excel

[![CI](https://github.com/piterramon33/remitos-a-excel/actions/workflows/ci.yml/badge.svg)](https://github.com/piterramon33/remitos-a-excel/actions/workflows/ci.yml)

Drop supplier invoices and delivery notes (*facturas* and *remitos*) as PDFs or photos, get back
one tidy Excel workbook. Extraction is done by **Azure AI Document Intelligence** (prebuilt
invoice model); a built-in **mock mode** runs the whole thing on your machine with no Azure
account.

![The web page after converting the five sample documents: 5 documents, 20 line items, 5 alerts](docs/screenshot.jpg)

## The business problem

A small Argentine distributor or shop receives dozens of supplier documents every week: printed
invoices, PDFs by email, phone photos of delivery notes. Someone types each one into a
spreadsheet or the accounting system by hand. That is slow, and it is where the expensive
mistakes come from:

- an invoice whose line items do not add up to the printed total,
- the same invoice entered (and paid) twice because it arrived by email and on paper,
- a mistyped CUIT (tax ID) that breaks the tax report at the end of the month.

This tool does the typing and flags those three problems before the data reaches the books.

## What you get

One `.xlsx` file with four sheets:

| Sheet | One row per | Columns |
|---|---|---|
| `Cabeceras` | document | file, type, supplier, CUIT, date, number, subtotal, taxes, total, line count, alert count |
| `Renglones` | line item | file, supplier, number, line, code, description, quantity, unit price, subtotal |
| `Alertas` | problem found | severity, type, file, supplier, number, detail |
| `Resumen` | supplier and month | supplier, CUIT, month, documents, documents without amounts, subtotal, taxes, total |

`Resumen` matches suppliers by CUIT (by name when the CUIT does not read) and counts a
re-sent document once, so a duplicate does not inflate the month. Remitos count as
documents but have no amounts, which is what the "documents without amounts" column shows.
Credit notes (`Nota de crédito`) count as documents and subtract their amounts, so the
month shows what is actually owed. The `Cabeceras` sheet keeps every amount as printed.

**Descargar CSV** returns the same four sheets as `cabeceras.csv`, `renglones.csv`,
`alertas.csv` and `resumen.csv` in one ZIP, for systems that import CSV. They use the format Excel in Spanish
(Argentina) reads back: `;` as separator, decimal comma, dates as DD/MM/YYYY, UTF-8 with BOM.
Text that a spreadsheet would run as a formula (starting with `=`, `+`, `-` or `@`) gets a
leading apostrophe.

Alert types:

| Type | Meaning |
|---|---|
| `TOTAL_NO_CIERRA` | Line items do not add up to the subtotal, or subtotal + taxes does not equal the total |
| `RENGLON_NO_CIERRA` | In one line, quantity × unit price does not equal the line amount (warning) |
| `CUIT_INVALIDO` | The CUIT is not 11 digits, has an unknown prefix, or fails the mod-11 check digit |
| `CUIT_FALTANTE` | No supplier CUIT was found (warning) |
| `DUPLICADO` | Two documents share supplier, document type and number |
| `NUMERACION_SALTEADA` | Between two documents of the same supplier, type and point of sale, 1 to 5 numbers are missing; longer jumps are ignored because suppliers also invoice other customers (warning) |
| `REMITO_SIN_FACTURA` | No invoice of the same supplier, dated from the remito up to 30 days later, bills all its lines (same code or description, at least the same quantity). Only checked when the batch has some invoice (warning) |
| `IVA_NO_ESTANDAR` | Taxes are not one Argentine VAT rate (21, 10.5, 27, 5 or 2.5 %) of the net subtotal; mixed rates or perceptions also land here (warning) |
| `FECHA_FUTURA` | The issue date is later than today, usually a misread year (warning) |
| `ERROR_EXTRACCION` | A file could not be read (unsupported type, too large, service error) |

Sheet names, column names and alert texts are in Spanish because that is what the end users read.

## How it works

```mermaid
flowchart LR
    user([User]) -->|drag and drop PDF / JPG / PNG| web[Web page]
    web -->|POST /api/convert| api[FastAPI]

    subgraph app [Container App - scales to zero]
        api --> iface{{Extractor interface}}
        iface --> azure[Azure extractor]
        iface --> mock[Mock extractor]
        azure --> parse[Parser]
        mock --> parse
        parse --> validate[Validations<br/>totals, CUIT, duplicates]
        validate --> excel[Excel writer]
    end

    azure -->|prebuilt-invoice<br/>managed identity| di[(Azure AI<br/>Document Intelligence)]
    mock -.->|saved responses| files[(mock_responses/*.json)]
    excel -->|.xlsx: Cabeceras, Renglones, Alertas, Resumen| user
```

Both extractors return the same raw structure (the Document Intelligence `AnalyzeResult` JSON), so
a single parser serves both and the mock exercises the same code path as production. Uploaded
files are only used to build the response; nothing is stored after the request ends.

## Local demo, step by step

You need Python 3.12 or newer. No Azure account is required. Commands are for Windows PowerShell.

1. Get the code and create a virtual environment:

   ```powershell
   git clone https://github.com/piterramon33/remitos-a-excel.git
   cd remitos-a-excel
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements-dev.txt
   ```

2. Start the app. Mock mode is the default, so there is nothing to configure:

   ```powershell
   uvicorn app.main:app --reload
   ```

3. Open <http://127.0.0.1:8000>, click **Probar con los ejemplos** to load the five sample
   documents, then **Convertir a Excel**. The workbook downloads automatically.

4. Open the workbook. You should see 5 documents, 20 line items and 5 alerts:

   | Sample | What it shows |
   |---|---|
   | `factura_a_el_nandu.pdf` | A clean "Factura A" (net lines + 21% VAT) |
   | `factura_a_el_nandu_reenviada.pdf` | The same invoice sent again → `DUPLICADO` on both |
   | `factura_a_lacteos_pampa.pdf` | Printed subtotal is 15,000.00 higher than the lines → `TOTAL_NO_CIERRA` |
   | `factura_b_bebidas_litoral.pdf` | CUIT with a wrong check digit → `CUIT_INVALIDO` |
   | `remito_tres_teros.pdf` | A delivery note with quantities and no prices (totals check is skipped); no invoice from that supplier came with it → `REMITO_SIN_FACTURA` |

Prefer the command line?

```powershell
curl.exe -F "files=@samples/factura_a_el_nandu.pdf" -F "files=@samples/remito_tres_teros.pdf" -o salida.xlsx http://127.0.0.1:8000/api/convert
```

Add `?format=csv` to the URL (and save to a `.zip`) for the CSV version described above.

Or convert a whole folder without starting the server, for example once a month:

```powershell
python -m app C:\Compras\2026-03
```

It reads the PDFs and photos directly inside the folder (not its subfolders), writes
`comprobantes_AAAAMMDD_HHMMSS.xlsx` next to them and prints every alert. Options:

| Option | What it does |
|---|---|
| `--formato csv` | Writes the ZIP of CSVs instead of the workbook |
| `--salida C:\Informes\marzo.xlsx` | Writes to that file instead |
| `--sobrescribir` | Replaces the `--salida` file if it already exists (otherwise it stops) |

It uses the same settings as the app, from environment variables or a `.env` file in the
current folder. In mock mode it only knows the five samples, so `python -m app samples` is a
quick check; set `EXTRACTOR=azure` for your own documents. Unlike the page, it has no limit on
the number of files, but each one still has to be under `MAX_FILE_MB`. It exits with code 1
when the folder is missing or empty, so a scheduled task can tell.

Or with Docker:

```powershell
docker build -t remitos-a-excel .
docker run --rm -p 8000:8000 remitos-a-excel
```

Interactive API docs are at <http://127.0.0.1:8000/docs>.

> Every company, CUIT, address and product in `samples/` is invented, and each PDF says so in its
> footer. The CUITs were picked from the `30-999…` block, which is believed to be unissued: they
> pass the check-digit validation, but they were not looked up in any registry. Regenerate the PDFs with
> `python scripts/generate_samples.py`.

> The mock responses in `app/extraction/mock_responses/` were **recorded from the real Azure
> Document Intelligence service** (`prebuilt-invoice`, API version 2024-11-30) by sending it the
> five sample PDFs, then trimmed to the fields the parser reads. Re-record them against your own
> resource with `python scripts/record_mock_responses.py <endpoint>` after `az login`.

> In mock mode only the five sample files are recognised (matched by file name). Any other file
> comes back as an `ERROR_EXTRACCION` alert that tells you to switch to Azure.

## Using your own documents (Azure mode)

Copy `.env.example` to `.env`, set the extractor and the endpoint of a Document Intelligence
resource, and start the app with that file:

```powershell
Copy-Item .env.example .env
# edit .env: EXTRACTOR=azure and AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT=https://<name>.cognitiveservices.azure.com/
uvicorn app.main:app --env-file .env
```

Authentication, in order of preference:

- **No key (recommended).** Leave `AZURE_DOCUMENT_INTELLIGENCE_KEY` empty and run `az login`. Your
  user needs the *Cognitive Services User* role on the resource. The resource created by this
  repo's Bicep template only accepts this method (`disableLocalAuth: true`).
- **Key.** Set `AZURE_DOCUMENT_INTELLIGENCE_KEY` in `.env`. Only works on resources that allow key
  authentication. `.env` is git-ignored; never commit it.

| Variable | Default | Purpose |
|---|---|---|
| `EXTRACTOR` | `mock` | `mock` or `azure` |
| `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT` | – | Required when `EXTRACTOR=azure` |
| `AZURE_DOCUMENT_INTELLIGENCE_KEY` | – | Optional; empty means Microsoft Entra ID sign-in |
| `DOCUMENT_LOCALE` | `es-AR` | Locale hint sent to the service |
| `TOTALS_TOLERANCE` | `0.05` | Allowed rounding difference when comparing totals |
| `MAX_FILES` / `MAX_FILE_MB` | `20` / `4` | Upload limits per request |

## Validations

- **Totals.** Argentine "Factura A" documents list net amounts and add VAT at the bottom, so
  comparing lines against the grand total would flag every one of them. The check compares
  lines with the **subtotal**, and subtotal + taxes with the **total**. When there is no subtotal
  (Factura B/C), lines (+ taxes, if printed) are compared with the total. Documents without
  amounts, like most remitos, are skipped. Arithmetic uses `Decimal`.
- **CUIT.** Accepts `30-99900101-3`, `30999001013` and `CUIT: 30-99900101-3`; checks length,
  known prefix (20, 23, 24, 25, 26, 27, 30, 33, 34) and the mod-11 check digit.
- **Duplicates.** Key = supplier (CUIT, or normalised name when the CUIT is missing) + document
  type + number. `0001-00001234` and `1-1234` are the same number; a remito and an invoice that
  share a number are not duplicates.
- **Number and date formats.** `1.234,56` and `12/03/2026` are read the Argentine way when the
  service returns only text.
- **Spreadsheet safety.** Text coming from scanned documents is always written as text, never as
  a formula.

## Tests

```powershell
pytest
ruff check .
ruff format --check .
```

The suite covers number/date/field parsing, every validation, and an end-to-end test that
uploads the five samples through the API and opens the returned workbook. It runs in mock mode,
with no Azure credentials and no network. GitHub Actions runs lint and tests on Python 3.12,
3.13 and 3.15, compiles the Bicep template and builds and smoke-tests the container image. On
`main` it then publishes that image to `ghcr.io/piterramon33/remitos-a-excel`.

## Deploying to Azure

Requirements: an Azure subscription, the [Azure CLI](https://aka.ms/installazurecliwindows), and
permission to create role assignments in the resource group (Owner, or Contributor + User Access
Administrator).

```powershell
az login
.\deploy.ps1
```

Docker is not needed: the script deploys the public image that GitHub Actions publishes to
`ghcr.io`. It checks that the image can be pulled without credentials, shows the subscription and
asks for confirmation, then:

1. creates the resource group (`rg-remitos-a-excel` in `eastus2` by default),
2. deploys `infra/main.bicep`: Document Intelligence (**F0, free**), a user-assigned managed
   identity with its role assignment, a Log Analytics workspace, the Container Apps environment
   and the Container App with **`minReplicas: 0`**, and prints the app URL.

Options: `-ResourceGroup`, `-Location`, `-NamePrefix`, `-Image` and `-Force` (skip the prompt). To
deploy your own changes, fork the repo, let CI publish your image, and pass
`-Image ghcr.io/<your-user>/remitos-a-excel:latest` (the package must be public).

Things to know before you deploy:

- **No secrets.** The app reaches Document Intelligence through the managed identity. Key
  authentication on Document Intelligence is disabled and the template outputs no keys. The image
  is public and contains only the code and samples in this repo.
- **The URL is public and has no login.** Anyone who has it can spend your free pages. For
  anything beyond a demo, put authentication in front (Container Apps built-in authentication) or
  restrict ingress by IP.
- **F0 limits.** One free Document Intelligence resource per subscription, 4 MB per file, and only
  the first two pages of each document are analysed.

## Estimated cost

For a demo or a small shop (a few hundred pages a month), in USD. Prices change and vary by
region; confirm them in the [Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/).

| Resource | Tier | Estimated monthly cost |
|---|---|---|
| Document Intelligence | F0 | **0** – 500 pages/month included |
| Container Apps | Consumption, scale to zero | **0** at this volume – the monthly free grant (180,000 vCPU-seconds, 360,000 GiB-seconds, 2 million requests) covers it, and idle time is not billed |
| Container image | Public package on ghcr.io | **0** – no Azure registry is created |
| Log Analytics | Pay-as-you-go | **about 0** – a small app stays far below the free ingestion allowance |
| **Total** | | **about 0 per month**, with no fixed cost |

Past the free tier, Document Intelligence S0 costs roughly 10 per 1,000 pages for prebuilt
models (`documentIntelligenceSku=S0` in the template).

Sources: [Document Intelligence limits](https://learn.microsoft.com/azure/ai-services/document-intelligence/service-limits),
[Document Intelligence pricing](https://azure.microsoft.com/pricing/details/document-intelligence/),
[Container Apps billing](https://learn.microsoft.com/azure/container-apps/billing).

## Destroying everything

```powershell
.\destroy.ps1
```

The script lists what is in the resource group, asks you to type its name, deletes it, and then
purges the soft-deleted Document Intelligence account. Without the purge, Azure keeps the deleted
account for 48 hours and you could not create another free F0 resource during that time.

Check that nothing is left:

```powershell
az group exists --name rg-remitos-a-excel
```

## Project layout

```
app/
  main.py              FastAPI app and endpoints
  pipeline.py          files -> invoices + alerts
  parsing.py           AnalyzeResult JSON -> Invoice objects
  validation.py        totals, CUIT, duplicates
  excel.py             workbook writer
  config.py            environment variables
  extraction/
    base.py            Extractor interface
    azure_di.py        Azure AI Document Intelligence implementation
    mock.py            offline implementation
    mock_responses/    saved responses for the sample documents
  static/index.html    drag-and-drop page
samples/               five fictional documents (PDF)
scripts/               sample generator
tests/                 pytest suite
infra/main.bicep       Azure infrastructure
deploy.ps1, destroy.ps1
```

## Honest limitations

- The five samples are clean, generated PDFs. On them the real service read every header field
  and all 20 line items exactly; the only difference was a dropped accent in a supplier name that
  wraps onto two lines. Real-world scans and phone photos have not been tested yet.
- Deployment has been tested only up to the base infrastructure: Document Intelligence,
  identity, logs and the Container Apps environment were deployed and removed cleanly. The
  Container App itself (and so the managed-identity call from the running app) has not been
  verified end to end yet.
- The invoice model does not return the document type. "Factura A", "Remito", etc. are
  detected from the page text with a simple heuristic.
- Real-world photos (creased paper, handwriting, stamps) will extract less cleanly than the
  generated samples. The alerts sheet is there so a person reviews what does not add up.
- Not a tax tool: it does not talk to ARCA/AFIP and does not verify that a CUIT exists, only that
  it is well formed.

## License

[MIT](LICENSE)
