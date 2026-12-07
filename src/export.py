
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

from openpyxl.styles import (
    Alignment,
    PatternFill,
    Font,
)

from openpyxl.worksheet.datavalidation import (
    DataValidation,
)

from src.config import DATA_DIR
from src.models import Decision
from src.pipeline import AnalysisResult


TEMPLATE_PATH = (
    DATA_DIR / "results_template.xlsx"
)

MONEY_FORMAT = '#,##0.00;[Red](#,##0.00);"-"'

COLORS = {
    "Accept": "E2F0D9",
    "Dispute": "FCE4D6",
    "Unknown": "FFF2CC",
}

JOB_NAMES = {
    "3108.002": "3108.002 Sabine Pass",
    "3115.006": "3115.006 Ascension",
    "3120.001": "3120.001 Tensas",
}


# ==================================================
# 1. GENERAL HELPERS
# ==================================================

def excel_amount(value):

    if value is None:
        return None

    return float(value)


def safe_text(value):

    if value is None:
        return None

    text = str(value)

    # Prevent spreadsheet formula injection
    # from user-uploaded invoice content.

    if text.startswith(
        ("=", "+", "-", "@")
    ):
        return "'" + text

    return text


def clear_data(sheet):

    if sheet.max_row > 1:

        sheet.delete_rows(
            2,
            sheet.max_row - 1,
        )


def format_sheet(
    sheet,
    wrap_columns,
    money_columns,
):

    sheet.freeze_panes = "A2"

    sheet.auto_filter.ref = (
        sheet.dimensions
    )

    for row in sheet.iter_rows(
        min_row=2
    ):

        for cell in row:

            cell.alignment = Alignment(
                vertical="top",
                wrap_text=(
                    cell.column in wrap_columns
                ),
            )

            if cell.column in money_columns:

                cell.number_format = (
                    MONEY_FORMAT
                )


# ==================================================
# 2. INVOICE LINES WORKSHEET
# ==================================================

