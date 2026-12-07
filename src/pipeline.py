
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from collections import Counter

from src.config import DATA_DIR

from src.models import (
    Invoice,
    Decision,
)

from src.parser import parse_invoice

from src.diesel import resolve_diesel_prices
from src.models import ChargeKind

from src.reconciliation import (
    reconcile_all,
    ReconciliationResult,
    Problem,
)

from src.client import (
    load_notices,
    calculate_client_billing,
    ClientResult,
)

from src.accounting import (
    reconcile_ap,
    reconcile_pm,
    AccountingResult,
    PMResult,
    UnknownInvoice,
)


D = Decimal
ZERO = D("0.00")

INVOICE_DIR = DATA_DIR / "invoices"

BASE_MONTHS = [
    "2026-06",
    "2026-07",
    "2026-08",
]


# ==================================================
# 1. PIPELINE INPUT
# ==================================================

@dataclass
class PDFInput:

    filename: str
    content: bytes


# ==================================================
# 2. FINANCIAL METRICS
# ==================================================

@dataclass
class FinancialSummary:

    invoice_count: int = 0
    line_count: int = 0

    accepted_lines: int = 0
    disputed_lines: int = 0
    unknown_lines: int = 0

    pdf_billed: Decimal = ZERO
    ap_total: Decimal = ZERO

    known_owed: Decimal = ZERO
    gross_overcharges: Decimal = ZERO

    credits_received: Decimal = ZERO
    outstanding_dispute: Decimal = ZERO

    unknown_ap_amount: Decimal = ZERO
    unknown_pdf_amount: Decimal = ZERO

    underbilling: Decimal = ZERO

    client_recovery: Decimal = ZERO

    @property
    def total_billed(self):

        return (
            self.pdf_billed
            + self.unknown_ap_amount
        )

    @property
    def unknown_total(self):

        return (
            self.unknown_ap_amount
            + self.unknown_pdf_amount
        )

    @property
    def reconciliation_difference(self):

        return (
            self.total_billed
            - self.known_owed
            - self.outstanding_dispute
            - self.unknown_total
            + self.underbilling
        )


# ==================================================
# 3. COMPLETE ANALYSIS RESULT
# ==================================================

@dataclass
class AnalysisResult:

    vendor: ReconciliationResult

    clients: ClientResult

    accounting: AccountingResult

    pm: PMResult

    summary: FinancialSummary

    problems: list[Problem] = field(
        default_factory=list
    )

    failed_files: list[str] = field(
        default_factory=list
    )

    @property
    def invoices(self):

        return self.vendor.invoices

    @property
    def checks(self):

        return self.vendor.checks


# ==================================================
# 4. LOAD BASELINE PDF FILES
# ==================================================

def load_baseline_pdfs(
    directory: Path = INVOICE_DIR,
) -> list[PDFInput]:

    return [
        PDFInput(
            filename=file.name,
            content=file.read_bytes(),
        )
        for file in sorted(
            Path(directory).glob("*.pdf")
        )
    ]


# ==================================================
# 5. PARSE INPUT DOCUMENTS
# ==================================================

def parse_documents(
    documents: list[PDFInput],
) -> tuple[
    list[Invoice],
    list[Problem],
    list[str],
    list[Invoice],
]:

    invoices = []
    problems = []
    failed_files = []
    rejected = []

    for document in documents:

        try:

            invoice = parse_invoice(
                document.content,
                source_file=document.filename,
            )

            # Do not accept incomplete invoices
            # as financially verified.

            if invoice.warnings:

                for warning in invoice.warnings:

                    problems.append(
                        Problem(
                            invoice=invoice.number,
                            problem=warning,
                            action=(
                                "Review original PDF "
                                "before accepting "
                                "financial results."
                            ),
                        )
                    )

                failed_files.append(
                    document.filename
                )

                rejected.append(invoice)

                continue

            invoices.append(invoice)

        except Exception as error:

            failed_files.append(
                document.filename
            )

            problems.append(
                Problem(
                    invoice=document.filename,
                    problem=(
                        f"PDF processing failed: "
                        f"{error}"
                    ),
                    action=(
                        "Inspect the original PDF "
                        "or upload a clearer copy."
                    ),
                )
            )

    return (
        invoices,
        problems,
        failed_files,
        rejected,
    )


