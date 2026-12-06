
from pathlib import Path
from datetime import date
from decimal import Decimal

from src.parser import parse_invoice
from src.models import ChargeKind, ReadMethod


INVOICE_DIR = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "invoices"
)


def test_freight_header():

    invoice = parse_invoice(
        INVOICE_DIR / "318218.pdf"
    )

    assert invoice.number == "FR26-371084"
    assert invoice.contract == "51207"
    assert invoice.job == "3108.002"
    assert invoice.invoice_date == date(2026, 6, 4)

    assert invoice.origin == "Riverbend Quarry"
    assert invoice.destination == "Cameron"

    assert invoice.printed_total == Decimal(
        "199797.14"
    )


def test_freight_lines():

    invoice = parse_invoice(
        INVOICE_DIR / "318218.pdf"
    )

    assert len(invoice.lines) == 8

    line = invoice.lines[0]

    assert line.barge == "PRT1954"
    assert line.kind == ChargeKind.FREIGHT
    assert line.actual_tons == Decimal("1932.35")
    assert line.billed_rate == Decimal("18.40")
    assert line.billed_amount == Decimal("35555.24")


def test_escalator_line():

    invoice = parse_invoice(
        INVOICE_DIR / "318218.pdf"
    )

    line = invoice.lines[1]

    assert line.kind == ChargeKind.ESCALATOR
    assert line.barge == "PRT1954"
    assert line.loading_date == date(2026, 5, 17)
    assert line.billed_rate == Decimal("4.59")
    assert line.billed_amount == Decimal("8869.49")


def test_demurrage():

    invoice = parse_invoice(
        INVOICE_DIR / "318220.pdf"
    )

    assert invoice.number == "DA26-371213"
    assert len(invoice.lines) == 8

    line = invoice.lines[1]

    assert line.barge == "PRT1372"
    assert line.kind == ChargeKind.DEMURRAGE

    assert line.billed_origin_days == Decimal("4")
    assert line.billed_destination_days == Decimal("8")
    assert line.billed_free_days == Decimal("8")
    assert line.billed_net_days == Decimal("4")

    # Preserve the printed amount, even if incorrect.
    assert line.billed_amount == Decimal("1500.00")


def test_storage():

    invoice = parse_invoice(
        INVOICE_DIR / "318223.pdf"
    )

    assert invoice.number == "DS26-371348"
    assert len(invoice.lines) == 4

    line = invoice.lines[0]

    assert line.kind == ChargeKind.STORAGE
    assert line.barge == "PRT1856"
    assert line.billed_days == Decimal("3")
    assert line.billed_amount == Decimal("1200.00")

    assert invoice.printed_total == Decimal("4000.00")


def test_credit_memo():

    invoice = parse_invoice(
        INVOICE_DIR / "318390.pdf"
    )

    assert invoice.number == "CM26-371425"
    assert len(invoice.lines) == 1

    line = invoice.lines[0]

    assert line.kind == ChargeKind.CREDIT
    assert line.reference_invoice == "DA26-371252"
    assert line.barge == "PRT1621b"

    assert line.trip_release_date == date(
        2026, 6, 21
    )

    assert line.billed_amount == Decimal("-600.00")


def test_scanned_storage():

    invoice = parse_invoice(
        INVOICE_DIR / "318298.pdf"
    )

    assert invoice.number == "DS26-371370"
    assert invoice.read_method == ReadMethod.OCR

    assert len(invoice.lines) == 4
    assert invoice.printed_total == Decimal("7200.00")

    assert invoice.lines[0].barge == "PRT1354b"
    assert invoice.lines[0].billed_days == Decimal("5")


def test_evidence_preserved():

    invoice = parse_invoice(
        INVOICE_DIR / "318218.pdf"
    )

    for line in invoice.lines:

        assert len(line.evidence) > 0

        for evidence in line.evidence:
            assert evidence.page >= 1


def test_all_invoices_parsed():

    files = sorted(
        INVOICE_DIR.glob("*.pdf")
    )

    assert len(files) == 36

    for file in files:

        invoice = parse_invoice(file)

        assert invoice.number, file.name
        assert invoice.lines, file.name
        assert invoice.printed_total is not None, file.name


def test_upload_bytes():

    pdf_bytes = (
        INVOICE_DIR / "318218.pdf"
    ).read_bytes()

    invoice = parse_invoice(
        pdf_bytes,
        source_file="uploaded.pdf",
    )

    assert invoice.number == "FR26-371084"
    assert invoice.source_file == "uploaded.pdf"
    assert len(invoice.lines) == 8

def test_scanned_storage_barge_identifiers():

    from src.parser import parse_invoice
    from decimal import Decimal

    invoice = parse_invoice(
        "data/invoices/318298.pdf"
    )

    assert [line.barge for line in invoice.lines] == [
        "PRT1354b",
        "PRT1621b",
        "PRT1519b",
        "PRT1749b",
    ]

    assert sum(
        line.billed_amount
        for line in invoice.lines
    ) == Decimal("7200.00")
