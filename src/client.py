
import csv

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from src.config import (
    DATA_DIR,
    CLIENTS,
    get_client,
)

from src.models import ChargeKind

from src.diesel import (
    get_diesel_price,
    ascension_fuel_adjustment,
    month_key,
    round_money,
    MissingDieselPriceError,
)

from src.reconciliation import (
    ReconciliationResult,
    Problem,
    normalize_barge,
)


D = Decimal
ZERO = D("0.00")

NOTICE_PATH = DATA_DIR / "notices_ascension.csv"


# ==================================================
# 1. CLIENT BILLING MODELS
# ==================================================

@dataclass
class Notice:

    barge: str
    release_date: date
    notice_date: date
    method: str

    @property
    def delay_days(self):

        return (
            self.notice_date
            - self.release_date
        ).days


@dataclass
class BillingDetail:

    job: str
    month: str
    invoice: str
    line_number: int
    barge: str | None
    category: str
    amount: Decimal | None
    reason: str


@dataclass
class ClientBilling:

    job: str
    name: str
    month: str

    idle_time: Decimal = ZERO
    fuel: Decimal = ZERO

    eligible_tons: Decimal = ZERO
    cumulative_tons: Decimal = ZERO

    incomplete: bool = False

    details: list[BillingDetail] = field(
        default_factory=list
    )

    reasons: list[str] = field(
        default_factory=list
    )

    @property
    def total(self):

        return round_money(
            self.idle_time + self.fuel
        )


@dataclass
class ClientResult:

    rows: list[ClientBilling] = field(
        default_factory=list
    )

    problems: list[Problem] = field(
        default_factory=list
    )


# ==================================================
# 2. LOAD WRITTEN NOTICES
# ==================================================

def load_notices(
    path: Path = NOTICE_PATH,
) -> list[Notice]:

    notices = []

    with Path(path).open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as file:

        reader = csv.DictReader(file)

        for row in reader:

            notices.append(
                Notice(
                    barge=normalize_barge(
                        row["Barge"]
                    ),
                    release_date=date.fromisoformat(
                        row[
                            "Released at destination"
                        ].strip()
                    ),
                    notice_date=date.fromisoformat(
                        row["Notice sent"].strip()
                    ),
                    method=row["Sent how"].strip(),
                )
            )

    return notices


# ==================================================
# 3. NOTICE ELIGIBILITY
# ==================================================

def check_notice(
    barge,
    release_date,
    notices,
    deadline=7,
):

    if release_date is None:

        return (
            False,
            "Destination release date unavailable",
        )

    matching = [
        notice
        for notice in notices
        if (
            notice.barge
            == normalize_barge(barge)
            and notice.release_date
            == release_date
        )
    ]

    if not matching:

        return (
            False,
            "No written notice for this trip",
        )

    timely = [
        notice
        for notice in matching
        if (
            0 <= notice.delay_days <= deadline
            and notice.method.strip()
        )
    ]

    if timely:

        notice = min(
            timely,
            key=lambda item: item.notice_date,
        )

        return (
            True,
            f"Written notice sent after "
            f"{notice.delay_days} calendar days",
        )

    delays = sorted(
        notice.delay_days
        for notice in matching
    )

    return (
        False,
        f"No qualifying written notice; "
        f"recorded delays: {delays} days",
    )


# ==================================================
# 4. PREPARE MONTHLY CLIENT ROWS
# ==================================================

def prepare_rows(
    invoices,
    requested_months=None,
):

    months = set(
        requested_months or []
    )

    months.update(
        month_key(invoice.invoice_date)
        for invoice in invoices
    )

    rows = {}

    for month in sorted(months):

        for contract, client in CLIENTS.items():

            rows[
                (contract, month)
            ] = ClientBilling(
                job=client["job"],
                name=client["name"],
                month=month,
            )

    return rows


# ==================================================
# 5. BUILD DESTINATION RELEASE INDEX
# ==================================================

