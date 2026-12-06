
from collections import defaultdict
from pathlib import Path

from src.parser import parse_invoice
from src.models import ChargeKind


invoices = [
    parse_invoice(file)
    for file in sorted(
        Path("data/invoices").glob("*.pdf")
    )
]


# ==================================================
# 1. GENERATE SERVICE IDENTITIES
# ==================================================

def service_key(invoice, line):

    barge = (line.barge or "").upper()

    common = (
        invoice.contract,
        line.kind.value,
        barge,
    )

    if line.kind in (
        ChargeKind.FREIGHT,
        ChargeKind.ESCALATOR,
    ):

        return common + (
            invoice.origin,
            invoice.destination,
            line.loading_date,
        )

    if line.kind == ChargeKind.DEMURRAGE:

        return common + (
            line.origin_placed,
            line.origin_released,
            line.destination_placed,
            line.destination_released,
        )

    if line.kind == ChargeKind.STORAGE:

        return common + (
            line.fleet_in,
            line.fleet_out,
        )

    return None


# ==================================================
# 2. GROUP INVOICES AND CHARGE LINES
# ==================================================

hash_groups = defaultdict(list)

invoice_groups = defaultdict(list)

service_groups = defaultdict(list)

for invoice in invoices:

    hash_groups[
        invoice.document_hash
    ].append(invoice)

    invoice_groups[
        invoice.number
    ].append(invoice)

    for line in invoice.lines:

        key = service_key(invoice, line)

        if key is not None:

            service_groups[key].append(
                (invoice, line)
            )


# ==================================================
# 3. IDENTICAL PDF FILES
# ==================================================

print("\nIDENTICAL PDF FILES")
print("=" * 70)

found = False

for key, group in hash_groups.items():

    if len(group) > 1:

        found = True

        print(
            [(i.number, i.source_file)
             for i in group]
        )

if not found:
    print("None found")


# ==================================================
# 4. DUPLICATE INVOICE NUMBERS
# ==================================================

print("\nDUPLICATE INVOICE NUMBERS")
print("=" * 70)

found = False

for key, group in invoice_groups.items():

    if len(group) > 1:

        found = True

        print(
            key,
            [i.source_file for i in group]
        )

if not found:
    print("None found")


# ==================================================
# 5. DUPLICATE CHARGE LINES
# ==================================================

print("\nDUPLICATE SERVICE CHARGES")
print("=" * 70)

found = False

for key, group in service_groups.items():

    if len(group) <= 1:
        continue

    found = True

    print("\nService:", key)

    for invoice, line in group:

        print(
            invoice.number,
            invoice.invoice_date,
            "Line:", line.line_number,
            "Billed:", line.billed_amount,
        )

if not found:
    print("None found")


# ==================================================
# 6. CREDIT MEMO REFERENCES
# ==================================================

print("\nCREDIT MEMO RECONCILIATION")
print("=" * 70)

for invoice in invoices:

    for credit in invoice.lines:

        if credit.kind != ChargeKind.CREDIT:
            continue

        print("\nCredit invoice:", invoice.number)

        print("Reference:", credit.reference_invoice)
        print("Barge:", credit.barge)
        print("Release date:", credit.trip_release_date)
        print("Credit amount:", credit.billed_amount)

        originals = invoice_groups.get(
            credit.reference_invoice,
            [],
        )

        for original in originals:

            for line in original.lines:

                if (
                    (line.barge or "").upper()
                    != (credit.barge or "").upper()
                ):
                    continue

                print(
                    "Candidate:",
                    original.number,
                    "Line:", line.line_number,
                    "Release:", line.trip_release_date,
                    "Billed:", line.billed_amount,
                    "Net days:", line.billed_net_days,
                )


# ==================================================
# 7. STORAGE VS DESTINATION PLACEMENT
# ==================================================

print("\nSTORAGE CROSS-CHECK")
print("=" * 70)

demurrage = [
    (invoice, line)
    for invoice in invoices
    for line in invoice.lines
    if line.kind == ChargeKind.DEMURRAGE
]

storage = [
    (invoice, line)
    for invoice in invoices
    for line in invoice.lines
    if line.kind == ChargeKind.STORAGE
]

for invoice, line in storage:

    print(
        "\nStorage:",
        invoice.number,
        "Line:", line.line_number,
        "Barge:", line.barge,
        "Fleet in:", line.fleet_in,
        "Fleet out:", line.fleet_out,
    )

    candidates = [
        (other_invoice, other_line)
        for other_invoice, other_line in demurrage
        if (
            other_invoice.contract == invoice.contract
            and
            (other_line.barge or "").upper()
            == (line.barge or "").upper()
        )
    ]

    if not candidates:

        print("No matching demurrage barge")

        continue

    for other_invoice, other_line in candidates:

        print(
            "Candidate:",
            other_invoice.number,
            "Line:", other_line.line_number,
            "Dock placement:",
            other_line.destination_placed,
        )


# ==================================================
# 8. FREIGHT ORIGIN AND CONTRACT CHECK
# ==================================================

print("\nFREIGHT ROUTES BY CONTRACT")
print("=" * 70)

routes = defaultdict(set)

for invoice in invoices:

    if invoice.invoice_type == "Freight":

        routes[invoice.contract].add(
            (invoice.origin, invoice.destination)
        )

for contract, values in sorted(routes.items()):

    print(contract, sorted(values))
