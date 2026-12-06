
from datetime import date, datetime, timedelta
from decimal import Decimal
from math import ceil

from src.models import (
    Invoice,
    Line,
    Check,
    ChargeKind,
    Decision,
)

from src.config import (
    VENDOR,
    get_freight_rate,
)

from src.diesel import (
    get_diesel_price,
    vendor_fuel_rate,
    round_money,
)


D = Decimal

ZERO = D("0.00")

HOLIDAYS = {
    date.fromisoformat(value)
    for value in VENDOR["demurrage"]["holidays"]
}


# ==================================================
# 1. SHARED CALCULATION HELPERS
# ==================================================

def correct_billed_tons(
    actual_tons: Decimal,
) -> Decimal:

    if actual_tons < 0:
        raise ValueError(
            "Actual tons cannot be negative"
        )

    minimum = D(
        VENDOR["freight"]["minimum_billed_tons"]
    )

    return max(actual_tons, minimum)


def elapsed_days(
    start: datetime,
    end: datetime,
) -> int:

    if end < start:
        raise ValueError(
            "Release precedes placement"
        )

    seconds = (end - start).total_seconds()

    return ceil(seconds / 86400)


def holiday_days(
    start: datetime,
    end: datetime,
    holidays: set[date] = HOLIDAYS,
) -> int:

    if end < start:
        raise ValueError(
            "Invalid time interval"
        )

    count = 0

    for holiday in holidays:

        holiday_start = datetime.combine(
            holiday,
            datetime.min.time(),
        )

        holiday_end = (
            holiday_start + timedelta(days=1)
        )

        overlap_start = max(
            start, holiday_start
        )

        overlap_end = min(
            end, holiday_end
        )

        if overlap_start < overlap_end:
            count += 1

    return count


def calculate_demurrage_days(
    origin_placed: datetime,
    origin_released: datetime,
    destination_placed: datetime,
    destination_released: datetime,
    holidays: set[date] = HOLIDAYS,
) -> dict:

    if destination_placed < origin_released:
        raise ValueError(
            "Destination placement precedes "
            "origin release"
        )

    origin_days = elapsed_days(
        origin_placed,
        origin_released,
    )

    destination_days = elapsed_days(
        destination_placed,
        destination_released,
    )

    total_days = (
        origin_days + destination_days
    )

    excluded_holidays = (
        holiday_days(
            origin_placed,
            origin_released,
            holidays,
        )
        +
        holiday_days(
            destination_placed,
            destination_released,
            holidays,
        )
    )

    eligible_free_days = max(
        0,
        total_days - excluded_holidays,
    )

    allowance = VENDOR[
        "demurrage"
    ]["combined_free_days"]

    free_days_used = min(
        allowance,
        eligible_free_days,
    )

    chargeable_days = max(
    0,
    total_days
    - excluded_holidays
    - free_days_used,
)

    return {
        "origin_days": origin_days,
        "destination_days": destination_days,
        "total_days": total_days,
        "holidays": excluded_holidays,
        "free_days_used": free_days_used,
        "chargeable_days": chargeable_days,
    }


# ==================================================
# 2. CREATE VALIDATION RESULTS
# ==================================================

def make_check(
    invoice: Invoice,
    line: Line,
    owed: Decimal,
    clause: str,
    formula: str,
    issues: list[str],
) -> Check:

    owed = round_money(owed)

    if line.billed_amount != owed:

        difference = (
            line.billed_amount - owed
        )

        if difference > ZERO:

            issues.append(
                f"Overbilled by "
                f"${difference:,.2f}"
            )

        else:

            issues.append(
                f"Underbilled by "
                f"${abs(difference):,.2f}"
            )

    decision = (
        Decision.DISPUTE
        if issues
        else Decision.ACCEPT
    )

    reason = (
        "; ".join(issues)
        if issues
        else "Charge complies with contract"
    )

    return Check(
        invoice_number=invoice.number,
        line_number=line.line_number,
        decision=decision,
        billed_amount=line.billed_amount,
        owed_amount=owed,
        reason=reason,
        clause=clause,
        formula=formula,
    )