def build_release_index(
    invoices,
    check_map,
):

    index = defaultdict(set)

    for invoice in invoices:

        for line in invoice.lines:

            if line.kind != ChargeKind.DEMURRAGE:
                continue

            if not line.destination_released:
                continue

            check = check_map.get(
                (
                    invoice.number,
                    line.line_number,
                )
            )

            if (
                check is None
                or check.owed_amount is None
            ):
                continue

            index[
                (
                    invoice.contract,
                    normalize_barge(line.barge),
                )
            ].add(
                (
                    line.destination_placed,
                    line.destination_released,
                )
            )

    return index


def find_storage_release(
    invoice,
    line,
    release_index,
):

    if not line.fleet_in or not line.fleet_out:
        return None

    candidates = release_index.get(
        (
            invoice.contract,
            normalize_barge(line.barge),
        ),
        set(),
    )

    matches = {
        released.date()
        for placed, released in candidates
        if (
            placed is not None
            and line.fleet_in
            <= placed
            <= line.fleet_out
        )
    }

    if len(matches) != 1:
        return None

    return next(iter(matches))


# ==================================================
# 6. TRACEABLE BILLING DETAILS
# ==================================================

def add_detail(
    row,
    invoice,
    line,
    category,
    amount,
    reason,
):

    row.details.append(
        BillingDetail(
            job=row.job,
            month=row.month,
            invoice=invoice.number,
            line_number=line.line_number,
            barge=line.barge,
            category=category,
            amount=amount,
            reason=reason,
        )
    )

    if amount is None:

        row.incomplete = True
        return

    if category == "idle_time":

        row.idle_time += amount

    elif category == "fuel":

        row.fuel += amount


# ==================================================
# 7. SABINE PASS BILLING
# ==================================================

def bill_sabine(
    row,
    invoice,
    line,
    check,
    client,
):

    if line.kind not in (
        ChargeKind.DEMURRAGE,
        ChargeKind.STORAGE,
        ChargeKind.ESCALATOR,
    ):
        return

    category = (
        "fuel"
        if line.kind == ChargeKind.ESCALATOR
        else "idle_time"
    )

    if check.owed_amount is None:

        add_detail(
            row, invoice, line,
            category,
            None,
            "Vendor cost unknown; not billed",
        )

        return

    markup = D(
        client[category]["markup"]
    )

    # Preserve unrounded values until monthly
    # aggregation to avoid premature rounding.

    amount = (
        check.owed_amount
        * (1 + markup)
    )

    add_detail(
        row,
        invoice,
        line,
        category,
        amount,
        (
            f"Clause 2.1: corrected vendor "
            f"cost {check.owed_amount} "
            f"x {1 + markup}"
        ),
    )


# ==================================================
# 8. ASCENSION IDLE TIME
# ==================================================

def bill_ascension_idle(
    row,
    invoice,
    line,
    check,
    notices,
    release_index,
    client,
    problems,
):

    if line.kind not in (
        ChargeKind.DEMURRAGE,
        ChargeKind.STORAGE,
    ):
        return

    if check.owed_amount is None:

        add_detail(
            row, invoice, line,
            "idle_time",
            None,
            "Vendor cost unknown; not billed",
        )

        return

    # Duplicate charges and legitimately free
    # services do not create client recovery.

    if check.owed_amount == ZERO:

        add_detail(
            row, invoice, line,
            "idle_time",
            ZERO,
            "No contractual vendor cost",
        )

        return

    if line.kind == ChargeKind.DEMURRAGE:

        release = line.trip_release_date

    else:

        release = find_storage_release(
            invoice,
            line,
            release_index,
        )

    eligible, reason = check_notice(
        line.barge,
        release,
        notices,
        client["idle_time"][
            "notice_deadline_days"
        ],
    )

    amount = (
        check.owed_amount
        if eligible
        else ZERO
    )

    add_detail(
        row, invoice, line,
        "idle_time",
        amount,
        f"Clause 2.2: {reason}",
    )

    if not eligible:

        problems.append(
            Problem(
                invoice=invoice.number,
                problem=(
                    f"Ascension idle time for "
                    f"{line.barge}: {reason}"
                ),
                action=(
                    f"Do not bill the client "
                    f"${check.owed_amount:,.2f} "
                    f"without qualifying evidence."
                ),
            )
        )


