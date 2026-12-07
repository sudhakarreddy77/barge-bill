
from pathlib import Path
from decimal import Decimal

import pytest

from src.pipeline import (
    PDFInput,
    run_pipeline,
    load_baseline_pdfs,
    collect_problems,
)

from src.reconciliation import Problem


D = Decimal

INVOICE_DIR = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "invoices"
)


@pytest.fixture(scope="module")
def result():

    return run_pipeline()


def test_baseline_documents():

    assert len(
        load_baseline_pdfs()
    ) == 36


def test_invoice_count(result):

    assert result.summary.invoice_count == 36


def test_line_count(result):

    assert result.summary.line_count == 202


def test_pdf_billed(result):

    assert result.summary.pdf_billed == D(
        "3365751.22"
    )


def test_ap_total(result):

    assert result.summary.ap_total == D(
        "3378781.22"
    )


def test_total_billing_exposure(result):

    assert result.summary.total_billed == D(
        "3379051.22"
    )


def test_contractual_owed(result):

    assert result.summary.known_owed == D(
        "3353914.28"
    )


def test_outstanding_dispute(result):

    assert (
        result.summary.outstanding_dispute
        == D("11836.94")
    )


def test_gross_overcharges(result):

    assert (
        result.summary.gross_overcharges
        == D("12436.94")
    )


def test_credits(result):

    assert (
        result.summary.credits_received
        == D("600.00")
    )


def test_unknown_amount(result):

    assert result.summary.unknown_total == D(
        "13300.00"
    )


def test_client_recovery(result):

    assert (
        result.summary.client_recovery
        == D("391569.31")
    )


def test_financial_identity(result):

    assert (
        result.summary.reconciliation_difference
        == D("0.00")
    )


def test_no_baseline_parse_failures(result):

    assert result.failed_files == []


def test_all_problems_collected(result):

    assert any(
        p.invoice == "DS26-371419"
        for p in result.problems
    )

    assert any(
        p.invoice == "FR26-371296"
        for p in result.problems
    )

    assert any(
        p.invoice == "FR26-371519"
        for p in result.problems
    )


def test_problem_deduplication():

    problem = Problem(
        invoice="TEST",
        problem="Duplicate",
        action="Review",
    )

    results = collect_problems(
        [problem],
        [problem],
    )

    assert len(results) == 1


def test_duplicate_upload(result):

    document = PDFInput(
        filename="renamed_invoice.pdf",
        content=(
            INVOICE_DIR / "318218.pdf"
        ).read_bytes(),
    )

    updated = run_pipeline(
        documents=[document]
    )

    assert (
        updated.summary.invoice_count
        == result.summary.invoice_count
    )

    assert (
        updated.summary.total_billed
        == result.summary.total_billed
    )

    assert (
        updated.summary.client_recovery
        == result.summary.client_recovery
    )


def test_invalid_pdf_does_not_crash(result):

    document = PDFInput(
        filename="invalid.pdf",
        content=b"This is not a PDF",
    )

    updated = run_pipeline(
        documents=[document]
    )

    assert "invalid.pdf" in updated.failed_files

    assert (
        updated.summary.known_owed
        == result.summary.known_owed
    )


def test_single_pdf_upload():

    document = PDFInput(
        filename="318218.pdf",
        content=(
            INVOICE_DIR / "318218.pdf"
        ).read_bytes(),
    )

    result = run_pipeline(
        documents=[document],
        include_baseline=False,
    )

    assert result.summary.invoice_count == 1

    assert result.summary.line_count == 8

    assert result.summary.pdf_billed == D(
        "199797.14"
    )


def test_empty_dataset():

    result = run_pipeline(
        documents=[],
        include_baseline=False,
    )

    assert result.summary.invoice_count == 0

    assert result.summary.line_count == 0

    assert result.summary.pdf_billed == D("0")

def test_failed_invoice_counted_as_unknown(monkeypatch):

    from datetime import date
    from decimal import Decimal
    from src.models import Invoice
    import src.pipeline as pipeline

    def fake_parse(content, source_file=None):

        invoice = Invoice(
            number="DA26-999999",
            invoice_type="Demurrage",
            invoice_date=date(2026, 9, 30),
            source_file=source_file,
            printed_total=Decimal("1234.56"),
        )

        invoice.warnings.append(
            "Parsed total 0.00 does not match "
            "printed total 1234.56"
        )

        return invoice

    monkeypatch.setattr(
        pipeline,
        "parse_invoice",
        fake_parse,
    )

    result = pipeline.run_pipeline(
        documents=[
            pipeline.PDFInput(
                "bad.pdf",
                b"x",
            )
        ],
        include_baseline=False,
    )

    assert "bad.pdf" in result.failed_files

    assert result.summary.unknown_total == (
        Decimal("1234.56")
    )

    assert result.summary.total_billed == (
        Decimal("1234.56")
    )

    assert result.summary.pdf_billed == (
        Decimal("1234.56")
    )

    assert result.summary.unknown_pdf_amount == (
        Decimal("1234.56")
    )

    assert result.summary.unknown_ap_amount == (
        Decimal("0.00")
    )

    assert result.summary.ap_total == (
        Decimal("0.00")
    )

    assert result.summary.known_owed == (
        Decimal("0.00")
    )

    assert result.summary.reconciliation_difference == (
        Decimal("0.00")
    )

    assert len(
        result.accounting.unknown_invoices
    ) == 1

    assert (
        result.accounting.unknown_invoices[0].source
        == "PDF bad.pdf"
    )

