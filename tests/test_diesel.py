
from datetime import date
from decimal import Decimal

import pytest

from src.config import get_client

from src.diesel import (
    month_key,
    load_diesel_prices,
    get_diesel_price,
    vendor_fuel_rate,
    vendor_fuel_amount,
    ascension_fuel_adjustment,
    MissingDieselPriceError,
)


D = Decimal


def test_month_key():

    assert month_key(
        date(2026, 5, 17)
    ) == "2026-05"


def test_diesel_lookup():

    prices = {"2026-05": D("5.000")}

    assert get_diesel_price(
        date(2026, 5, 17),
        prices,
    ) == D("5.000")


def test_missing_month():

    with pytest.raises(
        MissingDieselPriceError
    ):

        get_diesel_price(
            date(2026, 6, 1),
            {},
        )


def test_riverbend_rate():

    assert vendor_fuel_rate(
        D("5.00"),
        "Riverbend Quarry",
    ) == D("4.38")


def test_ohio_valley_rate():

    assert vendor_fuel_rate(
        D("5.00"),
        "Ohio Valley Stone",
    ) == D("3.50")


@pytest.mark.parametrize(
    "price",
    ["2.50", "2.00"],
)
def test_zero_escalator(price):

    assert vendor_fuel_rate(
        D(price),
        "Riverbend Quarry",
    ) == D("0.00")


def test_rate_rounded_before_amount():

    assert vendor_fuel_amount(
        D("5.00"),
        "Riverbend Quarry",
        D("1500"),
    ) == D("6570.00")


@pytest.mark.parametrize(
    "price",
    ["4.655", "4.90", "5.145"],
)
def test_ascension_tolerance(price):

    assert ascension_fuel_adjustment(
        D(price),
        D("1000"),
        get_client("51219"),
    ) == D("0.00")


def test_ascension_positive_adjustment():

    assert ascension_fuel_adjustment(
        D("5.50"),
        D("1000"),
        get_client("51219"),
    ) == D("568.00")


def test_ascension_negative_adjustment():

    assert ascension_fuel_adjustment(
        D("4.50"),
        D("1000"),
        get_client("51219"),
    ) == D("-248.00")


def test_load_csv(tmp_path):

    file = tmp_path / "diesel.csv"

    file.write_text(
        "month,price_usd_per_gallon,"
        "source,retrieved_on\n"
        "2026-05,5.000,test-fixture,2026-12-05\n",
        encoding="utf-8",
    )

    assert load_diesel_prices(file) == {
        "2026-05": D("5.000")
    }


def test_duplicate_csv_month(tmp_path):

    file = tmp_path / "diesel.csv"

    file.write_text(
        "month,price_usd_per_gallon,"
        "source,retrieved_on\n"
        "2026-05,5.000,test-fixture,2026-12-05\n"
        "2026-05,5.100,test-fixture,2026-12-05\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        load_diesel_prices(file)
