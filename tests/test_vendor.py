
from pathlib import Path
from datetime import date, datetime
from decimal import Decimal

import pytest

from src.models import (
    Invoice,
    Line,
    ChargeKind,
    Decision,
)

from src.parser import parse_invoice

from src.vendor import (
    correct_billed_tons,
    elapsed_days,
    holiday_days,
    calculate_demurrage_days,
    check_line,
    check_invoice,
    check_all,
)


D = Decimal

INVOICE_DIR = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "invoices"
)

PRICES = {
    "2026-05": D("5.124"),
    "2026-06": D("4.606"),
    "2026-07": D("4.700"),
    "2026-08": D("5.253"),
}


def dt(value):

    return datetime.fromisoformat(value)


def sample_invoice():

    return Invoice(
        number="TEST-001",
        invoice_type="Freight",
        invoice_date=date(2026, 6, 4),
        source_file="test.pdf",
        contract="51207",
        origin="Riverbend Quarry",
        destination="Cameron",
    )


# ==================================================
# TONNAGE
# ==================================================

@pytest.mark.parametrize(
    "actual,expected",
    [
        ("1000", "1500"),
        ("1499.99", "1500"),
        ("1500", "1500"),
        ("2000", "2000"),
    ],
)
def test_minimum_tonnage(actual, expected):

    assert correct_billed_tons(
        D(actual)
    ) == D(expected)


def test_negative_tonnage():

    with pytest.raises(ValueError):

        correct_billed_tons(D("-1"))


# ==================================================
# TIME CALCULATIONS
# ==================================================

@pytest.mark.parametrize(
    "end,expected",
    [
        ("2026-06-01T07:00", 0),
        ("2026-06-01T08:00", 1),
        ("2026-06-02T07:00", 1),
        ("2026-06-02T07:01", 2),
    ],
)
def test_elapsed_days(end, expected):

    assert elapsed_days(
        dt("2026-06-01T07:00"),
        dt(end),
    ) == expected


def test_invalid_time_interval():

    with pytest.raises(ValueError):

        elapsed_days(
            dt("2026-06-02T07:00"),
            dt("2026-06-01T07:00"),
        )


def test_holiday_overlap():

    assert holiday_days(
        dt("2026-05-24T07:00"),
        dt("2026-05-26T07:00"),
    ) == 1


def test_holiday_boundary():

    assert holiday_days(
        dt("2026-05-24T07:00"),
        dt("2026-05-25T00:00"),
    ) == 0


# ==================================================
# FREIGHT
# ==================================================

def test_correct_freight():

    invoice = sample_invoice()

    line = Line(
        line_number=1,
        kind=ChargeKind.FREIGHT,
        billed_amount=D("36800"),
        actual_tons=D("2000"),
        billed_tons=D("2000"),
        billed_rate=D("18.40"),
    )

    result = check_line(
        invoice, line, PRICES
    )

    assert result.decision == Decision.ACCEPT
    assert result.owed_amount == D("36800")


def test_freight_wrong_rate():

    invoice = sample_invoice()

    line = Line(
        line_number=1,
        kind=ChargeKind.FREIGHT,
        billed_amount=D("40000"),
        actual_tons=D("2000"),
        billed_tons=D("2000"),
        billed_rate=D("20.00"),
    )

    result = check_line(
        invoice, line, PRICES
    )

    assert result.decision == Decision.DISPUTE
    assert result.owed_amount == D("36800")
    assert result.overcharge == D("3200")


def test_freight_minimum():

    invoice = sample_invoice()

    line = Line(
        line_number=1,
        kind=ChargeKind.FREIGHT,
        billed_amount=D("27600"),
        actual_tons=D("1300"),
        billed_tons=D("1500"),
        billed_rate=D("18.40"),
    )

    result = check_line(
        invoice, line, PRICES
    )

    assert result.decision == Decision.ACCEPT
    assert result.owed_amount == D("27600")


# ==================================================
# FUEL
# ==================================================

def test_correct_fuel():

    invoice = sample_invoice()

    line = Line(
        line_number=1,
        kind=ChargeKind.ESCALATOR,
        billed_amount=D("9180"),
        actual_tons=D("2000"),
        billed_tons=D("2000"),
        billed_rate=D("4.59"),
        loading_date=date(2026, 5, 17),
    )

    result = check_line(
        invoice, line, PRICES
    )

    assert result.decision == Decision.ACCEPT
    assert result.owed_amount == D("9180")


