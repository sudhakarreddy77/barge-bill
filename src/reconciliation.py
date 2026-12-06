
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from src.models import (
    Invoice,
    Line,
    Check,
    ChargeKind,
    Decision,
)

from src.vendor import (
    check_all,
    elapsed_days,
    make_check,
)

from src.config import VENDOR
from src.diesel import round_money


D = Decimal
ZERO = D("0.00")


# ==================================================
# 1. RECONCILIATION RESULT
# ==================================================

@dataclass
class Problem:

    invoice: str
    problem: str
    action: str


@dataclass
class ReconciliationResult:

    invoices: list[Invoice] = field(
        default_factory=list
    )

    checks: list[Check] = field(
        default_factory=list
    )

    problems: list[Problem] = field(
        default_factory=list
    )


# ==================================================
# 2. NORMALIZATION
# ==================================================

def normalize_barge(value):

    return (value or "").strip().upper()


# ==================================================
# 3. DOCUMENT DEDUPLICATION
# ==================================================

def deduplicate_invoices(invoices):

    accepted = []
    problems = []

    hashes = {}
    numbers = defaultdict(list)

    for invoice in invoices:

        fingerprint = invoice.document_hash

        if fingerprint and fingerprint in hashes:

            original = hashes[fingerprint]

            problems.append(
                Problem(
                    invoice=invoice.number,
                    problem=(
                        "Identical PDF uploaded twice"
                    ),
                    action=(
                        f"Ignore {invoice.source_file}; "
                        f"already represented by "
                        f"{original.source_file}"
                    ),
                )
            )

            continue

        if fingerprint:
            hashes[fingerprint] = invoice

        numbers[invoice.number].append(invoice)

    for number, group in numbers.items():

        if len(group) > 1:

            problems.append(
                Problem(
                    invoice=number,
                    problem=(
                        "Conflicting documents with "
                        "the same invoice number"
                    ),
                    action=(
                        "Verify the authoritative "
                        "version before payment. "
                        "Excluded pending review."
                    ),
                )
            )

            continue

        accepted.append(group[0])

    return accepted, problems


# ==================================================
# 4. SERVICE IDENTITY
# ==================================================

def service_key(invoice, line):

    barge = normalize_barge(line.barge)

    if not invoice.contract or not barge:
        return None

    common = (
        invoice.contract,
        line.kind.value,
        barge,
    )

    if line.kind in (
        ChargeKind.FREIGHT,
        ChargeKind.ESCALATOR,
    ):

        details = (
            invoice.origin,
            invoice.destination,
            line.loading_date,
        )

    elif line.kind == ChargeKind.DEMURRAGE:

        details = (
            line.origin_placed,
            line.origin_released,
            line.destination_placed,
            line.destination_released,
        )

    elif line.kind == ChargeKind.STORAGE:

        details = (
            line.fleet_in,
            line.fleet_out,
        )

    else:

        return None

    if any(value is None for value in details):
        return None

    return common + details


# ==================================================
# 5. DUPLICATE SERVICE CHARGES
# ==================================================

def reconcile_duplicate_services(
    invoices,
    check_map,
    problems,
):

    groups = defaultdict(list)

    duplicates = set()

    for invoice in invoices:

        for line in invoice.lines:

            key = service_key(
                invoice,
                line,
            )

            if key is not None:

                groups[key].append(
                    (invoice, line)
                )

    for group in groups.values():

        if len(group) <= 1:
            continue

        group.sort(
            key=lambda item: (
                item[0].invoice_date,
                item[0].number,
                item[1].line_number,
            )
        )

        original_invoice, original_line = group[0]

        for invoice, line in group[1:]:

            key = (
                invoice.number,
                line.line_number,
            )

            original_reference = (
                f"{original_invoice.number}, "
                f"line {original_line.line_number}"
            )

            check_map[key] = make_check(
                invoice=invoice,
                line=line,
                owed=ZERO,
                clause="1.5",
                formula="Repeated service x 0 = 0",
                issues=[
                    f"Duplicate service already "
                    f"billed on {original_reference}"
                ],
            )

            duplicates.add(key)

            problems.append(
                Problem(
                    invoice=invoice.number,
                    problem=(
                        f"Duplicate {line.kind.value} "
                        f"for {line.barge}; original "
                        f"on {original_reference}"
                    ),
                    action=(
                        "Verify any credit memo before "
                        "requesting a refund."
                    ),
                )
            )

    return duplicates


