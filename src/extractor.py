
from collections import defaultdict
from pathlib import Path
import hashlib

import pymupdf
import pytesseract
from PIL import Image

from src.models import Evidence, TextLine, ReadMethod


OCR_DPI = 450


def document_hash(pdf_bytes: bytes) -> str:
    """Generate a unique fingerprint for a PDF."""
    return hashlib.sha256(pdf_bytes).hexdigest()


def extract_text_page(page, page_number: int) -> list[TextLine]:
    """Extract embedded PDF text with bounding boxes."""

    results = []

    blocks = page.get_text("dict", sort=True)["blocks"]

    for block in blocks:

        if block.get("type") != 0:
            continue

        for line in block.get("lines", []):

            text = " ".join(
                span["text"]
                for span in line["spans"]
            ).strip()

            if not text:
                continue

            results.append(
                TextLine(
                    text=text,
                    evidence=Evidence(
                        page=page_number,
                        bbox=tuple(line["bbox"]),
                        raw_text=text,
                        method=ReadMethod.TEXT,
                    ),
                )
            )

    return results


def extract_ocr_page(page, page_number: int) -> list[TextLine]:
    """Read scanned pages using Tesseract OCR."""

    pixmap = page.get_pixmap(
        dpi=OCR_DPI,
        colorspace=pymupdf.csRGB,
        alpha=False,
    )

    image = Image.frombytes(
        "RGB",
        (pixmap.width, pixmap.height),
        pixmap.samples,
    )

    data = pytesseract.image_to_data(
        image,
        lang="eng",
        config="--psm 6",
        output_type=pytesseract.Output.DICT,
    )

    grouped = defaultdict(list)

    for i, word in enumerate(data["text"]):

        word = word.strip()

        if not word:
            continue

        key = (
            data["block_num"][i],
            data["par_num"][i],
            data["line_num"][i],
        )

        grouped[key].append({
            "text": word,
            "left": data["left"][i],
            "top": data["top"][i],
            "width": data["width"][i],
            "height": data["height"][i],
        })

    scale_x = page.rect.width / pixmap.width
    scale_y = page.rect.height / pixmap.height

    results = []

    for words in grouped.values():

        text = " ".join(
            word["text"] for word in words
        )

        x0 = min(word["left"] for word in words)
        y0 = min(word["top"] for word in words)

        x1 = max(
            word["left"] + word["width"]
            for word in words
        )

        y1 = max(
            word["top"] + word["height"]
            for word in words
        )

        bbox = (
            x0 * scale_x,
            y0 * scale_y,
            x1 * scale_x,
            y1 * scale_y,
        )

        results.append(
            TextLine(
                text=text,
                evidence=Evidence(
                    page=page_number,
                    bbox=bbox,
                    raw_text=text,
                    method=ReadMethod.OCR,
                ),
            )
        )

    return results


def extract_pdf(
    source: str | Path | bytes,
) -> list[TextLine]:
    """Extract text from digital or scanned PDF pages."""

    if isinstance(source, bytes):
        pdf_bytes = source
    else:
        pdf_bytes = Path(source).read_bytes()

    results = []

    with pymupdf.open(
        stream=pdf_bytes,
        filetype="pdf",
    ) as document:

        for page_number, page in enumerate(
            document,
            start=1,
        ):

            lines = extract_text_page(
                page,
                page_number,
            )

            if not lines:
                lines = extract_ocr_page(
                    page,
                    page_number,
                )

            if not lines:
                raise ValueError(
                    f"No readable text on page {page_number}"
                )

            results.extend(lines)

    return results


def detect_read_method(
    lines: list[TextLine],
) -> ReadMethod:
    """Determine how the document was extracted."""

    if not lines:
        raise ValueError("No extracted text lines")

    methods = {
        line.evidence.method
        for line in lines
    }

    if len(methods) > 1:
        return ReadMethod.MIXED

    return next(iter(methods))
