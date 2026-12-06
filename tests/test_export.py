
from io import BytesIO
from decimal import Decimal

import pytest

from openpyxl import load_workbook

from src.pipeline import run_pipeline

from src.export import (
    export_results,
    save_results,
    safe_text,
)


D = Decimal


@pytest.fixture(scope="module")
def result():

    return run_pipeline()


@pytest.fixture(scope="module")
def workbook(result):

    content = export_results(result)

    return load_workbook(
        BytesIO(content),
        data_only=True,
    )


def test_export_returns_excel_bytes(result):

    content = export_results(result)

    assert isinstance(content, bytes)
    assert content.startswith(b"PK")


def test_sheet_names(workbook):

    assert workbook.sheetnames == [
        "Invoice lines",
        "Client billing",
        "Problems",
    ]


def test_invoice_headers(workbook):

    sheet = workbook["Invoice lines"]

    assert [
        cell.value
        for cell in sheet[1]
    ] == [
        "Invoice",
        "Line",
        "Barge",
        "Billed ($)",
        "Decision",
        "Owed ($)",
        "Reason",
    ]


def test_invoice_row_count(workbook):

    sheet = workbook["Invoice lines"]

    assert sheet.max_row == 206


def test_unknown_invoices(workbook):

    sheet = workbook["Invoice lines"]

    unknown = [
        row
        for row in sheet.iter_rows(
            min_row=2,
            values_only=True,
        )
        if row[4] == "Unknown"
    ]

    assert len(unknown) == 3

    assert all(
        row[5] is None
        for row in unknown
    )

    total = sum(
        D(str(row[3]))
        for row in unknown
    )

    assert total == D("13300")


def test_exported_billed_total(
    workbook,
    result,
):

    sheet = workbook["Invoice lines"]

    total = sum(
        (
            D(str(row[3]))
            for row in sheet.iter_rows(
                min_row=2,
                values_only=True,
            )
            if row[3] is not None
        ),
        D("0"),
    )

    assert total == (
        result.summary.total_billed
    )


def test_exported_owed_total(
    workbook,
    result,
):

    sheet = workbook["Invoice lines"]

    total = sum(
        (
            D(str(row[5]))
            for row in sheet.iter_rows(
                min_row=2,
                values_only=True,
            )
            if row[5] is not None
        ),
        D("0"),
    )

    assert total == (
        result.summary.known_owed
    )


def test_client_row_count(workbook):

    assert (
        workbook["Client billing"].max_row
        == 10
    )


def test_client_total(
    workbook,
    result,
):

    sheet = workbook["Client billing"]

    total = sum(
        (
            D(str(row[4]))
            for row in sheet.iter_rows(
                min_row=2,
                values_only=True,
            )
            if row[4] is not None
        ),
        D("0"),
    )

    assert total == (
        result.summary.client_recovery
    )


def test_problem_count(
    workbook,
    result,
):

    assert (
        workbook["Problems"].max_row - 1
        == len(result.problems)
    )


def test_negative_client_credit(workbook):

    sheet = workbook["Client billing"]

    matching = [
        row
        for row in sheet.iter_rows(
            min_row=2,
            values_only=True,
        )
        if (
            row[0] == "3115.006 Ascension"
            and row[1] == "2026-06"
        )
    ]

    assert len(matching) == 1

    assert D(
        str(matching[0][3])
    ) == D("-489.75")


def test_evidence_in_reason(workbook):

    sheet = workbook["Invoice lines"]

    assert any(
        "Source:" in str(row[6])
        for row in sheet.iter_rows(
            min_row=2,
            values_only=True,
        )
        if row[4] != "Unknown"
    )


def test_credit_memo_not_double_counted(
    workbook,
):

    sheet = workbook["Invoice lines"]

    row = next(
        row
        for row in sheet.iter_rows(
            min_row=2,
            values_only=True,
        )
        if row[0] == "CM26-371425"
    )

    assert row[3] == -600
    assert row[5] == 0


def test_formula_injection_protection():

    assert safe_text(
        "=1+1"
    ) == "'=1+1"


def test_local_file_export(
    result,
    tmp_path,
):

    destination = (
        tmp_path / "results.xlsx"
    )

    path = save_results(
        result,
        destination,
    )

    assert path.exists()

    assert path.stat().st_size > 0
