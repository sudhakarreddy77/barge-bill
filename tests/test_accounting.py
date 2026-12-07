
from pathlib import Path
from decimal import Decimal

import pytest

from src.parser import parse_invoice
from src.diesel import load_diesel_prices

from src.reconciliation import reconcile_all

from src.client import (
    load_notices,
    calculate_client_billing,
)

from src.accounting import (
    load_ap,
    reconcile_ap,
    reconcile_pm,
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
def accounting(invoices):

    return reconcile_ap(invoices)


@pytest.fixture(scope="module")
def pm_result(invoices):

    prices = load_diesel_prices()

    reconciled = reconcile_all(
        invoices, prices
    )

    clients = calculate_client_billing(
        reconciled,
        prices,
        load_notices(),
    )

    return reconcile_pm(
        reconciled,
        clients,
    )


def test_unique_ap_records():

    records, problems = load_ap()

    assert len(records) == 39


def test_duplicate_company_posting(accounting):

    record = next(
        r for r in accounting.records
        if r.invoice == "DA26-371213"
    )

    assert record.billed_amount == D("7500")
    assert record.gross_allocations == D("15000")
    assert len(record.companies) == 2


def test_unknown_invoice_count(accounting):

    assert len(
        accounting.unknown_invoices
    ) == 3


def test_unknown_invoice_total(accounting):

    assert accounting.unknown_total == D("13300")


def test_unknown_invoice_numbers(accounting):

    assert {
        row.invoice
        for row in accounting.unknown_invoices
    } == {
        "DA26-371395",
        "DS26-371379",
        "DS26-371419",
    }


def test_wrong_attachment(accounting):

    assert any(
        p.invoice == "DS26-371419"
        and "Incorrect attachment" in p.problem
        for p in accounting.problems
    )


def test_ap_pdf_amount_difference(accounting):

    assert any(
        p.invoice == "FR26-371359"
        and "270.00" in p.problem
        for p in accounting.problems
    )


def test_pm_months(pm_result):

    assert len(
        pm_result.comparisons
    ) == 3


def test_pm_total(pm_result):

    total = sum(
        row.pm_total
        for row in pm_result.comparisons
    )

    assert total == D("349934.77")


def test_pm_correct_client_total(pm_result):

    total = sum(
        row.correct_total
        for row in pm_result.comparisons
    )

    assert total == D("379489.62")


def test_pm_missing_invoice(pm_result):

    assert any(
        p.invoice == "DS26-371379"
        and "without its own PDF" in p.problem
        for p in pm_result.problems
    )


def test_pm_storage_classification(pm_result):

    assert any(
        "Storage classified" in p.problem
        for p in pm_result.problems
    )


def test_ap_wrong_job(accounting):

    assert any(
        p.invoice == "FR26-371296"
        and "differ from contract job" in p.problem
        for p in accounting.problems
    )
def test_pm_correct_job(pm_result):

    assert not any(
        p.invoice == "FR26-371296"
        and "another job" in p.problem
        for p in pm_result.problems
    )