# ==================================================
# 6. AGGREGATE FINANCIAL RESULTS
# ==================================================

def build_summary(
    vendor,
    clients,
    accounting,
):

    checks = vendor.checks
      # Separate AP-backed unknown invoices from
    # rejected PDFs with readable printed totals.

    unknown_ap_amount = sum(
        (
            item.amount
            for item in accounting.unknown_invoices
            if item.source == "AP export"
        ),
        ZERO,
    )

    rejected_pdf_amount = sum(
        (
            item.amount
            for item in accounting.unknown_invoices
            if item.source != "AP export"
        ),
        ZERO,
    )


    counts = Counter(
        check.decision
        for check in checks
    )

    summary = FinancialSummary(

        invoice_count=len(
            vendor.invoices
        ),

        line_count=len(checks),

        accepted_lines=counts[
            Decision.ACCEPT
        ],

        disputed_lines=counts[
            Decision.DISPUTE
        ],

        unknown_lines=counts[
            Decision.UNKNOWN
        ],

        pdf_billed=sum(
            (
                c.billed_amount
                for c in checks
            ),
            ZERO,
        ) + rejected_pdf_amount,
        ap_total=accounting.ap_total,

        known_owed=sum(
            (
                c.owed_amount
                for c in checks
                if c.owed_amount is not None
            ),
            ZERO,
        ),

        gross_overcharges=sum(
            (
                c.overcharge or ZERO
                for c in checks
            ),
            ZERO,
        ),

        credits_received=sum(
            (
                c.credit_received
                for c in checks
            ),
            ZERO,
        ),

        outstanding_dispute=sum(
            (
                c.outstanding_dispute or ZERO
                for c in checks
            ),
            ZERO,
        ),

        unknown_ap_amount=unknown_ap_amount,
    

        unknown_pdf_amount=sum(
            (
                c.billed_amount
                for c in checks
                if c.decision
                == Decision.UNKNOWN
            ),
            ZERO,
        ) + rejected_pdf_amount,

        underbilling=sum(
            (
                max(
                    ZERO,
                    c.owed_amount
                    - c.billed_amount,
                )
                for c in checks
                if (
                    c.owed_amount is not None
                    and c.billed_amount >= ZERO
                )
            ),
            ZERO,
        ),

        client_recovery=sum(
            (
                row.total
                for row in clients.rows
            ),
            ZERO,
        ),
    )

    return summary


# ==================================================
# 7. COMBINE PROBLEMS
# ==================================================

def collect_problems(*groups):

    results = []
    seen = set()

    for group in groups:

        for problem in group:

            identity = (
                problem.invoice,
                problem.problem,
                problem.action,
            )

            if identity in seen:
                continue

            seen.add(identity)

            results.append(problem)

    return results


# ==================================================
# 8. INCLUDE LINE-LEVEL PROBLEMS
# ==================================================

def line_problems(vendor):

    results = []

    for check in vendor.checks:

        if check.decision == Decision.UNKNOWN:

            results.append(
                Problem(
                    invoice=check.invoice_number,
                    problem=(
                        f"Line {check.line_number}: "
                        f"{check.reason}"
                    ),
                    action=(
                        "Obtain the missing evidence "
                        "before authorizing payment."
                    ),
                )
            )

        elif check.decision == Decision.DISPUTE:

            amount = check.outstanding_dispute

            if amount is not None and amount > ZERO:

                action = (
                    f"Dispute ${amount:,.2f}; "
                    f"refer to Clause "
                    f"{check.clause}."
                )

            elif check.credit_received > ZERO:

                action = (
                    "Credit already received; "
                    "do not request it twice."
                )

            else:

                action = (
                    "Review contractual "
                    "billing discrepancy."
                )

            results.append(
                Problem(
                    invoice=check.invoice_number,
                    problem=(
                        f"Line {check.line_number}: "
                        f"{check.reason}"
                    ),
                    action=action,
                )
            )

    return results