def write_invoice_lines(
    sheet,
    result,
):

    clear_data(sheet)

    invoice_map = {
        invoice.number: invoice
        for invoice in result.invoices
    }

    line_map = {
        (
            invoice.number,
            line.line_number,
        ): line
        for invoice in result.invoices
        for line in invoice.lines
    }

    for check in sorted(
        result.checks,
        key=lambda c: (
            c.invoice_number,
            c.line_number,
        ),
    ):

        invoice = invoice_map[
            check.invoice_number
        ]

        line = line_map[
            (
                check.invoice_number,
                check.line_number,
            )
        ]

        reasons = []

        if check.clause:

            reasons.append(
                f"Clause {check.clause}"
            )

        reasons.append(check.reason)

        if check.formula:

            reasons.append(
                f"Calculation: {check.formula}"
            )

        if check.credit_received > 0:

            reasons.append(
                f"Credit received: "
                f"${check.credit_received:,.2f}"
            )

        if (
            check.outstanding_dispute
            is not None
            and check.outstanding_dispute > 0
        ):

            reasons.append(
                f"Outstanding dispute: "
                f"${check.outstanding_dispute:,.2f}"
            )

        pages = sorted({
            evidence.page
            for evidence in line.evidence
        })

        reasons.append(
            f"Source: {invoice.source_file}; "
            f"page(s): "
            + ", ".join(map(str, pages))
        )

        sheet.append([
            safe_text(
                check.invoice_number
            ),
            check.line_number,
            safe_text(line.barge),
            excel_amount(
                check.billed_amount
            ),
            check.decision.value.capitalize(),
            excel_amount(
                check.owed_amount
            ),
            safe_text(
                " | ".join(reasons)
            ),
        ])

    # Include AP invoices whose PDF
    # is missing or cannot be verified.

    for item in sorted(
        result.accounting.unknown_invoices,
        key=lambda row: row.invoice,
    ):

        sheet.append([
            safe_text(item.invoice),
            None,
            None,
            excel_amount(item.amount),
            "Unknown",
            None,
            safe_text(
                f"{item.reason}. "
                f"Amount from {getattr(item, 'source', 'AP export')}; "
                f"contractual cost cannot "
                f"be established."
            ),
        ])

    # The original template supports only
    # Accept and Dispute. Add Unknown.

    sheet.data_validations.dataValidation.clear()

    validation = DataValidation(
        type="list",
        formula1='"Accept,Dispute,Unknown"',
        allow_blank=False,
    )

    sheet.add_data_validation(
        validation
    )

    validation.add(
        f"E2:E{max(sheet.max_row, 1000)}"
    )

    format_sheet(
        sheet,
        wrap_columns={7},
        money_columns={4, 6},
    )

    for row_number in range(
        2,
        sheet.max_row + 1,
    ):

        decision = sheet.cell(
            row=row_number,
            column=5,
        )

        color = COLORS.get(
            decision.value
        )

        if color:

            decision.fill = PatternFill(
                fill_type="solid",
                fgColor=color,
            )

        decision.font = Font(bold=True)

        reason = sheet.cell(
            row=row_number,
            column=7,
        ).value or ""

        sheet.row_dimensions[
            row_number
        ].height = min(
            120,
            max(
                30,
                15 * (len(reason) // 60 + 1),
            ),
        )


# ==================================================
# 3. CLIENT BILLING WORKSHEET
# ==================================================

def write_client_billing(
    sheet,
    result,
):

    clear_data(sheet)

    for row in sorted(
        result.clients.rows,
        key=lambda r: (
            r.job,
            r.month,
        ),
    ):

        reasons = list(row.reasons)

        if row.job == "3115.006":

            reasons.append(
                f"Eligible tons: "
                f"{row.eligible_tons:,.2f}; "
                f"cumulative tons: "
                f"{row.cumulative_tons:,.2f}"
            )

        if row.incomplete:

            reasons.append(
                "PROVISIONAL: Some required "
                "information is missing."
            )

        sheet.append([
            JOB_NAMES.get(
                row.job,
                row.job,
            ),
            row.month,
            excel_amount(row.idle_time),
            excel_amount(row.fuel),
            excel_amount(row.total),
            safe_text(
                " | ".join(reasons)
            ),
        ])

    format_sheet(
        sheet,
        wrap_columns={6},
        money_columns={3, 4, 5},
    )

    for row_number in range(
        2,
        sheet.max_row + 1,
    ):

        sheet.row_dimensions[
            row_number
        ].height = 75

        sheet.cell(
            row=row_number,
            column=5,
        ).font = Font(bold=True)


# ==================================================
# 4. PROBLEMS WORKSHEET
# ==================================================

def write_problems(
    sheet,
    result,
):

    clear_data(sheet)

    for problem in sorted(
        result.problems,
        key=lambda p: (
            p.invoice,
            p.problem,
        ),
    ):

        sheet.append([
            safe_text(problem.invoice),
            safe_text(problem.problem),
            safe_text(problem.action),
        ])

    format_sheet(
        sheet,
        wrap_columns={2, 3},
        money_columns=set(),
    )

    for row_number in range(
        2,
        sheet.max_row + 1,
    ):

        sheet.row_dimensions[
            row_number
        ].height = 60


# ==================================================
# 5. MASTER EXCEL EXPORT
# ==================================================

def export_results(
    result: AnalysisResult,
    template_path: Path = TEMPLATE_PATH,
) -> bytes:

    workbook = load_workbook(
        template_path
    )

    write_invoice_lines(
        workbook["Invoice lines"],
        result,
    )

    write_client_billing(
        workbook["Client billing"],
        result,
    )

    write_problems(
        workbook["Problems"],
        result,
    )

    output = BytesIO()

    workbook.save(output)

    return output.getvalue()


# ==================================================
# 6. OPTIONAL LOCAL FILE EXPORT
# ==================================================

def save_results(
    result: AnalysisResult,
    output_path: str | Path,
) -> Path:

    path = Path(output_path)

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_bytes(
        export_results(result)
    )

    return path
