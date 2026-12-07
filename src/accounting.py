
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import pandas as pd

from src.config import DATA_DIR
from src.diesel import round_money
from src.reconciliation import Problem
from src.models import ChargeKind


D = Decimal
ZERO = D("0.00")


AP_PATH = DATA_DIR / "ap_export.xlsx"

PM_PATH = DATA_DIR / "pm_tracker_sabine.xlsx"


# ==================================================
# 1. RESULT MODELS
# ==================================================

@dataclass
class APRecord:

    invoice: str
    month: str
    billed_amount: Decimal
    gross_allocations: Decimal

    companies: list[str] = field(
        default_factory=list
    )

    jobs: list[str] = field(
        default_factory=list
    )

    attachments: list[str] = field(
        default_factory=list
    )


@dataclass
class UnknownInvoice:

    invoice: str
    month: str
    amount: Decimal
    reason: str
    source: str = "AP export"


@dataclass
class AccountingResult:

    records: list[APRecord] = field(
        default_factory=list
    )

    unknown_invoices: list[UnknownInvoice] = field(
        default_factory=list
    )

    problems: list[Problem] = field(
        default_factory=list
    )

    @property
    def unknown_total(self):

        return sum(
            (
                item.amount
                for item in self.unknown_invoices
            ),
            ZERO,
        )

    @property
    def ap_total(self):

        return sum(
            (
                item.billed_amount
                for item in self.records
            ),
            ZERO,
        )


@dataclass
class PMComparison:

    month: str

    pm_idle: Decimal
    pm_fuel: Decimal
    pm_total: Decimal

    correct_idle: Decimal
    correct_fuel: Decimal
    correct_total: Decimal

    @property
    def difference(self):

        return round_money(
            self.correct_total - self.pm_total
        )


@dataclass
class PMResult:

    comparisons: list[PMComparison] = field(
        default_factory=list
    )

    problems: list[Problem] = field(
        default_factory=list
    )


# ==================================================
# 2. NORMALIZATION
# ==================================================

def clean(value):

    if pd.isna(value):
        return ""

    value = str(value).strip()

    if value.upper() in (
        "",
        "NULL",
        "NAN",
        "NONE",
    ):
        return ""

    return value


def money(value):

    return round_money(
        D(str(value))
    )


def unique_values(values):

    return sorted({
        clean(value)
        for value in values
        if clean(value)
    })


# ==================================================
# 3. LOAD ACCOUNTING EXPORT
# ==================================================

def load_ap(
    path: Path = AP_PATH,
):

    lines = pd.read_excel(
        path,
        sheet_name="AP Lines",
        header=1,
        dtype=str,
        keep_default_na=False,
    )

    attachments = pd.read_excel(
        path,
        sheet_name="Attachment Map",
        dtype=str,
        keep_default_na=False,
    )

    attachment_map = defaultdict(set)

    for _, row in attachments.iterrows():

        attachment_id = clean(
            row["UniqueAttchID"]
        )

        filename = clean(
            row["FileName"]
        )

        if attachment_id and filename:

            attachment_map[
                attachment_id
            ].add(filename)

    records = []
    problems = []

    for number, group in lines.groupby(
        "APRef",
        sort=False,
    ):

        number = clean(number)

        if not number:
            continue

        totals = {
            money(value)
            for value in group["InvTotal"]
        }

        if len(totals) != 1:

            problems.append(
                Problem(
                    invoice=number,
                    problem=(
                        "Conflicting AP invoice totals"
                    ),
                    action=(
                        "Confirm the correct invoice "
                        "header amount."
                    ),
                )
            )

            # Do not invent an authoritative total.
            continue

        invoice_total = next(
            iter(totals)
        )

        dates = unique_values(
            group["InvDate"]
        )

        if len(dates) != 1:

            problems.append(
                Problem(
                    invoice=number,
                    problem=(
                        "Conflicting AP invoice dates"
                    ),
                    action=(
                        "Verify the invoice date "
                        "before monthly reporting."
                    ),
                )
            )

            continue

        month = pd.Timestamp(
            dates[0]
        ).strftime("%Y-%m")

        gross = sum(
            (
                money(value)
                for value in group["GrossAmt"]
            ),
            ZERO,
        )

        filenames = set()

        for attachment_id in unique_values(
            group["UniqueAttchID"]
        ):

            filenames.update(
                attachment_map.get(
                    attachment_id,
                    set(),
                )
            )

        records.append(
            APRecord(
                invoice=number,
                month=month,
                billed_amount=invoice_total,
                gross_allocations=gross,
                companies=unique_values(
                    group["APCo"]
                ),
                jobs=unique_values(
                    group["Job"]
                ),
                attachments=sorted(
                    filenames
                ),
            )
        )

    return records, problems


# ==================================================
# 4. AP VS PDF RECONCILIATION
# ==================================================