def test_duplicate_rejected_invoices(monkeypatch):

    from datetime import date
    from decimal import Decimal
    from src.models import Invoice
    import src.pipeline as pipeline

    def fake_parse(content, source_file=None):

        return Invoice(
            number="DA26-999991",
            invoice_type="Demurrage",
            invoice_date=date(2026, 9, 30),
            source_file=source_file,
            printed_total=Decimal("1500.00"),
            warnings=["Invoice total mismatch"],
        )

    monkeypatch.setattr(
        pipeline,
        "parse_invoice",
        fake_parse,
    )

    result = pipeline.run_pipeline(
        documents=[
            pipeline.PDFInput("bad1.pdf", b"x"),
            pipeline.PDFInput("bad2.pdf", b"x"),
        ],
        include_baseline=False,
    )

    assert result.summary.unknown_total == (
        Decimal("1500.00")
    )

    assert result.summary.total_billed == (
        Decimal("1500.00")
    )

    assert len(
        result.accounting.unknown_invoices
    ) == 1

    assert result.summary.reconciliation_difference == (
        Decimal("0.00")
    )

def test_rejected_invoice_without_total(monkeypatch):

    from datetime import date
    from decimal import Decimal
    from src.models import Invoice
    import src.pipeline as pipeline

    def fake_parse(content, source_file=None):

        return Invoice(
            number="DA26-999992",
            invoice_type="Demurrage",
            invoice_date=date(2026, 9, 30),
            source_file=source_file,
            printed_total=None,
            warnings=["Printed total unreadable"],
        )

    monkeypatch.setattr(
        pipeline,
        "parse_invoice",
        fake_parse,
    )

    result = pipeline.run_pipeline(
        documents=[
            pipeline.PDFInput(
                "unreadable.pdf",
                b"x",
            )
        ],
        include_baseline=False,
    )

    assert "unreadable.pdf" in result.failed_files

    assert result.summary.unknown_total == (
        Decimal("0.00")
    )

    assert not result.accounting.unknown_invoices

    assert any(
        "unreadable printed total" in p.problem.lower()
        for p in result.problems
    )

def test_multiple_rejected_invoices(monkeypatch):

    from datetime import date
    from decimal import Decimal
    from src.models import Invoice
    import src.pipeline as pipeline

    def fake_parse(content, source_file=None):

        if source_file == "bad1.pdf":

            number = "DA26-999993"
            amount = Decimal("1000.00")

        else:

            number = "DA26-999994"
            amount = Decimal("2500.00")

        return Invoice(
            number=number,
            invoice_type="Demurrage",
            invoice_date=date(2026, 9, 30),
            source_file=source_file,
            printed_total=amount,
            warnings=["Invoice validation failed"],
        )

    monkeypatch.setattr(
        pipeline,
        "parse_invoice",
        fake_parse,
    )

    result = pipeline.run_pipeline(
        documents=[
            pipeline.PDFInput("bad1.pdf", b"x"),
            pipeline.PDFInput("bad2.pdf", b"y"),
        ],
        include_baseline=False,
    )

    assert result.summary.unknown_pdf_amount == (
        Decimal("3500.00")
    )

    assert result.summary.unknown_ap_amount == (
        Decimal("0.00")
    )

    assert result.summary.total_billed == (
        Decimal("3500.00")
    )

    assert len(
        result.accounting.unknown_invoices
    ) == 2

    assert result.summary.reconciliation_difference == (
        Decimal("0.00")
    )

def test_rejected_invoice_excel_export(monkeypatch):

    from datetime import date
    from decimal import Decimal
    from io import BytesIO
    from openpyxl import load_workbook
    from src.models import Invoice
    from src.export import export_results
    import src.pipeline as pipeline

    def fake_parse(content, source_file=None):

        return Invoice(
            number="DA26-999995",
            invoice_type="Demurrage",
            invoice_date=date(2026, 9, 30),
            source_file=source_file,
            printed_total=Decimal("1750.00"),
            warnings=["Invoice validation failed"],
        )

    monkeypatch.setattr(
        pipeline,
        "parse_invoice",
        fake_parse,
    )

    result = pipeline.run_pipeline(
        documents=[
            pipeline.PDFInput(
                "rejected.pdf",
                b"x",
            )
        ],
        include_baseline=False,
    )

    workbook = load_workbook(
        BytesIO(export_results(result))
    )

    worksheet = workbook["Invoice lines"]

    rows = [
        row
        for row in worksheet.iter_rows(
            min_row=2,
            values_only=True,
        )
        if row[0] == "DA26-999995"
    ]

    assert len(rows) == 1

    row = rows[0]

    assert Decimal(str(row[3])) == (
        Decimal("1750.00")
    )

    assert row[4].lower() == "unknown"

    assert row[5] is None

    assert "PDF rejected.pdf" in row[6]
