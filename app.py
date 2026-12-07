
from decimal import Decimal

import pandas as pd
import plotly.express as px
import pymupdf
import streamlit as st

from src.pipeline import (
    PDFInput,
    run_pipeline,
    load_baseline_pdfs,
)

from src.export import export_results
from src.extractor import document_hash


# ==================================================
# 1. PAGE CONFIGURATION
# ==================================================

st.set_page_config(
    page_title="The Barge Bill",
    page_icon="🚢",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .block-container {
        padding-top: 2rem;
        padding-bottom: 2rem;
        max-width: 1500px;
    }

    [data-testid="stMetric"] {
        border: 1px solid #94a3b833;
        border-radius: 10px;
        padding: 16px;
    }

    [data-testid="stMetricValue"] {
        font-size: 1.65rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# ==================================================
# 2. HELPERS
# ==================================================

def usd(value):

    if value is None:
        return "Unverified"

    if value < 0:
        return f"-${abs(value):,.2f}"

    return f"${value:,.2f}"


def numeric(value):

    if value is None:
        return None

    return float(value)


def show_table(frame, money_columns=()):

    configuration = {
        name: st.column_config.NumberColumn(
            name,
            format="$%.2f",
        )
        for name in money_columns
        if name in frame.columns
    }

    st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        column_config=configuration,
    )


@st.cache_data(show_spinner=False, max_entries=4)
def analyze(documents, include_baseline):

    return run_pipeline(
        documents=[
            PDFInput(filename, content)
            for filename, content in documents
        ],
        include_baseline=include_baseline,
    )


@st.cache_data(show_spinner=False)
def baseline_documents():

    return load_baseline_pdfs()


def invoice_dataframe(result):

    records = []

    invoice_map = {
        invoice.number: invoice
        for invoice in result.invoices
    }

    line_map = {
        (invoice.number, line.line_number): line
        for invoice in result.invoices
        for line in invoice.lines
    }

    for check in result.checks:

        invoice = invoice_map[
            check.invoice_number
        ]

        line = line_map[
            (
                check.invoice_number,
                check.line_number,
            )
        ]

        records.append({
            "Invoice": invoice.number,
            "Line": check.line_number,
            "Job": invoice.job,
            "Month": invoice.invoice_date.strftime(
                "%Y-%m"
            ),
            "Barge": line.barge,
            "Charge": line.kind.value.title(),
            "Decision": check.decision.value.title(),
            "Billed": numeric(check.billed_amount),
            "Owed": numeric(check.owed_amount),
            "Credit": numeric(check.credit_received),
            "Outstanding": numeric(
                check.outstanding_dispute
            ),
            "Clause": check.clause,
            "Reason": check.reason,
            "Source": invoice.source_file,
        })

    for item in result.accounting.unknown_invoices:

        records.append({
            "Invoice": item.invoice,
            "Line": None,
            "Job": "Unverified",
            "Month": item.month,
            "Barge": None,
            "Charge": "Unknown",
            "Decision": "Unknown",
            "Billed": numeric(item.amount),
            "Owed": None,
            "Credit": None,
            "Outstanding": None,
            "Clause": None,
            "Reason": item.reason,
            "Source": getattr(item, "source", "AP export"),
        })

    return pd.DataFrame(records)


def client_dataframe(result):

    return pd.DataFrame([
        {
            "Job": row.job,
            "Client": row.name,
            "Month": row.month,
            "Idle time": numeric(row.idle_time),
            "Fuel": numeric(row.fuel),
            "Total": numeric(row.total),
            "Eligible tons": numeric(
                row.eligible_tons
            ),
            "Cumulative tons": numeric(
                row.cumulative_tons
            ),
            "Status": (
                "Provisional"
                if row.incomplete
                else "Calculated"
            ),
        }
        for row in result.clients.rows
    ])


# ==================================================
# 3. SIDEBAR AND DATASET CONTROLS
# ==================================================

with st.sidebar:

    st.title("The Barge Bill")

    st.caption(
        "Contract Intelligence & Financial Audit"
    )

    st.divider()

    mode = st.radio(
        "Dataset",
        [
            "Baseline + uploads",
            "Standalone uploads",
        ],
        help=(
            "Use the baseline for the complete "
            "June-August audit, or standalone "
            "mode to test new invoices."
        ),
    )

    include_baseline = (
        mode == "Baseline + uploads"
    )

    if "upload_key" not in st.session_state:
        st.session_state.upload_key = 0

    uploaded = st.file_uploader(
        "Upload invoice PDFs",
        type=["pdf"],
        accept_multiple_files=True,
        key=f"pdf_{st.session_state.upload_key}",
    )

    if st.button(
        "Clear uploaded files",
        width="stretch",
    ):

        st.session_state.upload_key += 1
        st.rerun()

    st.caption(
        f"Uploaded files: {len(uploaded)}"
    )

    st.divider()

    st.markdown("**Validation rules**")

    st.caption(
        "Vendor contract: Sections 1.1–1.5"
    )

    st.caption(
        "Client contracts: Sections 2.1–2.3"
    )

    st.caption(
        "Fuel index: EIA Gulf Coast monthly diesel"
    )

    st.caption(
        "Historical prices: May–August 2026"
    )

    st.divider()

    st.caption(
        "Rule-based financial validation. "
        "Unverified amounts require human review."
    )


# ==================================================
# 4. APPLICATION HEADER
# ==================================================

st.title("The Barge Bill")

st.caption(
    "Know what we owe. Know what we can recover."
)

if not include_baseline and not uploaded:

    st.info(
        "Your workspace is empty. Upload one or "
        "more invoice PDFs to begin."
    )

    empty_metrics = st.columns(4)

    empty_metrics[0].metric(
        "Invoices processed", "0"
    )

    empty_metrics[1].metric(
        "Contractual cost", "$0.00"
    )

    empty_metrics[2].metric(
        "Outstanding disputes", "$0.00"
    )

    empty_metrics[3].metric(
        "Client recovery", "$0.00"
    )

    st.stop()


if not include_baseline:

    st.warning(
        "Standalone analysis excludes the "
        "historical AP and PM workbooks. "
        "Client tonnage limits, duplicate charges "
        "and credit reconciliation are provisional "
        "unless all relevant invoices are supplied."
    )


# ==================================================
# 5. RUN ANALYSIS AUTOMATICALLY
# ==================================================

documents = tuple(
    (file.name, file.getvalue())
    for file in uploaded
)

try:

    with st.spinner(
        "Reading invoices and validating contracts..."
    ):

        result = analyze(
            documents,
            include_baseline,
        )

except Exception as error:

    st.error(
        f"Unable to complete analysis: {error}"
    )

    st.stop()

summary = result.summary

invoice_df = invoice_dataframe(result)

client_df = client_dataframe(result)

# ==================================================
# DUPLICATE UPLOAD NOTIFICATIONS
# ==================================================

duplicate_problems = [
    problem
    for problem in result.problems
    if "Identical PDF uploaded twice"
    in problem.problem
]

if duplicate_problems:

    duplicate_signature = tuple(
        sorted(
            (p.invoice, p.action)
            for p in duplicate_problems
        )
    )

    # Show the popup only when a new
    # duplicate is detected.

    if st.session_state.get(
        "last_duplicate_signature"
    ) != duplicate_signature:

        st.toast(
            f"{len(duplicate_problems)} duplicate "
            "PDF(s) detected and ignored.",
            icon="⚠️",
        )

        st.session_state.last_duplicate_signature = (
            duplicate_signature
        )

    st.warning(
        f"{len(duplicate_problems)} duplicate PDF(s) "
        "detected. Duplicate charges have been "
        "excluded from the financial calculations.",
        icon="⚠️",
    )

    with st.expander(
        "View duplicate invoice details"
    ):

        for problem in duplicate_problems:

            st.markdown(
                f"**Invoice:** {problem.invoice}"
            )

            st.write(problem.action)

        st.success(
            "Duplicate uploads do not increase "
            "financial totals."
        )

else:

    st.session_state.pop(
        "last_duplicate_signature",
        None,
    )



if result.failed_files:

    st.warning(
        f"{len(result.failed_files)} document(s) "
        "could not be fully validated. "
        "Available printed invoice totals or "
        "AP amounts have been retained as "
        "unverified financial exposure. "
        "Unreadable amounts require manual "
        "verification.",
        icon="⚠️",
    )

    with st.expander(
        "View documents requiring manual review"
    ):

        for filename in result.failed_files:
            st.write(filename)

    st.caption(
        "A balanced reconciliation does not "
        "guarantee complete financial exposure "
        "when source documents are unreadable."
    )



# ==================================================
# 6. DOWNLOAD RESULTS
# ==================================================

header_left, header_right = st.columns(
    [3, 1]
)

with header_left:

    st.caption(
        f"{summary.invoice_count} invoices | "
        f"{summary.line_count} charge lines | "
        f"{len(result.problems)} findings"
    )

with header_right:

    st.download_button(
        label="Download Excel results",
        data=export_results(result),
        file_name="barge_bill_results.xlsx",
        mime=(
            "application/vnd.openxmlformats-"
            "officedocument.spreadsheetml.sheet"
        ),
        width="stretch",
    )


# ==================================================
# 7. DASHBOARD TABS
# ==================================================

overview_tab, invoice_tab, client_tab, \
    accounting_tab, evidence_tab = st.tabs([
        "Executive overview",
        "Invoice audit",
        "Client billing",
        "Accounting issues",
        "Document evidence",
    ])


# ==================================================
# 8. EXECUTIVE OVERVIEW
# ==================================================

with overview_tab:

    st.subheader("Financial overview")

    columns = st.columns(4)

    columns[0].metric(
        "Total billing exposure",
        usd(summary.total_billed),
    )

    columns[1].metric(
        "Known contractual cost",
        usd(summary.known_owed),
    )

    columns[2].metric(
        "Outstanding vendor disputes",
        usd(summary.outstanding_dispute),
    )

    columns[3].metric(
        "Unverified amount (net)",
        usd(summary.unknown_total),
    )

    columns = st.columns(4)

    columns[0].metric(
        "Client recoverable extras",
        usd(summary.client_recovery),
    )

    columns[1].metric(
        "Gross overcharges",
        usd(summary.gross_overcharges),
    )

    columns[2].metric(
        "Credits already issued",
        usd(summary.credits_received),
    )

    columns[3].metric(
        "Underbilling",
        usd(summary.underbilling),
    )

    if summary.reconciliation_difference == 0:

        if result.failed_files:

            st.warning(
                "Recorded amounts reconcile to "
                "$0.00 difference. However, "
                "financial completeness requires "
                "verification of failed documents."
            )

        else:

            st.success(
                "Financial reconciliation balanced: "
                "$0.00 unexplained difference."
            )

    else:

        st.warning(
            "Financial reconciliation requires "
            "review. Difference: "
            + usd(
                summary.reconciliation_difference
            )
        )

    st.divider()

    left, right = st.columns([1, 1])

    with left:

        st.subheader("Invoice decisions")

        decision_data = pd.DataFrame({
            "Decision": [
                "Accept",
                "Dispute",
                "Unknown",
            ],
            "Count": [
                summary.accepted_lines,
                summary.disputed_lines,
                summary.unknown_lines
                + len(
                    result.accounting.unknown_invoices
                ),
            ],
        })

        fig = px.bar(
            decision_data,
            x="Decision",
            y="Count",
            color="Decision",
            text="Count",
            color_discrete_map={
                "Accept": "#16a34a",
                "Dispute": "#dc2626",
                "Unknown": "#d97706",
            },
        )

        fig.update_layout(
            showlegend=False,
            height=320,
            margin=dict(
                l=10, r=10, t=10, b=10
            ),
        )

        st.plotly_chart(
            fig,
            width="stretch",
        )

        st.caption(
            "Unknown includes unverified charge lines, "
            "AP invoice records and rejected PDFs "
            "with readable printed totals."
        )

    with right:

        st.subheader(
            "Outstanding disputes by invoice"
        )

        if not invoice_df.empty:

            disputes = invoice_df[
                invoice_df["Outstanding"].fillna(0)
                > 0
            ]

            if not disputes.empty:

                grouped = (
                    disputes.groupby(
                        "Invoice",
                        as_index=False,
                    )["Outstanding"]
                    .sum()
                    .sort_values("Outstanding")
                )

                fig = px.bar(
                    grouped,
                    x="Outstanding",
                    y="Invoice",
                    orientation="h",
                    color_discrete_sequence=[
                        "#2563eb"
                    ],
                )

                fig.update_layout(
                    height=320,
                    margin=dict(
                        l=10, r=10, t=10, b=10
                    ),
                )

                fig.update_xaxes(
                    tickprefix="$"
                )

                st.plotly_chart(
                    fig,
                    width="stretch",
                )

            else:

                st.info(
                    "No outstanding disputes."
                )

    st.subheader("Monthly client billing")

    if not client_df.empty:

        fig = px.bar(
            client_df,
            x="Month",
            y="Total",
            color="Client",
            barmode="group",
            hover_data=[
                "Idle time",
                "Fuel",
            ],
        )

        fig.update_yaxes(
            tickprefix="$"
        )

        st.plotly_chart(
            fig,
            width="stretch",
        )

    st.divider()

    st.subheader("Priority actions")

    actions = [
        p for p in result.problems
        if "Dispute $" in p.action
    ]

    if actions:

        show_table(
            pd.DataFrame([
                {
                    "Invoice": p.invoice,
                    "Finding": p.problem,
                    "Action": p.action,
                }
                for p in actions
            ])
        )

    else:

        st.info(
            "No outstanding financial "
            "dispute actions."
        )


# ==================================================
# 9. INVOICE AUDIT
# ==================================================

with invoice_tab:

    st.subheader("Invoice line validation")

    st.caption(
        "Every decision is linked to a contract "
        "clause, calculation and source document."
    )

    if invoice_df.empty:

        st.info("No invoice records available.")

    else:

        filters = st.columns(4)

        decisions = filters[0].multiselect(
            "Decision",
            ["Accept", "Dispute", "Unknown"],
            default=[
                "Dispute", "Unknown"
            ],
        )

        jobs = filters[1].multiselect(
            "Job",
            sorted(
                invoice_df["Job"]
                .dropna()
                .unique()
            ),
        )

        months = filters[2].multiselect(
            "Month",
            sorted(
                invoice_df["Month"]
                .dropna()
                .unique()
            ),
        )

        search = filters[3].text_input(
            "Invoice or barge"
        )

        filtered = invoice_df.copy()

        if decisions:

            filtered = filtered[
                filtered["Decision"].isin(
                    decisions
                )
            ]

        if jobs:

            filtered = filtered[
                filtered["Job"].isin(jobs)
            ]

        if months:

            filtered = filtered[
                filtered["Month"].isin(months)
            ]

        if search:

            filtered = filtered[
                filtered["Invoice"].str.contains(
                    search,
                    case=False,
                    regex=False,
                    na=False,
                )
                |
                filtered["Barge"].str.contains(
                    search,
                    case=False,
                    regex=False,
                    na=False,
                )
            ]

        st.caption(
            f"Showing {len(filtered)} "
            f"of {len(invoice_df)} records"
        )

        show_table(
            filtered,
            money_columns=[
                "Billed",
                "Owed",
                "Credit",
                "Outstanding",
            ],
        )

        st.caption(
            "A disputed line may already be fully "
            "credited. Outstanding is the amount "
            "still requiring recovery."
        )

        st.download_button(
            "Download filtered invoice records",
            filtered.to_csv(
                index=False
            ).encode("utf-8"),
            file_name="invoice_audit.csv",
            mime="text/csv",
        )


# ==================================================
# 10. CLIENT BILLING
# ==================================================

with client_tab:

    st.subheader("Client billing recommendations")

    if client_df.empty:

        st.info(
            "No client billing data available."
        )

    else:

        show_table(
            client_df,
            money_columns=[
                "Idle time",
                "Fuel",
                "Total",
            ],
        )

        st.subheader(
            "Recovery by client"
        )

        for client_name, group in client_df.groupby(
            "Client"
        ):

            with st.expander(client_name):

                st.metric(
                    "Recoverable extras",
                    usd(group["Total"].sum()),
                )

                show_table(
                    group,
                    money_columns=[
                        "Idle time",
                        "Fuel",
                        "Total",
                    ],
                )

        st.divider()

        st.subheader(
            "Ascension cumulative tonnage cap"
        )

        ascension = client_df[
            client_df["Job"] == "3115.006"
        ].sort_values("Month")

        if not ascension.empty:

            used = float(
                ascension["Cumulative tons"].max()
            )

            cap = 40000

            col1, col2, col3 = st.columns(3)

            col1.metric(
                "Eligible tons",
                f"{used:,.2f}",
            )

            col2.metric(
                "Contract cap",
                f"{cap:,}",
            )

            col3.metric(
                "Remaining tons",
                f"{max(0, cap-used):,.2f}",
            )

            st.progress(
                min(1.0, used / cap)
            )

            fig = px.line(
                ascension,
                x="Month",
                y="Cumulative tons",
                markers=True,
            )

            fig.add_hline(
                y=40000,
                line_dash="dash",
                annotation_text="Contract cap",
            )

            st.plotly_chart(
                fig,
                width="stretch",
            )

        st.subheader(
            "Client billing traceability"
        )

        row_options = {
            f"{row.name} | {row.month}": row
            for row in result.clients.rows
        }

        selected_row = st.selectbox(
            "Select client and month",
            list(row_options),
        )

        row = row_options[selected_row]

        if row.incomplete:

            st.warning(
                "Some billing inputs remain "
                "unverified."
            )

        for reason in row.reasons:
            st.caption(reason)

        details = pd.DataFrame([
            {
                "Invoice": detail.invoice,
                "Line": detail.line_number,
                "Barge": detail.barge,
                "Category": detail.category,
                "Amount": numeric(detail.amount),
                "Reason": detail.reason,
            }
            for detail in row.details
        ])

        if not details.empty:

            show_table(
                details,
                money_columns=["Amount"],
            )

        else:

            st.info(
                "No supporting charge lines "
                "for this period."
            )


# ==================================================
# 11. ACCOUNTING AND PM ISSUES
# ==================================================

with accounting_tab:

    st.subheader("Accounting reconciliation")

    if include_baseline:

        col1, col2, col3 = st.columns(3)

        col1.metric(
            "Unique AP records",
            len(result.accounting.records),
        )

        col2.metric(
            "AP invoice total",
            usd(summary.ap_total),
        )

        col3.metric(
            "Unverified invoice records",
            len(
                result.accounting.unknown_invoices
            ),
        )

        unknown = pd.DataFrame([
            {
                "Invoice": item.invoice,
                "Month": item.month,
                "Amount": numeric(item.amount),
                "Source": getattr(item, "source", "AP export"),
                "Reason": item.reason,
            }
            for item
            in result.accounting.unknown_invoices
        ])

        if not unknown.empty:

            st.markdown(
                "**Unverified accounting invoices**"
            )

            show_table(
                unknown,
                money_columns=["Amount"],
            )

        st.subheader(
            "Sabine PM tracker comparison"
        )

        pm_df = pd.DataFrame([
            {
                "Month": row.month,
                "PM recorded": numeric(
                    row.pm_total
                ),
                "Correct client billing": numeric(
                    row.correct_total
                ),
                "Difference": numeric(
                    row.difference
                ),
            }
            for row in result.pm.comparisons
        ])

        if not pm_df.empty:

            show_table(
                pm_df,
                money_columns=[
                    "PM recorded",
                    "Correct client billing",
                    "Difference",
                ],
            )

            fig = px.bar(
                pm_df,
                x="Month",
                y=[
                    "PM recorded",
                    "Correct client billing",
                ],
                barmode="group",
            )

            fig.update_yaxes(
                tickprefix="$"
            )

            st.plotly_chart(
                fig,
                width="stretch",
            )

            st.caption(
                "Differences include contract markup "
                "and corrections. They do not "
                "automatically represent lost revenue."
            )

    else:

        st.info(
            "Historical accounting reconciliation "
            "is available in baseline mode."
        )

    st.subheader("All findings and actions")

    problems = pd.DataFrame([
        {
            "Invoice": problem.invoice,
            "Problem": problem.problem,
            "Recommended action": problem.action,
        }
        for problem in result.problems
    ])

    if not problems.empty:

        query = st.text_input(
            "Search findings"
        )

        if query:

            mask = problems.apply(
                lambda col: col.str.contains(
                    query,
                    case=False,
                    regex=False,
                    na=False,
                )
            ).any(axis=1)

            problems = problems[mask]

        show_table(problems)

    else:

        st.success(
            "No problems identified."
        )


# ==================================================
# 12. DOCUMENT EVIDENCE
# ==================================================

with evidence_tab:

    st.subheader(
        "Source document and decision evidence"
    )

    if not result.invoices:

        st.info(
            "No readable invoices available."
        )

    else:

        invoice_lookup = {
            invoice.number: invoice
            for invoice in result.invoices
        }

        selected = st.selectbox(
            "Invoice",
            sorted(invoice_lookup),
        )

        invoice = invoice_lookup[selected]

        st.caption(
            f"Source: {invoice.source_file} | "
            f"Contract: {invoice.contract} | "
            f"Method: {invoice.read_method.value}"
        )

        line_options = {
            (
                f"Line {line.line_number} | "
                f"{line.barge} | "
                f"{line.kind.value}"
            ): line
            for line in invoice.lines
        }

        line_label = st.selectbox(
            "Invoice charge",
            list(line_options),
        )

        line = line_options[line_label]

        check = next(
            item
            for item in result.checks
            if (
                item.invoice_number
                == invoice.number
                and item.line_number
                == line.line_number
            )
        )

        left, right = st.columns([1, 1])

        with right:

            if check.decision.value == "accept":

                st.success("ACCEPT")

            elif check.decision.value == "dispute":

                st.error("DISPUTE")

            else:

                st.warning("UNKNOWN")

            col1, col2 = st.columns(2)

            col1.metric(
                "Billed",
                usd(check.billed_amount),
            )

            col2.metric(
                "Correct owed",
                usd(check.owed_amount),
            )

            st.metric(
                "Outstanding dispute",
                usd(check.outstanding_dispute),
            )

            st.markdown(
                f"**Contract clause:** "
                f"{check.clause or 'Unverified'}"
            )

            st.markdown(
                "**Decision explanation**"
            )

            st.write(check.reason)

            st.markdown(
                "**Calculation**"
            )

            st.code(
                check.formula
                or "Calculation unavailable",
                language="text",
            )

            st.markdown(
                "**Original extracted evidence**"
            )

            st.code(
                "\n".join(
                    evidence.raw_text
                    for evidence in line.evidence
                ),
                language="text",
            )

            if invoice.read_method.value in (
                "ocr", "mixed"
            ):

                st.warning(
                    "OCR-derived evidence. Verify "
                    "identifiers and figures against "
                    "the original scan."
                )

        with left:

            all_documents = []

            if include_baseline:

                all_documents.extend(
                    baseline_documents()
                )

            all_documents.extend([
                PDFInput(name, content)
                for name, content in documents
            ])

            pdf_bytes = next(
                (
                    item.content
                    for item in all_documents
                    if document_hash(item.content)
                    == invoice.document_hash
                ),
                None,
            )

            if pdf_bytes is None:

                st.warning(
                    "Source PDF not available."
                )

            else:

                st.download_button(
                    "Download original PDF",
                    data=pdf_bytes,
                    file_name=invoice.source_file,
                    mime="application/pdf",
                )

                with pymupdf.open(
                    stream=pdf_bytes,
                    filetype="pdf",
                ) as document:

                    evidence_pages = sorted({
                        item.page
                        for item in line.evidence
                    })

                    page_number = st.selectbox(
                        "Evidence page",
                        evidence_pages or [1],
                    )

                    page = document[
                        page_number - 1
                    ]

                    for item in line.evidence:

                        if item.page != page_number:
                            continue

                        rectangle = pymupdf.Rect(
                            item.bbox
                        )

                        page.draw_rect(
                            rectangle,
                            color=(0.9, 0.15, 0.15),
                            width=1.2,
                            overlay=True,
                        )

                    pixmap = page.get_pixmap(
                        dpi=150,
                        alpha=False,
                    )

                    st.image(
                        pixmap.tobytes("png"),
                        caption=(
                            f"Page {page_number} — "
                            "selected evidence outlined"
                        ),
                        width="stretch",
                    )


# ==================================================
# 13. FOOTER
# ==================================================

st.divider()

st.caption(
    "The Barge Bill | Deterministic contract "
    "validation | Financial decisions remain "
    "subject to source-data verification."
)