def reconcile_ap(
    invoices,
    path: Path = AP_PATH,
):

    records, problems = load_ap(path)

    invoice_index = {
        invoice.number: invoice
        for invoice in invoices
    }

    file_index = {
        invoice.source_file: invoice
        for invoice in invoices
    }

    unknown = []

    for record in records:

        # AP header totals repeat across
        # allocation rows. Count each
        # invoice number only once.

        if len(record.companies) > 1:

            problems.append(
                Problem(
                    invoice=record.invoice,
                    problem=(
                        "Invoice appears under "
                        "multiple AP companies: "
                        + ", ".join(
                            record.companies
                        )
                    ),
                    action=(
                        "Verify duplicate posting; "
                        "count the vendor invoice "
                        "only once."
                    ),
                )
            )

        if (
            record.gross_allocations
            != record.billed_amount
        ):

            problems.append(
                Problem(
                    invoice=record.invoice,
                    problem=(
                        f"AP allocations "
                        f"{record.gross_allocations} "
                        f"do not equal invoice total "
                        f"{record.billed_amount}"
                    ),
                    action=(
                        "Review duplicate entries "
                        "and accounting allocations."
                    ),
                )
            )

        # Verify mapped PDF identities.

        wrong_attachments = []

        for filename in record.attachments:

            mapped = file_index.get(
                filename
            )

            if (
                mapped is not None
                and mapped.number
                != record.invoice
            ):

                wrong_attachments.append(
                    f"{filename} belongs to "
                    f"{mapped.number}"
                )

        if wrong_attachments:

            problems.append(
                Problem(
                    invoice=record.invoice,
                    problem=(
                        "Incorrect attachment: "
                        + "; ".join(
                            wrong_attachments
                        )
                    ),
                    action=(
                        "Correct the attachment "
                        "mapping in AP."
                    ),
                )
            )

        invoice = invoice_index.get(
            record.invoice
        )

        if invoice is None:

            if wrong_attachments:

                reason = (
                    "Attached PDF belongs to "
                    "a different invoice"
                )

            elif record.attachments:

                reason = (
                    "Mapped PDF unavailable "
                    "or unreadable"
                )

            else:

                reason = "No PDF attachment"

            unknown.append(
                UnknownInvoice(
                    invoice=record.invoice,
                    month=record.month,
                    amount=record.billed_amount,
                    reason=reason,
                )
            )

            problems.append(
                Problem(
                    invoice=record.invoice,
                    problem=(
                        f"{reason}; "
                        f"${record.billed_amount:,.2f} "
                        f"cannot be checked"
                    ),
                    action=(
                        "Obtain the invoice's own "
                        "PDF. Do not bill this "
                        "amount to a client."
                    ),
                )
            )

            continue

        # Compare AP total with printed PDF total.

        if (
            invoice.printed_total is not None
            and invoice.printed_total
            != record.billed_amount
        ):

            difference = (
                invoice.printed_total
                - record.billed_amount
            )

            problems.append(
                Problem(
                    invoice=record.invoice,
                    problem=(
                        f"AP amount "
                        f"{record.billed_amount}; "
                        f"PDF amount "
                        f"{invoice.printed_total}; "
                        f"PDF minus AP "
                        f"{difference}"
                    ),
                    action=(
                        "Reconcile AP posting to "
                        "the original vendor PDF."
                    ),
                )
            )

        pdf_month = (
            invoice.invoice_date.strftime(
                "%Y-%m"
            )
        )

        if pdf_month != record.month:

            problems.append(
                Problem(
                    invoice=record.invoice,
                    problem=(
                        "AP month differs from "
                        "PDF invoice month"
                    ),
                    action=(
                        "Use the PDF invoice date "
                        "for reporting and "
                        "review AP posting."
                    ),
                )
            )

        if not record.jobs:

            problems.append(
                Problem(
                    invoice=record.invoice,
                    problem="AP job is missing",
                    action=(
                        f"Assign job {invoice.job} "
                        f"using contract "
                        f"{invoice.contract}."
                        if invoice.job
                        else "Verify job manually."
                    ),
                )
            )

        elif (
            invoice.job
            and set(record.jobs)
            != {invoice.job}
        ):

            problems.append(
                Problem(
                    invoice=record.invoice,
                    problem=(
                        f"AP jobs {record.jobs} "
                        f"differ from contract job "
                        f"{invoice.job}"
                    ),
                    action=(
                        "Verify and correct "
                        "accounting job allocation."
                    ),
                )
            )

    # New invoice uploads may not yet
    # exist in the original AP export.

    ap_numbers = {
        record.invoice
        for record in records
    }

    for invoice in invoices:

        if invoice.number not in ap_numbers:

            problems.append(
                Problem(
                    invoice=invoice.number,
                    problem=(
                        "PDF not found in current "
                        "AP export"
                    ),
                    action=(
                        "Validate the invoice "
                        "and review AP posting."
                    ),
                )
            )

    return AccountingResult(
        records=records,
        unknown_invoices=unknown,
        problems=problems,
    )