def unknown_check(
    invoice: Invoice,
    line: Line,
    reason: str,
) -> Check:

    return Check(
        invoice_number=invoice.number,
        line_number=line.line_number,
        decision=Decision.UNKNOWN,
        billed_amount=line.billed_amount,
        owed_amount=None,
        reason=reason,
    )


# ==================================================
# 3. FREIGHT VALIDATION
# ==================================================

def check_freight(
    invoice: Invoice,
    line: Line,
) -> Check:

    if line.actual_tons is None:
        raise ValueError(
            "Actual tonnage is missing"
        )

    origin = line.origin or invoice.origin
    destination = invoice.destination

    if not origin or not destination:
        raise ValueError(
            "Origin or destination missing"
        )

    tons = correct_billed_tons(
        line.actual_tons
    )

    rate = get_freight_rate(
        origin,
        destination,
    )

    owed = round_money(
        tons * rate
    )

    issues = []

    if line.billed_tons != tons:

        issues.append(
            f"Billed tons {line.billed_tons} "
            f"should be {tons}"
        )

    if line.billed_rate != rate:

        issues.append(
            f"Freight rate {line.billed_rate} "
            f"should be {rate}"
        )

    formula = (
        f"max({line.actual_tons}, 1500) "
        f"x {rate} = {owed}"
    )

    return make_check(
        invoice,
        line,
        owed,
        "1.1",
        formula,
        issues,
    )


# ==================================================
# 4. FUEL ESCALATOR VALIDATION
# ==================================================

def check_escalator(
    invoice: Invoice,
    line: Line,
    prices: dict[str, Decimal],
) -> Check:

    if line.actual_tons is None:
        raise ValueError(
            "Actual tonnage is missing"
        )

    if line.loading_date is None:
        raise ValueError(
            "Loading date is missing"
        )

    origin = line.origin or invoice.origin

    if not origin:
        raise ValueError(
            "Loading origin is missing"
        )

    index = get_diesel_price(
        line.loading_date,
        prices,
    )

    rate = vendor_fuel_rate(
        index,
        origin,
    )

    tons = correct_billed_tons(
        line.actual_tons
    )

    owed = round_money(
        tons * rate
    )

    issues = []

    if line.billed_tons != tons:

        issues.append(
            f"Escalator billed tons "
            f"{line.billed_tons} "
            f"should be {tons}"
        )

    if line.billed_rate != rate:

        issues.append(
            f"Fuel escalator rate "
            f"{line.billed_rate} "
            f"should be {rate}"
        )

    month = line.loading_date.strftime(
        "%Y-%m"
    )

    formula = (
        f"EIA {month}: ${index}/gal; "
        f"rounded escalator rate {rate}; "
        f"{tons} x {rate} = {owed}"
    )

    return make_check(
        invoice,
        line,
        owed,
        "1.2",
        formula,
        issues,
    )


# ==================================================
# 5. DEMURRAGE VALIDATION
# ==================================================