def test_missing_diesel_price():

    invoice = sample_invoice()

    line = Line(
        line_number=1,
        kind=ChargeKind.ESCALATOR,
        billed_amount=D("9180"),
        actual_tons=D("2000"),
        billed_tons=D("2000"),
        billed_rate=D("4.59"),
        loading_date=date(2026, 9, 1),
    )

    result = check_line(
        invoice, line, PRICES
    )

    assert result.decision == Decision.UNKNOWN
    assert result.owed_amount is None


# ==================================================
# DEMURRAGE
# ==================================================

def test_combined_free_days():

    result = calculate_demurrage_days(
        dt("2026-06-01T07:00"),
        dt("2026-06-05T07:00"),
        dt("2026-06-10T07:00"),
        dt("2026-06-18T07:00"),
    )

    assert result["total_days"] == 12
    assert result["free_days_used"] == 8
    assert result["chargeable_days"] == 4


def test_no_demurrage():

    result = calculate_demurrage_days(
        dt("2026-06-01T07:00"),
        dt("2026-06-03T07:00"),
        dt("2026-06-10T07:00"),
        dt("2026-06-13T07:00"),
    )

    assert result["chargeable_days"] == 0


def test_demurrage_holiday():
    result = calculate_demurrage_days(
        dt("2026-05-24T07:00"),
        dt("2026-05-26T07:00"),
        dt("2026-05-28T07:00"),
        dt("2026-06-02T07:00"),
    )
    assert result["total_days"] == 7
    assert result["holidays"] == 1
    assert result["free_days_used"] == 6
    assert result["chargeable_days"] == 0
    
def test_holiday_after_free_allowance():
    result = calculate_demurrage_days(
        dt("2026-06-20T07:00"),
        dt("2026-06-25T07:00"),
        dt("2026-07-01T07:00"),
        dt("2026-07-08T07:00"),
    )

    assert result["total_days"] == 12
    assert result["holidays"] == 1
    assert result["free_days_used"] == 8
    assert result["chargeable_days"] == 3

def test_demurrage_actual_invoice():

    invoice = parse_invoice(
        INVOICE_DIR / "318220.pdf"
    )

    results = check_invoice(
        invoice, PRICES
    )

    result = results[1]

    assert result.decision == Decision.DISPUTE
    assert result.billed_amount == D("1500")
    assert result.owed_amount == D("1200")
    assert result.overcharge == D("300")


# ==================================================
# STORAGE
# ==================================================

def test_correct_storage():

    invoice = sample_invoice()

    line = Line(
        line_number=1,
        kind=ChargeKind.STORAGE,
        billed_amount=D("1200"),
        fleet_in=dt("2026-06-01T07:00"),
        fleet_out=dt("2026-06-03T08:00"),
        billed_days=D("3"),
        billed_rate=D("400"),
    )

    result = check_line(
        invoice, line, PRICES
    )

    assert result.decision == Decision.ACCEPT
    assert result.owed_amount == D("1200")


def test_storage_overcharge():

    invoice = sample_invoice()

    line = Line(
        line_number=1,
        kind=ChargeKind.STORAGE,
        billed_amount=D("1600"),
        fleet_in=dt("2026-06-01T07:00"),
        fleet_out=dt("2026-06-03T08:00"),
        billed_days=D("4"),
        billed_rate=D("400"),
    )

    result = check_line(
        invoice, line, PRICES
    )

    assert result.decision == Decision.DISPUTE
    assert result.owed_amount == D("1200")
    assert result.overcharge == D("400")


# ==================================================
# CREDIT AND INCOMPLETE DATA
# ==================================================

def test_credit_deferred():

    invoice = parse_invoice(
        INVOICE_DIR / "318390.pdf"
    )

    result = check_invoice(
        invoice, PRICES
    )[0]

    assert result.decision == Decision.UNKNOWN
    assert result.owed_amount is None


def test_missing_actual_tons():

    invoice = sample_invoice()

    line = Line(
        line_number=1,
        kind=ChargeKind.FREIGHT,
        billed_amount=D("10000"),
    )

    result = check_line(
        invoice, line, PRICES
    )

    assert result.decision == Decision.UNKNOWN


# ==================================================
# BATCH VALIDATION
# ==================================================

def test_all_invoices_checked():

    invoices = [
        parse_invoice(file)
        for file in sorted(
            INVOICE_DIR.glob("*.pdf")
        )
    ]

    results = check_all(
        invoices,
        PRICES,
    )

    expected = sum(
        len(invoice.lines)
        for invoice in invoices
    )

    assert len(results) == expected

    assert any(
        result.decision == Decision.DISPUTE
        for result in results
    )
