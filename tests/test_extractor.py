
from pathlib import Path

from src.extractor import (
    extract_pdf,
    document_hash,
    detect_read_method,
)

from src.models import ReadMethod


INVOICE_DIR = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "invoices"
)


def test_document_hash():

    assert document_hash(b"invoice") == document_hash(b"invoice")

    assert document_hash(b"invoice1") != document_hash(b"invoice2")


def test_digital_pdf():

    lines = extract_pdf(
        INVOICE_DIR / "318218.pdf"
    )

    assert len(lines) > 0
    assert detect_read_method(lines) == ReadMethod.TEXT


def test_scanned_pdf():

    lines = extract_pdf(
        INVOICE_DIR / "318298.pdf"
    )

    assert len(lines) > 0
    assert detect_read_method(lines) == ReadMethod.OCR


def test_evidence_coordinates():

    lines = extract_pdf(
        INVOICE_DIR / "318218.pdf"
    )

    for line in lines:

        assert line.evidence.page >= 1

        x0, y0, x1, y1 = line.evidence.bbox

        assert x1 > x0
        assert y1 > y0


def test_bytes_upload():

    pdf_bytes = (
        INVOICE_DIR / "318218.pdf"
    ).read_bytes()

    lines = extract_pdf(pdf_bytes)

    assert len(lines) > 0


def test_all_invoices_readable():

    files = sorted(INVOICE_DIR.glob("*.pdf"))

    assert len(files) == 36

    for file in files:

        lines = extract_pdf(file)

        assert lines, f"No text extracted: {file.name}"
