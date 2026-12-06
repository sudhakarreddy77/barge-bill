
from decimal import Decimal

from src.models import Check, Decision


def test_overcharge():
    result = Check(
        invoice_number="TEST-001",
        line_number=1,
        decision=Decision.DISPUTE,
        billed_amount=Decimal("10000"),
        owed_amount=Decimal("8000"),
        reason="Incorrect vendor charge",
    )

    assert result.overcharge == Decimal("2000")


def test_partial_credit():
    result = Check(
        invoice_number="TEST-002",
        line_number=1,
        decision=Decision.DISPUTE,
        billed_amount=Decimal("10000"),
        owed_amount=Decimal("8000"),
        reason="Incorrect vendor charge",
        credit_received=Decimal("600"),
    )

    assert result.outstanding_dispute == Decimal("1400")


def test_unknown_amount():
    result = Check(
        invoice_number="TEST-003",
        line_number=1,
        decision=Decision.UNKNOWN,
        billed_amount=Decimal("5000"),
        owed_amount=None,
        reason="Missing supporting information",
    )

    assert result.overcharge is None
    assert result.outstanding_dispute is None


def test_correct_charge():
    result = Check(
        invoice_number="TEST-004",
        line_number=1,
        decision=Decision.ACCEPT,
        billed_amount=Decimal("5000"),
        owed_amount=Decimal("5000"),
        reason="Correct vendor charge",
    )

    assert result.overcharge == Decimal("0")
    assert result.outstanding_dispute == Decimal("0")
