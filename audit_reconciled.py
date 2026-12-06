
from pathlib import Path
from collections import Counter
from decimal import Decimal

from src.parser import parse_invoice
from src.diesel import load_diesel_prices
from src.reconciliation import reconcile_all


D = Decimal

invoices = [
    parse_invoice(file)
    for file in sorted(
        Path("data/invoices").glob("*.pdf")
    )
]

result = reconcile_all(
    invoices,
    load_diesel_prices(),
)

checks = result.checks

gross_overcharge = sum(
    (
        c.overcharge or D("0")
        for c in checks
    ),
    D("0"),
)

credits = sum(
    (c.credit_received for c in checks),
    D("0"),
)

outstanding = sum(
    (
        c.outstanding_dispute or D("0")
        for c in checks
    ),
    D("0"),
)

billed = sum(
    (c.billed_amount for c in checks),
    D("0"),
)

owed = sum(
    (
        c.owed_amount
        for c in checks
        if c.owed_amount is not None
    ),
    D("0"),
)

print("=" * 70)
print("RECONCILED VENDOR AUDIT")
print("=" * 70)

print("Invoices:", len(result.invoices))
print("Lines:", len(checks))

print(
    "Decisions:",
    dict(
        Counter(
            c.decision.value
            for c in checks
        )
    ),
)

print(f"Net billed: ${billed:,.2f}")
print(f"Known contractual owed: ${owed:,.2f}")
print(f"Gross overcharges: ${gross_overcharge:,.2f}")
print(f"Credits received: ${credits:,.2f}")
print(f"Outstanding dispute: ${outstanding:,.2f}")

print("\nDISPUTE DETAILS")

for check in checks:

    if check.decision.value == "accept":
        continue

    print(
        f"\n{check.invoice_number} | "
        f"Line {check.line_number}"
    )

    print("Billed:", check.billed_amount)
    print("Owed:", check.owed_amount)
    print("Credit:", check.credit_received)
    print(
        "Outstanding:",
        check.outstanding_dispute,
    )
    print("Reason:", check.reason)

print("\nRECONCILIATION PROBLEMS")

for problem in result.problems:

    print(
        f"\n{problem.invoice}: "
        f"{problem.problem}"
    )

    print("Action:", problem.action)
