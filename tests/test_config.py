
from decimal import Decimal

import pytest

from src.config import (
    get_freight_rate,
    get_fuel_factor,
    get_client,
    get_client_by_job,
    VENDOR,
)


@pytest.mark.parametrize(
    "origin,destination,expected",
    [
        ("Riverbend Quarry", "Cameron", "18.40"),
        ("Ohio Valley Stone", "Cameron", "19.85"),
        ("Riverbend Quarry", "Burnside", "16.65"),
        ("Riverbend Quarry", "Waterproof", "12.90"),
    ],
)
def test_freight_rates(origin, destination, expected):
    assert get_freight_rate(
        origin, destination
    ) == Decimal(expected)


def test_minimum_tonnage():
    assert Decimal(
        VENDOR["freight"]["minimum_billed_tons"]
    ) == Decimal("1500")


def test_fuel_factors():
    assert get_fuel_factor(
        "Riverbend Quarry"
    ) == Decimal("1.75")

    assert get_fuel_factor(
        "Ohio Valley Stone"
    ) == Decimal("1.40")


def test_demurrage():
    assert VENDOR["demurrage"]["combined_free_days"] == 8

    assert Decimal(
        VENDOR["demurrage"]["daily_rate"]
    ) == Decimal("300")


def test_storage():
    assert VENDOR["storage"]["free_days"] == 0

    assert Decimal(
        VENDOR["storage"]["daily_rate"]
    ) == Decimal("400")


def test_sabine():
    client = get_client("51207")

    assert client["job"] == "3108.002"
    assert Decimal(
        client["idle_time"]["markup"]
    ) == Decimal("0.10")


def test_ascension():
    client = get_client("51219")

    assert client["idle_time"]["notice_deadline_days"] == 7
    assert Decimal(
        client["fuel"]["tonnage_cap"]
    ) == Decimal("40000")


def test_tensas():
    client = get_client("51233")

    assert client["idle_time"]["recoverable"] is False
    assert client["fuel"]["method"] == "none"


def test_job_lookup():
    assert get_client_by_job(
        "3115.006"
    )["name"] == "Ascension Steel Site Prep"


def test_unknown_route():
    with pytest.raises(ValueError):
        get_freight_rate("Unknown", "Cameron")


def test_unknown_contract():
    with pytest.raises(ValueError):
        get_client("99999")
