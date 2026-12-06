
from pathlib import Path

from src.parser import parse_invoice
from src.diesel import load_diesel_prices
from src.reconciliation import reconcile_all
from src.client import (
    load_notices,
    calculate_client_billing,
)

prices = load_diesel_prices()
notices = load_notices()

invoices = [
    parse_invoice(file)
    for file in sorted(
        Path("data/invoices").glob("*.pdf")
    )
]

reconciled = reconcile_all(invoices, prices)

result = calculate_client_billing(
    reconciled,
    prices,
    notices,
    requested_months=[
        "2026-06",
        "2026-07",
        "2026-08",
    ],
)

print("=" * 80)
print("CLIENT BILLING AUDIT")
print("=" * 80)

for row in result.rows:
    print(
        row.job,
        row.month,
        "Idle:", row.idle_time,
        "Fuel:", row.fuel,
        "Total:", row.total,
    )

print("\nTOTAL CLIENT RECOVERY:")
print(sum(row.total for row in result.rows))

print("\nASCENSION TONNAGE CAP")

for row in result.rows:
    if row.job == "3115.006":
        print(
            row.month,
            "Eligible tons:", row.eligible_tons,
            "Cumulative:", row.cumulative_tons,
            "Fuel:", row.fuel,
        )

print("\nASCENSION IDLE TIME DETAILS")

for row in result.rows:
    if row.job == "3115.006":
        for detail in row.details:
            if detail.category == "idle_time":
                print(
                    detail.invoice,
                    detail.barge,
                    detail.amount,
                    detail.reason,
                )

print("\nCLIENT BILLING PROBLEMS")

for problem in result.problems:
    print(problem.invoice)
    print(problem.problem)
    print(problem.action)

print("\nINCOMPLETE BILLING ROWS")

for row in result.rows:
    if row.incomplete:
        print(row.job, row.month, row.reasons)