# ==================================================
# 9. ASCENSION MONTHLY FUEL ADJUSTMENT
# ==================================================

def bill_ascension_fuel(
    rows,
    invoices,
    check_map,
    prices,
    problems,
):

    client = get_client("51219")

    fuel_config = client["fuel"]

    cap = D(
        fuel_config["tonnage_cap"]
    )

    start = date.fromisoformat(
        fuel_config["cap_start_date"]
    )

    monthly_lines = defaultdict(list)

    for invoice in invoices:

        if invoice.contract != "51219":
            continue

        if invoice.invoice_date < start:
            continue

        for line in invoice.lines:

            # Freight rows only.
            # Never count escalator tons again.

            if line.kind != ChargeKind.FREIGHT:
                continue

            check = check_map.get(
                (
                    invoice.number,
                    line.line_number,
                )
            )

            if (
                check is None
                or check.owed_amount is None
                or line.billed_tons is None
            ):

                problems.append(
                    Problem(
                        invoice=invoice.number,
                        problem=(
                            "Fuel adjustment tonnage "
                            "cannot be verified"
                        ),
                        action=(
                            "Review freight line before "
                            "billing Ascension."
                        ),
                    )
                )

                rows[
                    (
                        "51219",
                        month_key(
                            invoice.invoice_date
                        ),
                    )
                ].incomplete = True

                continue

            # A confirmed duplicate freight
            # charge has no valid cost.

            if check.owed_amount == ZERO:
                continue

            monthly_lines[
                month_key(invoice.invoice_date)
            ].append(
                (invoice, line)
            )

    cumulative = ZERO

    for month in sorted(
        monthly_lines
    ):

        row = rows[("51219", month)]

        allocations = []

        for invoice, line in sorted(
            monthly_lines[month],
            key=lambda item: (
                item[0].invoice_date,
                item[0].number,
                item[1].line_number,
            ),
        ):

            remaining = max(
                ZERO,
                cap - cumulative,
            )

            eligible = min(
                max(
                    ZERO,
                    line.billed_tons,
                ),
                remaining,
            )

            cumulative += eligible

            row.eligible_tons += eligible

            allocations.append(
                (invoice, line, eligible)
            )

        row.cumulative_tons = cumulative

        if row.eligible_tons == ZERO:

            row.reasons.append(
                "40,000-ton cap exhausted"
            )

            for invoice, line, tons in allocations:

                add_detail(
                    row, invoice, line,
                    "fuel",
                    ZERO,
                    "No tonnage remaining under cap",
                )

            continue

        try:

            price = get_diesel_price(
                date.fromisoformat(
                    month + "-01"
                ),
                prices,
            )

        except MissingDieselPriceError as error:

            row.incomplete = True

            row.reasons.append(
                str(error)
            )

            for invoice, line, tons in allocations:

                add_detail(
                    row, invoice, line,
                    "fuel",
                    None,
                    str(error),
                )

            problems.append(
                Problem(
                    invoice=f"51219 / {month}",
                    problem=str(error),
                    action=(
                        "Retrieve official EIA price "
                        "before finalizing client bill."
                    ),
                )
            )

            continue

        monthly_amount = (
            ascension_fuel_adjustment(
                price,
                row.eligible_tons,
                client,
            )
        )

        row.reasons.append(
            f"Clause 2.2: EIA {month} "
            f"=${price}; eligible tons "
            f"{row.eligible_tons}; cumulative "
            f"{cumulative}/{cap}"
        )

        # Allocate the rounded monthly amount
        # back to freight rows for traceability.

        assigned = ZERO

        positive = [
            i
            for i, item in enumerate(allocations)
            if item[2] > ZERO
        ]

        last_positive = positive[-1]

        for i, (
            invoice, line, eligible
        ) in enumerate(allocations):

            if eligible == ZERO:

                amount = ZERO

            elif i == last_positive:

                amount = (
                    monthly_amount - assigned
                )

            else:

                amount = round_money(
                    monthly_amount
                    * eligible
                    / row.eligible_tons
                )

            assigned += amount

            add_detail(
                row,
                invoice,
                line,
                "fuel",
                amount,
                (
                    f"EIA ${price}; eligible tons "
                    f"{eligible} of "
                    f"{line.billed_tons}; "
                    f"monthly adjustment allocation"
                ),
            )