# ==================================================
# 9. MASTER PIPELINE
# ==================================================


def run_pipeline(
    documents: list[PDFInput] | None = None,
    include_baseline: bool = True,
    requested_months=None,
) -> AnalysisResult:

    inputs = []

    if include_baseline:
        inputs.extend(load_baseline_pdfs())

    inputs.extend(documents or [])

    invoices, parsing_problems, failed_files, rejected= (
        parse_documents(inputs)
    )

    
    required_months = set()

    for invoice in invoices:

        for line in invoice.lines:

            if (
                line.kind == ChargeKind.ESCALATOR
                and line.loading_date is not None
            ):

                required_months.add(
                    line.loading_date.strftime(
                        "%Y-%m"
                    )
                )

            if (
                invoice.contract == "51219"
                and line.kind == ChargeKind.FREIGHT
            ):

                required_months.add(
                    invoice.invoice_date.strftime(
                        "%Y-%m"
                    )
                )

    prices, diesel_warnings = (
        resolve_diesel_prices(
            required_months
        )
    )

    for warning in diesel_warnings:

        parsing_problems.append(
            Problem(
                invoice="EIA diesel index",
                problem=warning,
                action=(
                    "Obtain the official monthly "
                    "EIA diesel price before "
                    "finalizing fuel charges."
                ),
            )
        )


    notices = load_notices()

    vendor = reconcile_all(
        invoices,
        prices,
    )

    months = (
        requested_months
        if requested_months is not None
        else BASE_MONTHS
        if include_baseline
        else []
    )

    clients = calculate_client_billing(
        vendor,
        prices,
        notices,
        requested_months=months,
    )

    # Historical accounting reconciliation
    # is enabled only in baseline mode.

    if include_baseline:

        accounting = reconcile_ap(
            vendor.invoices
        )

        pm = reconcile_pm(
            vendor,
            clients,
        )

    else:

        accounting = AccountingResult()
        pm = PMResult()
    
    # ==================================================
    # PRESERVE UNVERIFIED INVOICE EXPOSURE
    # ==================================================

    known_numbers = (
        {
            invoice.number
            for invoice in vendor.invoices
        }
        |
        {
            record.invoice
            for record in accounting.records
        }
        |
        {
            item.invoice
            for item in accounting.unknown_invoices
        }
    )

    for invoice in rejected:

        # Do not double count invoices already
        # represented by valid PDFs or AP records.

        if invoice.number in known_numbers:
            continue

        # Never invent an amount for a document
        # whose printed total cannot be read.

        if invoice.printed_total is None:

            parsing_problems.append(
                Problem(
                    invoice=invoice.number,
                    problem=(
                        "Rejected PDF has an "
                        "unreadable printed total."
                    ),
                    action=(
                        "Manually verify the invoice "
                        "amount. Financial exposure "
                        "may be incomplete."
                    ),
                )
            )

            continue

        accounting.unknown_invoices.append(
            UnknownInvoice(
                invoice=invoice.number,
                month=invoice.invoice_date.strftime(
                    "%Y-%m"
                ),
                amount=invoice.printed_total,
                reason=(
                    "PDF failed validation: "
                    + "; ".join(invoice.warnings)
                ),
                source=(
                    f"PDF {invoice.source_file}"
                ),
            )
        )

        known_numbers.add(
            invoice.number
        )


    summary = build_summary(
        vendor,
        clients,
        accounting,
    )

    problems = collect_problems(
        parsing_problems,
        vendor.problems,
        line_problems(vendor),
        clients.problems,
        accounting.problems,
        pm.problems,
    )

    if summary.reconciliation_difference != ZERO:

        problems.append(
            Problem(
                invoice="Financial reconciliation",
                problem=(
                    "Unexplained reconciliation "
                    "difference: "
                    f"${summary.reconciliation_difference:,.2f}"
                ),
                action=(
                    "Review unknown amounts, "
                    "underbilling and credits."
                ),
            )
        )

    return AnalysisResult(
        vendor=vendor,
        clients=clients,
        accounting=accounting,
        pm=pm,
        summary=summary,
        problems=problems,
        failed_files=failed_files,
    )
