
import csv
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from io import BytesIO
import requests
import pandas as pd

from src.config import DATA_DIR, VENDOR, get_fuel_factor


DIESEL_PATH = DATA_DIR / "diesel_eia.csv"

CENT = Decimal("0.01")


class MissingDieselPriceError(ValueError):
    """Raised when the required EIA month is unavailable."""


def round_money(value: Decimal) -> Decimal:

    return value.quantize(
        CENT,
        rounding=ROUND_HALF_UP,
    )


def month_key(value: date) -> str:

    return value.strftime("%Y-%m")


def load_diesel_prices(
    path: Path = DIESEL_PATH,
) -> dict[str, Decimal]:

    prices = {}

    with Path(path).open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as file:

        reader = csv.DictReader(file)

        required = {
            "month",
            "price_usd_per_gallon",
            "source",
            "retrieved_on",
        }

        if not required.issubset(
            reader.fieldnames or []
        ):
            raise ValueError(
                "Invalid diesel CSV columns"
            )

        for row in reader:

            month = row["month"].strip()

            # Validate YYYY-MM format.
            parsed = date.fromisoformat(
                month + "-01"
            )

            if month_key(parsed) != month:
                raise ValueError(
                    f"Invalid month: {month}"
                )

            price = Decimal(
                row["price_usd_per_gallon"].strip()
            )

            if not price.is_finite() or price <= 0:
                raise ValueError(
                    f"Invalid diesel price: {price}"
                )

            if month in prices:
                raise ValueError(
                    f"Duplicate diesel month: {month}"
                )

            if not row["source"].strip():
                raise ValueError(
                    f"Missing source for {month}"
                )

            date.fromisoformat(
                row["retrieved_on"].strip()
            )

            prices[month] = price

    return prices


def get_diesel_price(
    reference_date: date,
    prices: dict[str, Decimal],
) -> Decimal:

    month = month_key(reference_date)

    if month not in prices:
        raise MissingDieselPriceError(
            f"EIA diesel price missing for {month}"
        )

    return prices[month]


def vendor_fuel_rate(
    index_price: Decimal,
    origin: str,
) -> Decimal:

    config = VENDOR["fuel_escalator"]

    base = Decimal(config["base_price"])

    factor = get_fuel_factor(origin)

    difference = max(
        Decimal("0"),
        index_price - base,
    )

    return round_money(
        difference * factor
    )


def vendor_fuel_amount(
    index_price: Decimal,
    origin: str,
    billed_tons: Decimal,
) -> Decimal:

    rate = vendor_fuel_rate(
        index_price,
        origin,
    )

    return round_money(
        rate * billed_tons
    )


def ascension_fuel_adjustment(
    index_price: Decimal,
    eligible_tons: Decimal,
    client_config: dict,
) -> Decimal:

    config = client_config["fuel"]

    base = Decimal(config["base_price"])

    tolerance = Decimal(config["tolerance"])

    factor = Decimal(config["fuel_factor"])

    upper = base * (1 + tolerance)

    lower = base * (1 - tolerance)

    if eligible_tons < 0:
        raise ValueError(
            "Eligible tons cannot be negative"
        )

    if index_price > upper:

        difference = index_price - upper

    elif index_price < lower:

        difference = index_price - lower

    else:

        return Decimal("0.00")

    return round_money(
        eligible_tons * factor * difference
    )

EIA_DOWNLOAD_URL = (
    "https://www.eia.gov/dnav/pet/hist_xls/"
    "EMD_EPD2D_PTE_R30_DPGm.xls"
)

def fetch_eia_prices() -> dict[str, Decimal]:
    """Retrieve monthly Gulf Coast diesel prices."""

    response = requests.get(
        EIA_DOWNLOAD_URL,
        timeout=15,
    )

    response.raise_for_status()

    frame = pd.read_excel(
        BytesIO(response.content),
        sheet_name="Data 1",
        skiprows=2,
        header=None,
        engine="xlrd",
    )

    prices = {}

    for _, row in frame.iterrows():

        parsed_date = pd.to_datetime(
            row.iloc[0],
            errors="coerce",
        )

        if pd.isna(parsed_date):
            continue

        try:
            price = Decimal(
                str(row.iloc[1])
            )

            if price.is_finite() and price > 0:

                month = parsed_date.strftime(
                    "%Y-%m"
                )

                prices[month] = price

        except Exception:
            continue

    if not prices:
        raise ValueError(
            "No valid EIA prices retrieved"
        )

    return prices


def resolve_diesel_prices(
    required_months: set[str],
):

    prices = load_diesel_prices()

    missing = required_months - set(prices)

    if not missing:
        return prices, []

    warnings = []

    try:

        remote_prices = fetch_eia_prices()

        for month in missing:

            if month in remote_prices:

                prices[month] = (
                    remote_prices[month]
                )

    except Exception as error:

        warnings.append(
            f"EIA retrieval failed: {error}"
        )

    unresolved = (
        required_months - set(prices)
    )

    for month in sorted(unresolved):

        warnings.append(
            f"Official EIA price unavailable "
            f"for {month}"
        )

    return prices, warnings