# ==================================================
# 10. TENSAS BILLING
# ==================================================

def bill_tensas(
    row,
    invoice,
    line,
):

    if line.kind not in (
        ChargeKind.DEMURRAGE,
        ChargeKind.STORAGE,
        ChargeKind.ESCALATOR,
    ):
        return

    category = (
        "fuel"
        if line.kind == ChargeKind.ESCALATOR
        else "idle_time"
    )

    add_detail(
        row,
        invoice,
        line,
        category,
        ZERO,
        (
            "Clause 2.3: lump sum; "
            "no additional barge cost recovery"
        ),
    )


# ==================================================
# 11. MASTER CLIENT BILLING FUNCTION
# ==================================================

def calculate_client_billing(
    reconciled: ReconciliationResult,
    prices: dict[str, Decimal],
    notices: list[Notice],
    requested_months=None,
) -> ClientResult:

    invoices = reconciled.invoices

    problems = []

    rows = prepare_rows(
        invoices,
        requested_months,
    )

    check_map = {
        (
            check.invoice_number,
            check.line_number,
        ): check
        for check in reconciled.checks
    }

    release_index = build_release_index(
        invoices,
        check_map,
    )

    for invoice in invoices:

        if invoice.contract not in CLIENTS:

            problems.append(
                Problem(
                    invoice=invoice.number,
                    problem="Unknown client contract",
                    action=(
                        "Confirm job mapping before "
                        "billing the client."
                    ),
                )
            )

            continue

        client = get_client(
            invoice.contract
        )

        row = rows[
            (
                invoice.contract,
                month_key(invoice.invoice_date),
            )
        ]

        for line in invoice.lines:

            if line.kind == ChargeKind.CREDIT:
                continue

            check = check_map.get(
                (
                    invoice.number,
                    line.line_number,
                )
            )

            if check is None:

                row.incomplete = True
                continue

            if invoice.contract == "51207":

                bill_sabine(
                    row,
                    invoice,
                    line,
                    check,
                    client,
                )

            elif invoice.contract == "51219":

                bill_ascension_idle(
                    row,
                    invoice,
                    line,
                    check,
                    notices,
                    release_index,
                    client,
                    problems,
                )

            elif invoice.contract == "51233":

                bill_tensas(
                    row,
                    invoice,
                    line,
                )

    bill_ascension_fuel(
        rows,
        invoices,
        check_map,
        prices,
        problems,
    )

    ordered = sorted(
        rows.values(),
        key=lambda row: (
            row.job,
            row.month,
        ),
    )

    # Carry the cumulative tonnage forward
    # into months without eligible freight.

    running = ZERO

    for row in ordered:

        row.idle_time = round_money(
            row.idle_time
        )

        row.fuel = round_money(
            row.fuel
        )

        if row.job == "3108.002":

            row.reasons.append(
                "Clause 2.1: corrected idle time "
                "and escalator cost plus 10%"
            )

        elif row.job == "3115.006":

            running += row.eligible_tons

            row.cumulative_tons = running

            row.reasons.append(
                "Clause 2.2: timely written notice "
                "required for idle time"
            )

        elif row.job == "3120.001":

            row.reasons.append(
                "Clause 2.3: lump sum; "
                "no additional recovery"
            )

    return ClientResult(
        rows=ordered,
        problems=problems,
    )
