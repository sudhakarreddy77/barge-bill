
from pathlib import Path
from decimal import Decimal

import pytest

from src.parser import parse_invoice
from src.diesel import load_diesel_prices
from src.models import Decision

from src.reconciliation import (
    reconcile_all,
    deduplicate_invoices,
)


D = Decimal

INVOICE_DIR = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "invoices"
)


@pytest.fixture(scope="module")
def invoices():

    return [
        parse_invoice(file)
        for file in sorted(
            INVOICE_DIR.glob("*.pdf")
        )
    ]


@pytest.fixture(scope="module")
def result(invoices):

    return reconcile_all(
        invoices,
        load_diesel_prices(),
    )


def find_check(result, invoice, line):

    return next(
        check
        for check in result.checks
        if (
            check.invoice_number == invoice
            and check.line_number == line
        )
    )


def test_identical_pdf_deduplication(invoices):

    clean, problems = deduplicate_invoices(
        invoices + [invoices[0]]
    )

    assert len(clean) == 36

    assert any(
        "Identical PDF" in p.problem
        for p in problems
    )


def test_invoice_count(result):

    assert len(result.invoices) == 36


def test_line_count(result):

    assert len(result.checks) == 202


def test_original_demurrage_charge(result):

    check = find_check(
        result,
        "DA26-371231",
        4,
    )

    assert check.owed_amount == D("600")


def test_duplicate_demurrage_charge(result):

    check = find_check(
        result,
        "DA26-371252",
        10,
    )

    assert check.decision == Decision.DISPUTE
    assert check.owed_amount == D("0")
    assert check.overcharge == D("600")


def test_credit_applied(result):

    check = find_check(
        result,
        "DA26-371252",
        10,
    )

    assert check.credit_received == D("600")
    assert check.outstanding_dispute == D("0")


def test_credit_memo_accepted(result):

    check = find_check(
        result,
        "CM26-371425",
        1,
    )

    assert check.decision == Decision.ACCEPT
    assert check.billed_amount == D("-600")
    assert check.owed_amount == D("0")


def test_storage_overlap(result):

    check = find_check(
        result,
        "DS26-371402",
        2,
    )

    assert check.decision == Decision.DISPUTE
    assert check.owed_amount == D("1600")
    assert check.overcharge == D("1200")


def test_no_double_credit_deduction(result):

    original = find_check(
        result,
        "DA26-371231",
        4,
    )

    duplicate = find_check(
        result,
        "DA26-371252",
        10,
    )

    credit = find_check(
        result,
        "CM26-371425",
        1,
    )

    total_owed = (
        original.owed_amount
        + duplicate.owed_amount
        + credit.owed_amount
    )

    assert total_owed == D("600")


def test_storage_evidence_problem(result):

    assert any(
        p.invoice == "DS26-371402"
        and "overlaps" in p.problem
        for p in result.problems
    )
