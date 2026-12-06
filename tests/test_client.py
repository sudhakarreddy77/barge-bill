
from pathlib import Path
from datetime import date
from decimal import Decimal

import pytest

from src.parser import parse_invoice
from src.diesel import load_diesel_prices
from src.reconciliation import reconcile_all
from src.models import (
    Invoice,
    Line,
    ChargeKind,
)

from src.client import (
    Notice,
    load_notices,
    check_notice,
    calculate_client_billing,
)


D = Decimal

MONTHS = [
    "2026-06",
    "2026-07",
    "2026-08",
]

INVOICE_DIR = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "invoices"
)


@pytest.fixture(scope="module")
def prices():

    return load_diesel_prices()


@pytest.fixture(scope="module")
def notices():

    return load_notices()


@pytest.fixture(scope="module")
def reconciled(prices):

    invoices = [
        parse_invoice(file)
        for file in sorted(
            INVOICE_DIR.glob("*.pdf")
        )
    ]

    return reconcile_all(
        invoices,
        prices,
    )


@pytest.fixture(scope="module")
def result(reconciled, prices, notices):

    return calculate_client_billing(
        reconciled,
        prices,
        notices,
        requested_months=MONTHS,
    )


def test_notice_count(notices):

    assert len(notices) == 13


def test_notice_exact_deadline(notices):

    eligible, reason = check_notice(
        "PRT1075",
        date(2026, 6, 4),
        notices,
    )

    assert eligible is True


def test_late_notice(notices):

    eligible, reason = check_notice(
        "PRT1482b",
        date(2026, 6, 8),
        notices,
    )

    assert eligible is False


def test_wrong_trip(notices):

    eligible, reason = check_notice(
        "PRT1075",
        date(2026, 6, 5),
        notices,
    )

    assert eligible is False


def test_missing_release(notices):

    eligible, reason = check_notice(
        "PRT1075",
        None,
        notices,
    )

    assert eligible is False


def test_notice_before_release():

    notices = [
        Notice(
            barge="PRT1000",
            release_date=date(2026, 6, 5),
            notice_date=date(2026, 6, 4),
            method="Email",
        )
    ]

    eligible, reason = check_notice(
        "PRT1000",
        date(2026, 6, 5),
        notices,
    )

    assert eligible is False


def test_billing_has_nine_rows(result):

    assert len(result.rows) == 9


def test_tensas_zero_billing(result):

    rows = [
        row
        for row in result.rows
        if row.job == "3120.001"
    ]

    assert len(rows) == 3

    assert all(
        row.total == D("0")
        for row in rows
    )


def test_sabine_markup(
    result,
    reconciled,
):

    rows = [
        row
        for row in result.rows
        if row.job == "3108.002"
    ]

    checks = {
        (c.invoice_number, c.line_number): c
        for c in reconciled.checks
    }

    for row in rows:

        for detail in row.details:

            check = checks[
                (
                    detail.invoice,
                    detail.line_number,
                )
            ]

            if check.owed_amount is not None:

                assert detail.amount == (
                    check.owed_amount * D("1.10")
                )


def test_ascension_tonnage_cap(result):

    rows = [
        row
        for row in result.rows
        if row.job == "3115.006"
    ]

    assert sum(
        row.eligible_tons
        for row in rows
    ) <= D("40000")


def test_ascension_july_no_fuel(result):

    row = next(
        row
        for row in result.rows
        if (
            row.job == "3115.006"
            and row.month == "2026-07"
        )
    )

    assert row.fuel == D("0")


def test_ascension_june_credit(result):

    row = next(
        row
        for row in result.rows
        if (
            row.job == "3115.006"
            and row.month == "2026-06"
        )
    )

    assert row.fuel < 0


def test_billing_totals_balance(result):

    for row in result.rows:

        assert row.total == (
            row.idle_time + row.fuel
        )


def test_fuel_traceability(result):

    rows = [
        row
        for row in result.rows
        if row.job == "3115.006"
    ]

    for row in rows:

        amounts = sum(
            (
                detail.amount
                for detail in row.details
                if (
                    detail.category == "fuel"
                    and detail.amount is not None
                )
            ),
            D("0"),
        )

        assert amounts == row.fuel


def test_zero_adjustment_consumes_cap():

    invoices = []

    for index, month in enumerate(
        [6, 7, 8],
        start=1,
    ):

        tons = D("15000")

        invoices.append(
            Invoice(
                number=f"TEST-{index}",
                invoice_type="Freight",
                invoice_date=date(
                    2026, month, 5
                ),
                source_file=f"test{index}.pdf",
                contract="51219",
                origin="Riverbend Quarry",
                destination="Burnside",
                lines=[
                    Line(
                        line_number=1,
                        kind=ChargeKind.FREIGHT,
                        barge=f"GBL{index}",
                        loading_date=date(
                            2026, month, 1
                        ),
                        actual_tons=tons,
                        billed_tons=tons,
                        billed_rate=D("16.65"),
                        billed_amount=(
                            tons * D("16.65")
                        ),
                    )
                ],
            )
        )

    prices = {
        "2026-06": D("4.606"),
        "2026-07": D("4.700"),
        "2026-08": D("5.253"),
    }

    reconciled = reconcile_all(
        invoices,
        prices,
    )

    result = calculate_client_billing(
        reconciled,
        prices,
        [],
    )

    rows = [
        row
        for row in result.rows
        if row.job == "3115.006"
    ]

    assert [
        row.eligible_tons
        for row in rows
    ] == [
        D("15000"),
        D("15000"),
        D("10000"),
    ]

    assert rows[1].fuel == D("0")
    assert rows[2].fuel == D("1728.00")
