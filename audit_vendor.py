
from pathlib import Path
from decimal import Decimal
from collections import Counter

from src.parser import parse_invoice
from src.diesel import load_diesel_prices
from src.vendor import check_all
from src.models import Decision


prices = load_diesel_prices()

invoices = [
    parse_invoice(file)
    for file in sorted(
        Path("data/invoices").glob("*.pdf")
    )
]

checks = check_all(invoices, prices)

counts = Counter(
    check.decision.value
    for check in checks
)

total_billed = sum(
    (check.billed_amount for check in checks),
    Decimal("0.00"),
)

total_known_owed = sum(
    (
        check.owed_amount
        for check in checks
        if check.owed_amount is not None
    ),
    Decimal("0.00"),
)

total_overcharge = sum(
    (
        check.overcharge
        for check in checks
        if check.overcharge is not None
    ),
    Decimal("0.00"),
)

unknown_amount = sum(
    (
        check.billed_amount
        for check in checks
        if check.decision == Decision.UNKNOWN
    ),
    Decimal("0.00"),
)

invoice_map = {
    (invoice.number, line.line_number): line
    for invoice in invoices
    for line in invoice.lines
}

print("=" * 75)
print("PRELIMINARY VENDOR AUDIT")
print("=" * 75)

print("Invoices:", len(invoices))
print("Total lines:", len(checks))
print("Decisions:", dict(counts))

print(f"Total PDF billed: ${total_billed:,.2f}")
print(f"Known owed: ${total_known_owed:,.2f}")
print(f"Gross overcharges: ${total_overcharge:,.2f}")
print(f"Net unchecked: ${unknown_amount:,.2f}")

print("\nDISPUTED AND UNKNOWN LINES")
print("=" * 75)

for check in checks:

    if check.decision == Decision.ACCEPT:
        continue

    line = invoice_map[
        (
            check.invoice_number,
            check.line_number,
        )
    ]

    print(
        f"\n{check.invoice_number} | "
        f"Line {check.line_number} | "
        f"{line.barge} | "
        f"{line.kind.value}"
    )

    print("Decision:", check.decision.value)
    print("Billed:", check.billed_amount)
    print("Owed:", check.owed_amount)
    print("Overcharge:", check.overcharge)
    print("Clause:", check.clause)
    print("Reason:", check.reason)
    print("Formula:", check.formula)
