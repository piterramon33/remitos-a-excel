"""Generate the fictional sample documents.

    python scripts/generate_samples.py                        # PDFs only
    python scripts/generate_samples.py --synthetic-responses  # PDFs + made-up mock responses

Writes ``samples/*.pdf`` from the data below. Every company, CUIT, address and product
here is invented. The CUITs were picked from the 30-999xxxxx block, which is believed to
be unissued; they pass the check-digit validation but were not looked up in any registry.

The committed ``app/extraction/mock_responses/*.json`` were recorded from the real
Azure Document Intelligence ``prebuilt-invoice`` model (see ``record_mock_responses.py``),
so by default this script leaves them alone. ``--synthetic-responses`` overwrites them with
responses built from the data below, for working without an Azure account.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from fpdf import FPDF

ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = ROOT / "samples"
RESPONSES_DIR = ROOT / "app" / "extraction" / "mock_responses"

CUSTOMER_NAME = "Autoservicio La Esquina Inventada S.R.L."
CUSTOMER_CUIT = "30-99900505-1"
CUSTOMER_ADDRESS = "Calle Sin Nombre 742, Villa Ejemplo, Buenos Aires"
DISCLAIMER = "COMPROBANTE FICTICIO - Datos de ejemplo, sin validez fiscal."


@dataclass
class Item:
    code: str
    description: str
    quantity: Decimal
    unit_price: Decimal | None = None

    @property
    def amount(self) -> Decimal | None:
        if self.unit_price is None:
            return None
        return (self.quantity * self.unit_price).quantize(Decimal("0.01"))


@dataclass
class Sample:
    stem: str
    kind: str  # FACTURA | REMITO
    letter: str
    vendor: str
    cuit: str
    address: str
    issue_date: date
    number: str
    items: list[Item] = field(default_factory=list)
    vat_rate: Decimal | None = None  # None: prices are final (Factura B) or absent (remito)
    subtotal_error: Decimal = Decimal("0")  # added to the printed subtotal on purpose


def D(value: str) -> Decimal:  # noqa: N802 - short alias keeps the data table readable
    return Decimal(value)


NANDU_ITEMS = [
    Item("YM-0500", "Yerba mate suave 500 g x 10 un", D("12"), D("28450.00")),
    Item("AZ-1000", "Azúcar común 1 kg x 10 un", D("8"), D("9870.50")),
    Item("FD-0500", "Fideos tirabuzón 500 g x 12 un", D("15"), D("11320.00")),
    Item("AC-0900", "Aceite de girasol 900 ml x 12 un", D("6"), D("41990.00")),
]

SAMPLES = [
    Sample(
        stem="factura_a_el_nandu",
        kind="FACTURA",
        letter="A",
        vendor="Distribuidora El Ñandú Ficticio S.A.",
        cuit="30-99900101-3",
        address="Av. de los Ejemplos 1250, Ciudad Inventada, Santa Fe",
        issue_date=date(2026, 3, 12),
        number="0003-00001842",
        items=NANDU_ITEMS,
        vat_rate=D("0.21"),
    ),
    Sample(
        stem="factura_a_lacteos_pampa",
        kind="FACTURA",
        letter="A",
        vendor="Lácteos Pampa Imaginaria S.R.L.",
        cuit="30-99900202-8",
        address="Ruta Ficticia 8 km 214, Colonia Modelo, Córdoba",
        issue_date=date(2026, 3, 18),
        number="0001-00007715",
        items=[
            Item("LE-1000", "Leche entera sachet 1 l x 12 un", D("20"), D("13560.00")),
            Item("QC-0300", "Queso cremoso horma 3 kg", D("5"), D("27300.00")),
            Item("MT-0200", "Manteca 200 g x 20 un", D("4"), D("46800.00")),
            Item("DL-0400", "Dulce de leche 400 g x 12 un", D("7"), D("31250.00")),
        ],
        vat_rate=D("0.21"),
        subtotal_error=D("15000.00"),  # printed subtotal does not match the lines
    ),
    Sample(
        stem="remito_tres_teros",
        kind="REMITO",
        letter="R",
        vendor="Almacén Mayorista Tres Teros Inventados S.A.",
        cuit="30-99900303-2",
        address="Pasaje Demo 55, Pueblo Prueba, Entre Ríos",
        issue_date=date(2026, 3, 20),
        number="0002-00000391",
        items=[
            Item("GA-0170", "Galletitas de agua 170 g", D("48")),
            Item("AR-1000", "Arroz largo fino 1 kg", D("60")),
            Item("HA-1000", "Harina 000 1 kg", D("100")),
            Item("SA-0500", "Sal fina 500 g", D("36")),
            Item("TE-0050", "Té en saquitos x 50 un", D("24")),
        ],
    ),
    Sample(
        stem="factura_b_bebidas_litoral",
        kind="FACTURA",
        letter="B",
        vendor="Bebidas del Litoral Fantasía S.A.",
        cuit="30-99900404-3",  # wrong check digit on purpose (the valid one is 7)
        address="Costanera Imaginaria 300, Puerto Ejemplo, Corrientes",
        issue_date=date(2026, 3, 23),
        number="0005-00012090",
        items=[
            Item("AG-2000", "Agua mineral 2 l x 6 un", D("30"), D("5400.00")),
            Item("GS-2250", "Gaseosa cola 2,25 l x 6 un", D("25"), D("14850.00")),
            Item("JU-1000", "Jugo de naranja 1 l x 8 un", D("10"), D("12640.00")),
        ],
    ),
    Sample(  # the same invoice as the first one, sent again: must be flagged as duplicate
        stem="factura_a_el_nandu_reenviada",
        kind="FACTURA",
        letter="A",
        vendor="Distribuidora El Ñandú Ficticio S.A.",
        cuit="30-99900101-3",
        address="Av. de los Ejemplos 1250, Ciudad Inventada, Santa Fe",
        issue_date=date(2026, 3, 12),
        number="0003-00001842",
        items=NANDU_ITEMS,
        vat_rate=D("0.21"),
    ),
]


def money(value: Decimal) -> str:
    """1234567.8 -> '1.234.567,80' (Argentine format)."""
    text = f"{value:,.2f}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def totals(sample: Sample) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """Printed (subtotal, tax, total). Remitos carry no amounts."""
    amounts = [item.amount for item in sample.items if item.amount is not None]
    if not amounts:
        return None, None, None
    lines = sum(amounts, Decimal("0"))
    if sample.vat_rate is None:
        return None, None, lines
    subtotal = lines + sample.subtotal_error
    tax = (subtotal * sample.vat_rate).quantize(Decimal("0.01"))
    return subtotal, tax, subtotal + tax


# ---------------------------------------------------------------- PDF


def build_pdf(sample: Sample, path: Path) -> None:
    subtotal, tax, total = totals(sample)
    priced = total is not None

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.set_creator("remitos-a-excel sample generator")
    pdf.set_title(f"{sample.kind} {sample.letter} {sample.number} (ficticio)")
    pdf.add_page()

    # Header box with vendor on the left, document data on the right.
    pdf.set_line_width(0.3)
    pdf.rect(10, 10, 190, 44)
    pdf.line(105, 26, 105, 54)
    pdf.rect(97, 10, 16, 16)
    pdf.set_font("Helvetica", "B", 22)
    pdf.set_xy(97, 11)
    pdf.cell(16, 11, sample.letter, align="C")
    pdf.set_font("Helvetica", "", 6)
    pdf.set_xy(97, 21)
    pdf.cell(16, 4, "ORIGINAL", align="C")

    pdf.set_xy(13, 14)
    pdf.set_font("Helvetica", "B", 12)
    pdf.multi_cell(80, 6, sample.vendor, align="L")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_x(13)
    pdf.multi_cell(88, 5, sample.address, align="L")
    pdf.set_x(13)
    pdf.cell(88, 5, "IVA Responsable Inscripto")

    pdf.set_xy(118, 14)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(78, 8, sample.kind)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_xy(118, 28)
    pdf.cell(78, 5, f"N° {sample.number}")
    pdf.set_xy(118, 34)
    pdf.cell(78, 5, f"Fecha: {sample.issue_date:%d/%m/%Y}")
    pdf.set_xy(118, 40)
    pdf.cell(78, 5, f"CUIT: {sample.cuit}")
    pdf.set_xy(118, 46)
    pdf.cell(78, 5, "Inicio de actividades: 01/01/2020")

    # Customer box.
    pdf.rect(10, 58, 190, 20)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(13, 60)
    pdf.cell(120, 5, f"Señor(es): {CUSTOMER_NAME}")
    pdf.set_xy(140, 60)
    pdf.cell(58, 5, f"CUIT: {CUSTOMER_CUIT}")
    pdf.set_xy(13, 66)
    pdf.cell(180, 5, f"Domicilio: {CUSTOMER_ADDRESS}")
    pdf.set_xy(13, 72)
    condition = "Condición de venta: Cuenta corriente" if priced else "Transporte: propio"
    pdf.cell(180, 5, condition)

    # Items table.
    if priced:
        columns = [
            ("Código", 26, "L"),
            ("Descripción", 84, "L"),
            ("Cantidad", 20, "R"),
            ("Precio unit.", 30, "R"),
            ("Subtotal", 30, "R"),
        ]
    else:
        columns = [("Código", 30, "L"), ("Descripción", 130, "L"), ("Cantidad", 30, "R")]

    pdf.set_xy(10, 84)
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(225, 230, 238)
    for title, width, align in columns:
        pdf.cell(width, 7, title, border=1, align=align, fill=True)
    pdf.ln()
    pdf.set_font("Helvetica", "", 9)
    for item in sample.items:
        row = [item.code, item.description, f"{item.quantity:f}"]
        if priced:
            row += [money(item.unit_price), money(item.amount)]
        pdf.set_x(10)
        for (_, width, align), value in zip(columns, row, strict=True):
            pdf.cell(width, 7, value, border=1, align=align)
        pdf.ln()

    # Totals.
    y = pdf.get_y() + 8
    pdf.set_font("Helvetica", "", 10)
    if priced:
        rows = []
        if subtotal is not None:
            rows.append(("Subtotal", subtotal))
            rows.append((f"IVA {sample.vat_rate * 100:.0f}%", tax))
        rows.append(("TOTAL", total))
        for label, value in rows:
            if label == "TOTAL":
                pdf.set_font("Helvetica", "B", 11)
            pdf.set_xy(120, y)
            pdf.cell(40, 7, label, border=1)
            pdf.cell(40, 7, f"$ {money(value)}", border=1, align="R")
            y += 7
    else:
        pdf.set_xy(10, y)
        pdf.cell(190, 6, f"Bultos: {len(sample.items)}   -   Mercadería entregada sin valorizar")
        pdf.set_xy(10, y + 22)
        pdf.cell(90, 6, "Recibí conforme: ______________________")
        pdf.cell(90, 6, "Aclaración: ______________________")

    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(120, 120, 120)
    pdf.set_xy(10, 280)
    pdf.cell(190, 5, DISCLAIMER, align="C")

    pdf.output(str(path))


# ---------------------------------------------------------------- mock response


def _string(value: str, confidence: float = 0.95) -> dict:
    return {"type": "string", "valueString": value, "content": value, "confidence": confidence}


def _currency(value: Decimal, confidence: float = 0.94) -> dict:
    return {
        "type": "currency",
        "valueCurrency": {"currencySymbol": "$", "amount": float(value), "currencyCode": "ARS"},
        "content": money(value),
        "confidence": confidence,
    }


def _number(value: Decimal) -> dict:
    return {
        "type": "number",
        "valueNumber": float(value),
        "content": f"{value:f}",
        "confidence": 0.96,
    }


def build_response(sample: Sample) -> dict:
    subtotal, tax, total = totals(sample)

    items = []
    for item in sample.items:
        obj = {
            "ProductCode": _string(item.code),
            "Description": _string(item.description),
            "Quantity": _number(item.quantity),
        }
        line = f"{item.code} {item.description} {item.quantity:f}"
        if item.unit_price is not None:
            obj["UnitPrice"] = _currency(item.unit_price)
            obj["Amount"] = _currency(item.amount)
            line += f" {money(item.unit_price)} {money(item.amount)}"
        items.append({"type": "object", "valueObject": obj, "content": line, "confidence": 0.9})

    fields = {
        "VendorName": _string(sample.vendor),
        "VendorAddress": _string(sample.address, 0.9),
        "VendorTaxId": _string(sample.cuit),
        "CustomerName": _string(CUSTOMER_NAME),
        "CustomerTaxId": _string(CUSTOMER_CUIT),
        "InvoiceId": _string(sample.number),
        "InvoiceDate": {
            "type": "date",
            "valueDate": sample.issue_date.isoformat(),
            "content": f"{sample.issue_date:%d/%m/%Y}",
            "confidence": 0.96,
        },
        "Items": {"type": "array", "valueArray": items},
    }
    if subtotal is not None:
        fields["SubTotal"] = _currency(subtotal)
        fields["TotalTax"] = _currency(tax)
    if total is not None:
        fields["InvoiceTotal"] = _currency(total)

    content_lines = [
        sample.letter,
        sample.vendor,
        sample.address,
        sample.kind,
        f"N° {sample.number}",
        f"Fecha: {sample.issue_date:%d/%m/%Y}",
        f"CUIT: {sample.cuit}",
        f"Señor(es): {CUSTOMER_NAME}",
        f"CUIT: {CUSTOMER_CUIT}",
        *(entry["content"] for entry in items),
    ]
    if subtotal is not None:
        content_lines += [f"Subtotal $ {money(subtotal)}", f"IVA $ {money(tax)}"]
    if total is not None:
        content_lines.append(f"TOTAL $ {money(total)}")
    content_lines.append(DISCLAIMER)

    return {
        "apiVersion": "2024-11-30",
        "modelId": "prebuilt-invoice",
        "stringIndexType": "textElements",
        "content": "\n".join(content_lines),
        "documents": [{"docType": "invoice", "fields": fields, "confidence": 0.93}],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--synthetic-responses",
        action="store_true",
        help="also overwrite the recorded mock responses with made-up ones",
    )
    args = parser.parse_args()

    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    if args.synthetic_responses:
        RESPONSES_DIR.mkdir(parents=True, exist_ok=True)
    for sample in SAMPLES:
        build_pdf(sample, SAMPLES_DIR / f"{sample.stem}.pdf")
        if args.synthetic_responses:
            response = build_response(sample)
            (RESPONSES_DIR / f"{sample.stem}.json").write_text(
                json.dumps(response, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        print(f"ok  {sample.stem}")


if __name__ == "__main__":
    main()
