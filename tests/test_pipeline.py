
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