def test_duplicate_rejected_invoices(monkeypatch):
    from datetime import date
    from decimal import Decimal
    from src.models import Invoice
    import src.pipeline as pipeline

    def fake_parse(content, source_file=None):
        return Invoice(
            number="DA26-999991",
            invoice_type="Demurrage",
            invoice_date=date(2026, 9, 30),
            source_file=source_file,
            printed_total=Decimal("1500.00"),
            warnings=["Invoice total mismatch"],
        )

    monkeypatch.setattr(
        pipeline,
        "parse_invoice",
        fake_parse,
    )

    result = pipeline.run_pipeline(
        documents=[
            pipeline.PDFInput("bad1.pdf", b"x"),
            pipeline.PDFInput("bad2.pdf", b"x"),
        ],
        include_baseline=False,
    )

    assert result.summary.unknown_total == Decimal("1500.00")
    assert result.summary.total_billed == Decimal("1500.00")
    assert len(result.accounting.unknown_invoices) == 1
    assert result.summary.reconciliation_difference == Decimal("0.00")


def test_rejected_invoice_without_total(monkeypatch):
    from datetime import date
    from decimal import Decimal
    from src.models import Invoice
    import src.pipeline as pipeline

    def fake_parse(content, source_file=None):
        return Invoice(
            number="DA26-999992",
            invoice_type="Demurrage",
            invoice_date=date(2026, 9, 30),
            source_file=source_file,
            printed_total=None,
            warnings=["Printed total unreadable"],
        )

    monkeypatch.setattr(
        pipeline,
        "parse_invoice",
        fake_parse,
    )

    result = pipeline.run_pipeline(
        documents=[
            pipeline.PDFInput("unreadable.pdf", b"x")
        ],
        include_baseline=False,
    )

    assert "unreadable.pdf" in result.failed_files
    assert result.summary.unknown_total == Decimal("0.00")
    assert not result.accounting.unknown_invoices
    assert any(
        "unreadable printed total" in p.problem.lower()
        for p in result.problems
    )


def test_multiple_rejected_invoices(monkeypatch):
    from datetime import date
    from decimal import Decimal
    from src.models import Invoice
    import src.pipeline as pipeline

    def fake_parse(content, source_file=None):
        if source_file == "bad1.pdf":
            number = "DA26-999993"
            amount = Decimal("1000.00")
        else:
            number = "DA26-999994"
            amount = Decimal("2500.00")

        return Invoice(
            number=number,
            invoice_type="Demurrage",
            invoice_date=date(2026, 9, 30),
            source_file=source_file,
            printed_total=amount,
            warnings=["Invoice validation failed"],
        )

    monkeypatch.setattr(
        pipeline,
        "parse_invoice",
        fake_parse,
    )

    result = pipeline.run_pipeline(
        documents=[
            pipeline.PDFInput("bad1.pdf", b"x"),
            pipeline.PDFInput("bad2.pdf", b"y"),
        ],
        include_baseline=False,
    )

    assert result.summary.unknown_pdf_amount == Decimal("3500.00")
    assert result.summary.unknown_ap_amount == Decimal("0.00")
    assert result.summary.total_billed == Decimal("3500.00")
    assert len(result.accounting.unknown_invoices) == 2
    assert result.summary.reconciliation_difference == Decimal("0.00")


def test_rejected_invoice_excel_export(monkeypatch):
    from datetime import date
    from decimal import Decimal
    from io import BytesIO
    from openpyxl import load_workbook
    from src.models import Invoice
    from src.export import export_results
    import src.pipeline as pipeline

    def fake_parse(content, source_file=None):
        return Invoice(
            number="DA26-999995",
            invoice_type="Demurrage",
            invoice_date=date(2026, 9, 30),
            source_file=source_file,
            printed_total=Decimal("1750.00"),
            warnings=["Invoice validation failed"],
        )

    monkeypatch.setattr(
        pipeline,
        "parse_invoice",
        fake_parse,
    )

    result = pipeline.run_pipeline(
        documents=[
            pipeline.PDFInput("rejected.pdf", b"x")
        ],
        include_baseline=False,
    )

    workbook_bytes = export_results(result)
    wb = load_workbook(BytesIO(workbook_bytes))
    all_rows = [
        row
        for sheet in wb.worksheets
        for row in sheet.iter_rows(values_only=True)
    ]
    matching = [r for r in all_rows if r and "DA26-999995" in [str(c) for c in r if c is not None]]
    assert matching, "Rejected invoice DA26-999995 not found in exported workbook"