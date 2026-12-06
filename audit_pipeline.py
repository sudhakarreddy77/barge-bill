
from src.pipeline import run_pipeline

result = run_pipeline()

s = result.summary

print("=" * 70)
print("BARGE BILL - INTEGRATED ANALYSIS")
print("=" * 70)

print("Invoices:", s.invoice_count)
print("Charge lines:", s.line_count)
print("Accepted:", s.accepted_lines)
print("Disputed:", s.disputed_lines)
print("Unknown lines:", s.unknown_lines)

print(f"\nPDF billed: ${s.pdf_billed:,.2f}")
print(f"AP total: ${s.ap_total:,.2f}")
print(f"Total exposure: ${s.total_billed:,.2f}")

print(f"\nKnown owed: ${s.known_owed:,.2f}")
print(f"Gross overcharges: ${s.gross_overcharges:,.2f}")
print(f"Credits received: ${s.credits_received:,.2f}")
print(f"Outstanding dispute: ${s.outstanding_dispute:,.2f}")
print(f"Unknown amount: ${s.unknown_total:,.2f}")

print(f"\nClient recovery: ${s.client_recovery:,.2f}")

print(
    f"Financial reconciliation difference: "
    f"${s.reconciliation_difference:,.2f}"
)

print("\nProblems:", len(result.problems))
print("Failed files:", result.failed_files)