# ==================================================
# 5. PM TRACKER RECONCILIATION
# ==================================================

def reconcile_pm(
    reconciled,
    client_result,
    path: Path = PM_PATH,
):

    summary = pd.read_excel(
        path,
        sheet_name="Summary",
        header=1,
    )

    months = {
        "Jun": "2026-06",
        "Jul": "2026-07",
        "Aug": "2026-08",
    }

    client_rows = {
        row.month: row
        for row in client_result.rows
        if row.job == "3108.002"
    }

    invoice_index = {
        invoice.number: invoice
        for invoice in reconciled.invoices
    }

    comparisons = []
    problems = []

    for _, row in summary.iterrows():

        label = clean(
            row["Month"]
        )

        if label not in months:
            continue

        month = months[label]

        correct = client_rows.get(
            month
        )

        if correct is None:
            continue

        comparisons.append(
            PMComparison(
                month=month,
                pm_idle=money(
                    row["Demurrage"]
                ),
                pm_fuel=money(
                    row["Fuel Surcharge"]
                ),
                pm_total=money(
                    row["Total"]
                ),
                correct_idle=correct.idle_time,
                correct_fuel=correct.fuel,
                correct_total=correct.total,
            )
        )

    # Inspect individual PM invoice entries.

    for sheet, month in months.items():

        raw = pd.read_excel(
            path,
            sheet_name=sheet,
            header=None,
            dtype=str,
            keep_default_na=False,
        )

        category = None
        recorded = set()

        for _, row in raw.iterrows():

            first = clean(row.iloc[0])

            if first == "DEMURRAGE CHARGES":

                category = "idle_time"
                continue

            if first == "FUEL SURCHARGE CHARGES":

                category = "fuel"
                continue

            number = clean(row.iloc[1])

            if not number.startswith(
                ("FR", "DA", "DS", "CM")
            ):
                continue

            if "-" not in number:
                continue

            recorded.add(
                (number, category)
            )

            invoice = invoice_index.get(
                number
            )

            if invoice is None:

                problems.append(
                    Problem(
                        invoice=number,
                        problem=(
                            "PM tracker includes "
                            "invoice without its "
                            "own PDF"
                        ),
                        action=(
                            "Exclude from client "
                            "billing until verified."
                        ),
                    )
                )

                continue

            if invoice.job != "3108.002":

                problems.append(
                    Problem(
                        invoice=number,
                        problem=(
                            "PM Sabine tracker "
                            "includes another job: "
                            f"{invoice.job}"
                        ),
                        action=(
                            "Move to the correct "
                            "project tracker."
                        ),
                    )
                )

            if (
                invoice.invoice_type
                == "Storage"
                and category == "idle_time"
            ):

                problems.append(
                    Problem(
                        invoice=number,
                        problem=(
                            "Storage classified as "
                            "demurrage in PM log"
                        ),
                        action=(
                            "Correct charge category; "
                            "both remain idle time "
                            "under Clause 2.1."
                        ),
                    )
                )

            pm_amount = money(
                row.iloc[2]
            )

            if category == "fuel":

                pdf_amount = sum(
                    (
                        line.billed_amount
                        for line in invoice.lines
                        if line.kind
                        == ChargeKind.ESCALATOR
                    ),
                    ZERO,
                )

            else:

                pdf_amount = sum(
                    (
                        line.billed_amount
                        for line in invoice.lines
                        if line.kind in (
                            ChargeKind.DEMURRAGE,
                            ChargeKind.STORAGE,
                            ChargeKind.CREDIT,
                        )
                    ),
                    ZERO,
                )

            if pm_amount != pdf_amount:

                problems.append(
                    Problem(
                        invoice=number,
                        problem=(
                            f"PM amount {pm_amount} "
                            f"differs from PDF "
                            f"charge amount "
                            f"{pdf_amount}"
                        ),
                        action=(
                            "Reconcile PM log "
                            "against invoice lines."
                        ),
                    )
                )

        # Detect invoices omitted from PM log.

        for invoice in reconciled.invoices:

            if invoice.job != "3108.002":
                continue

            if (
                invoice.invoice_date.strftime(
                    "%Y-%m"
                ) != month
            ):
                continue

            categories = set()

            for line in invoice.lines:

                if line.kind == ChargeKind.ESCALATOR:

                    categories.add("fuel")

                elif line.kind in (
                    ChargeKind.DEMURRAGE,
                    ChargeKind.STORAGE,
                    ChargeKind.CREDIT,
                ):

                    categories.add("idle_time")

            for expected in categories:

                if (
                    invoice.number,
                    expected,
                ) not in recorded:

                    problems.append(
                        Problem(
                            invoice=invoice.number,
                            problem=(
                                f"Missing {expected} "
                                f"entry in Sabine "
                                f"PM tracker"
                            ),
                            action=(
                                "Update PM tracker "
                                "from validated PDFs."
                            ),
                        )
                    )

    return PMResult(
        comparisons=comparisons,
        problems=problems,
    )