def check_demurrage(
    invoice: Invoice,
    line: Line,
) -> Check:

    timestamps = [
        line.origin_placed,
        line.origin_released,
        line.destination_placed,
        line.destination_released,
    ]

    if any(
        value is None
        for value in timestamps
    ):
        raise ValueError(
            "Demurrage timestamps missing"
        )

    days = calculate_demurrage_days(
        *timestamps
    )

    rate = D(
        VENDOR["demurrage"]["daily_rate"]
    )

    owed = round_money(
        D(days["chargeable_days"]) * rate
    )

    issues = []

    comparisons = [
        (
            "Origin days",
            line.billed_origin_days,
            days["origin_days"],
        ),
        (
            "Destination days",
            line.billed_destination_days,
            days["destination_days"],
        ),
        (
            "Total days",
            line.billed_total_days,
            days["total_days"],
        ),
        (
            "Net days",
            line.billed_net_days,
            days["chargeable_days"],
        ),
    ]

    for label, billed, correct in comparisons:

        if (
            billed is not None
            and billed != D(correct)
        ):

            issues.append(
                f"{label}: billed {billed}, "
                f"correct {correct}"
            )

    free_allowance = D(
    VENDOR["demurrage"][
        "combined_free_days"
    ] + days["holidays"]
)
    if (
        line.billed_free_days is not None
        and line.billed_free_days
        != free_allowance
    ):

        issues.append(
            f"Free-day allowance should be "
            f"{free_allowance}"
        )

    if line.billed_rate != rate:

        issues.append(
            f"Demurrage rate "
            f"{line.billed_rate} "
            f"should be {rate}"
        )

    formula = (
        f"Origin {days['origin_days']} "
        f"+ destination "
        f"{days['destination_days']} "
        f"= {days['total_days']} days; "
        f"holidays {days['holidays']}; "
        f"free days used "
        f"{days['free_days_used']}; "
        f"{days['chargeable_days']} "
        f"x {rate} = {owed}"
    )

    return make_check(
        invoice,
        line,
        owed,
        "1.3",
        formula,
        issues,
    )


# ==================================================
# 6. STORAGE VALIDATION
# ==================================================

def check_storage(
    invoice: Invoice,
    line: Line,
) -> Check:

    if (
        line.fleet_in is None
        or line.fleet_out is None
    ):
        raise ValueError(
            "Storage timestamps missing"
        )

    days = elapsed_days(
        line.fleet_in,
        line.fleet_out,
    )

    rate = D(
        VENDOR["storage"]["daily_rate"]
    )

    owed = round_money(
        D(days) * rate
    )

    issues = []

    if line.billed_days != D(days):

        issues.append(
            f"Storage days "
            f"{line.billed_days} "
            f"should be {days}"
        )

    if line.billed_rate != rate:

        issues.append(
            f"Storage rate "
            f"{line.billed_rate} "
            f"should be {rate}"
        )

    formula = (
        f"ceil(({line.fleet_out} - "
        f"{line.fleet_in}) / 24 hours) "
        f"= {days} days; "
        f"{days} x {rate} = {owed}"
    )

    return make_check(
        invoice,
        line,
        owed,
        "1.4",
        formula,
        issues,
    )


# ==================================================
# 7. CREDIT MEMO
# ==================================================

def check_credit(
    invoice: Invoice,
    line: Line,
) -> Check:

    # Credit reconciliation requires other
    # invoices. Defer the final decision.
    return unknown_check(
        invoice,
        line,
        "Credit memo pending reference "
        "invoice reconciliation",
    )


# ==================================================
# 8. VALIDATION DISPATCHER
# ==================================================

def check_line(
    invoice: Invoice,
    line: Line,
    prices: dict[str, Decimal],
) -> Check:

    try:

        if line.kind == ChargeKind.FREIGHT:

            return check_freight(
                invoice, line
            )

        if line.kind == ChargeKind.ESCALATOR:

            return check_escalator(
                invoice, line, prices
            )

        if line.kind == ChargeKind.DEMURRAGE:

            return check_demurrage(
                invoice, line
            )

        if line.kind == ChargeKind.STORAGE:

            return check_storage(
                invoice, line
            )

        if line.kind == ChargeKind.CREDIT:

            return check_credit(
                invoice, line
            )

        return unknown_check(
            invoice,
            line,
            "Unsupported charge type",
        )

    except ValueError as error:

        return unknown_check(
            invoice,
            line,
            str(error),
        )


def check_invoice(
    invoice: Invoice,
    prices: dict[str, Decimal],
) -> list[Check]:

    return [
        check_line(
            invoice,
            line,
            prices,
        )
        for line in invoice.lines
    ]


def check_all(
    invoices: list[Invoice],
    prices: dict[str, Decimal],
) -> list[Check]:

    results = []

    for invoice in invoices:

        results.extend(
            check_invoice(
                invoice,
                prices,
            )
        )

    return results