# ==================================================
# 6. STORAGE CROSS-VALIDATION
# ==================================================

def reconcile_storage(
    invoices,
    check_map,
    duplicates,
    problems,
):

    dock_index = defaultdict(list)

    for invoice in invoices:

        for line in invoice.lines:

            key = (
                invoice.number,
                line.line_number,
            )

            if (
                line.kind == ChargeKind.DEMURRAGE
                and line.destination_placed
                and key not in duplicates
            ):

                dock_index[
                    (
                        invoice.contract,
                        normalize_barge(line.barge),
                    )
                ].append(
                    (invoice, line)
                )

    rate = D(
        VENDOR["storage"]["daily_rate"]
    )

    for invoice in invoices:

        for line in invoice.lines:

            if line.kind != ChargeKind.STORAGE:
                continue

            key = (
                invoice.number,
                line.line_number,
            )

            if key in duplicates:
                continue

            if not line.fleet_in or not line.fleet_out:
                continue

            if line.fleet_out < line.fleet_in:
                continue

            candidates = dock_index.get(
                (
                    invoice.contract,
                    normalize_barge(line.barge),
                ),
                [],
            )

            matches = [
                (other_invoice, other_line)
                for other_invoice, other_line
                in candidates
                if (
                    line.fleet_in
                    <= other_line.destination_placed
                    <= line.fleet_out
                )
            ]

            placements = {
                other_line.destination_placed
                for _, other_line in matches
            }

            if not placements:

                # Lack of corroboration is not
                # proof that the storage is wrong.
                continue

            if len(placements) > 1:

                problems.append(
                    Problem(
                        invoice=invoice.number,
                        problem=(
                            f"Multiple possible dock "
                            f"placements for "
                            f"{line.barge}"
                        ),
                        action=(
                            "Confirm the correct trip "
                            "and dock placement."
                        ),
                    )
                )

                continue

            other_invoice, other_line = matches[0]

            dock_placement = (
                other_line.destination_placed
            )

            if dock_placement == line.fleet_out:
                continue

            days = elapsed_days(
                line.fleet_in,
                dock_placement,
            )

            owed = round_money(
                D(days) * rate
            )

            reference = (
                f"{other_invoice.number}, "
                f"line {other_line.line_number}"
            )

            check_map[key] = make_check(
                invoice=invoice,
                line=line,
                owed=owed,
                clause="1.4",
                formula=(
                    f"ceil(({dock_placement} - "
                    f"{line.fleet_in}) / 24 hours)"
                    f" = {days} days; "
                    f"{days} x {rate} = {owed}"
                ),
                issues=[
                    f"Storage continued after dock "
                    f"placement recorded on "
                    f"{reference}"
                ],
            )

            problems.append(
                Problem(
                    invoice=invoice.number,
                    problem=(
                        f"Storage for {line.barge} "
                        f"overlaps dock occupancy"
                    ),
                    action=(
                        f"Verify against {reference}; "
                        f"request correction to "
                        f"${owed:,.2f}."
                    ),
                )
            )


# ==================================================
# 7. CREDIT MEMO RECONCILIATION
# ==================================================

