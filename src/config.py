
import json
from pathlib import Path
from decimal import Decimal


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
CONTRACT_PATH = DATA_DIR / "contract.json"


def load_contract(path: Path = CONTRACT_PATH) -> dict:
    with path.open("r", encoding="utf-8-sig") as file:
        return json.load(file)


CONTRACT = load_contract()
VENDOR = CONTRACT["vendor"]
CLIENTS = CONTRACT["clients"]


def get_freight_rate(
    origin: str,
    destination: str
) -> Decimal:

    for route in VENDOR["freight"]["routes"]:
        if (
            route["origin"].casefold() == origin.strip().casefold()
            and
            route["destination"].casefold() == destination.strip().casefold()
        ):
            return Decimal(route["rate"])

    raise ValueError(
        f"Unknown freight route: {origin} -> {destination}"
    )


def get_fuel_factor(origin: str) -> Decimal:

    factors = VENDOR["fuel_escalator"]["fuel_factors"]

    for name, factor in factors.items():
        if name.casefold() == origin.strip().casefold():
            return Decimal(factor)

    raise ValueError(f"Unknown fuel origin: {origin}")


def get_client(contract_number: str) -> dict:

    contract_number = str(contract_number).strip()

    if contract_number not in CLIENTS:
        raise ValueError(
            f"Unknown client contract: {contract_number}"
        )

    return CLIENTS[contract_number]


def get_client_by_job(job_number: str) -> dict:

    for client in CLIENTS.values():
        if client["job"] == str(job_number).strip():
            return client

    raise ValueError(f"Unknown job: {job_number}")
