
from pathlib import Path

from src.parser import parse_invoice
from src.diesel import load_diesel_prices
from src.reconciliation import reconcile_all

from src.client import (
    load_notices,
    calculate_client_billing,
)

from src.accounting import (
    reconcile_ap,
    reconcile_pm,
)


invoices = [
    parse_invoice(file)
    for file in sorted(
        Path("data/invoices").glob("*.pdf")
    )
]

prices = load_diesel_prices()

reconciled = reconcile_all(
    invoices,
    prices,
)

clients = calculate_client_billing(
    reconciled,
    prices,
    load_notices(),
)

accounting = reconcile_ap(
    reconciled.invoices
)

pm = reconcile_pm(
    reconciled,
    clients,
)


print("=" * 70)
print("ACCOUNTING RECONCILIATION")
print("=" * 70)

print(
    "Unique AP invoices:",
    len(accounting.records),
)

print(
    f"AP unique total: "
    f"${accounting.ap_total:,.2f}"
)

print(
    f"Unknown total: "
    f"${accounting.unknown_total:,.2f}"
)

print("\nUNKNOWN INVOICES")

for row in accounting.unknown_invoices:

    print(
        row.invoice,
        row.month,
        row.amount,
        row.reason,
    )


print("\nAP PROBLEMS")

for problem in accounting.problems:

    print(
        problem.invoice,
        "|",
        problem.problem,
    )

    print(
        "Action:",
        problem.action,
    )


print("\nPM MONTHLY COMPARISON")

for row in pm.comparisons:

    print(
        row.month,
        "PM:", row.pm_total,
        "Correct:", row.correct_total,
        "Difference:", row.difference,
    )


print("\nPM PROBLEMS")

for problem in pm.problems:

    print(
        problem.invoice,
        "|",
        problem.problem,
    )

    print(
        "Action:",
        problem.action,
    )