def reconcile_credits(
    invoices,
    check_map,
    duplicates,
    problems,
):

    invoice_index = {
        invoice.number: invoice
        for invoice in invoices
    }

    for invoice in sorted(
        invoices,
        key=lambda i: (
            i.invoice_date,
            i.number,
        ),
    ):

        for credit in invoice.lines:

            if credit.kind != ChargeKind.CREDIT:
                continue

            original = invoice_index.get(
                credit.reference_invoice
            )

            credit_key = (
                invoice.number,
                credit.line_number,
            )

            if original is None:

                problems.append(
                    Problem(
                        invoice=invoice.number,
                        problem=(
                            "Credit reference invoice "
                            "not available"
                        ),
                        action=(
                            "Obtain the referenced "
                            "invoice before allocating "
                            "the credit."
                        ),
                    )
                )

                continue

            candidates = [
                line
                for line in original.lines
                if (
                    normalize_barge(line.barge)
                    == normalize_barge(credit.barge)
                    and credit.trip_release_date
                    is not None
                    and line.trip_release_date
                    == credit.trip_release_date
                    and line.kind
                    == ChargeKind.DEMURRAGE
                )
            ]

            if len(candidates) != 1:

                problems.append(
                    Problem(
                        invoice=invoice.number,
                        problem=(
                            "Credit could not be "
                            "matched unambiguously"
                        ),
                        action=(
                            "Confirm the correct "
                            "invoice charge line."
                        ),
                    )
                )

                continue

            target = candidates[0]

            target_key = (
                original.number,
                target.line_number,
            )

            target_check = check_map[target_key]

            credit_amount = -credit.billed_amount

            if credit_amount <= ZERO:

                problems.append(
                    Problem(
                        invoice=invoice.number,
                        problem=(
                            "Credit memo does not "
                            "contain a negative amount"
                        ),
                        action=(
                            "Verify the credit sign "
                            "and original document."
                        ),
                    )
                )

                continue

            if (
                target_check.outstanding_dispute
                is None
                or credit_amount
                > target_check.outstanding_dispute
            ):

                problems.append(
                    Problem(
                        invoice=invoice.number,
                        problem=(
                            "Credit exceeds or cannot "
                            "be matched to a known "
                            "outstanding overcharge"
                        ),
                        action=(
                            "Review credit allocation "
                            "manually."
                        ),
                    )
                )

                continue

            target_check.credit_received += (
                credit_amount
            )

            target_check.reason += (
                f"; Credit {invoice.number} "
                f"received: "
                f"${credit_amount:,.2f}; "
                f"remaining dispute "
                f"${target_check.outstanding_dispute:,.2f}"
            )

            # The duplicate's valid cost is
            # already zero. Do not reduce the
            # contractual cost a second time.

            check_map[credit_key] = Check(
                invoice_number=invoice.number,
                line_number=credit.line_number,
                decision=Decision.ACCEPT,
                billed_amount=credit.billed_amount,
                owed_amount=ZERO,
                reason=(
                    f"Credit correctly allocated "
                    f"to {original.number}, "
                    f"line {target.line_number}; "
                    f"already reflected in the "
                    f"corrected contractual cost"
                ),
                clause="1.5",
                formula=(
                    f"Applied credit "
                    f"${credit_amount:,.2f}"
                ),
            )

            problems.append(
                Problem(
                    invoice=invoice.number,
                    problem=(
                        f"Credit applied to "
                        f"{original.number}, "
                        f"line {target.line_number}"
                    ),
                    action=(
                        "Record credit as received; "
                        f"remaining dispute "
                        f"${target_check.outstanding_dispute:,.2f}. "
                        "Do not request the same "
                        "credit twice."
                    ),
                )
            )


# ==================================================
# 8. MASTER RECONCILIATION FUNCTION
# ==================================================

def reconcile_all(
    invoices: list[Invoice],
    prices: dict[str, Decimal],
) -> ReconciliationResult:

    clean_invoices, problems = (
        deduplicate_invoices(invoices)
    )

    checks = check_all(
        clean_invoices,
        prices,
    )

    check_map = {
        (
            check.invoice_number,
            check.line_number,
        ): check
        for check in checks
    }

    duplicates = reconcile_duplicate_services(
        clean_invoices,
        check_map,
        problems,
    )

    reconcile_storage(
        clean_invoices,
        check_map,
        duplicates,
        problems,
    )

    reconcile_credits(
        clean_invoices,
        check_map,
        duplicates,
        problems,
    )

    return ReconciliationResult(
        invoices=clean_invoices,
        checks=list(check_map.values()),
        problems=problems,
    )
