
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from src.models import (
    Invoice,
    Line,
    ChargeKind,
    TextLine,
)
from src.extractor import (
    extract_pdf,
    detect_read_method,
    document_hash,
)
from src.config import get_client


# ==================================================
# 1. REUSABLE PATTERNS
# ==================================================

BARGE = r"PRT\d+[A-Za-z0-9]*"

NUMBER = r"\d[\d,]*(?:\.\d+)?"

MONEY = r"-?\$\s*\d[\d,]*\.\d{2}"

FULL_DATE = r"\d{1,2}/\d{1,2}/\d{4}"

SHORT_TIME = (
    r"\d{1,2}/\d{1,2}\s+\d{1,2}:\d{2}"
)

FULL_TIME = (
    rf"{FULL_DATE}\s+\d{{1,2}}:\d{{2}}"
)


# ==================================================
# 2. CONVERSION HELPERS
# ==================================================

def to_decimal(value: str) -> Decimal:
    return Decimal(
        value.replace("$", "")
        .replace(",", "")
        .replace(" ", "")
        .strip()
    )


def to_date(value: str) -> date:

    for fmt in ("%m/%d/%Y", "%m/%d/%y"):

        try:
            return datetime.strptime(
                value.strip(), fmt
            ).date()

        except ValueError:
            continue

    raise ValueError(f"Invalid date: {value}")


def to_datetime(value: str) -> datetime:

    return datetime.strptime(
        value.strip(),
        "%m/%d/%Y %H:%M",
    )


def to_short_datetime(
    value: str,
    invoice_date: date,
) -> datetime:

    result = datetime.strptime(
        f"{invoice_date.year}/{value.strip()}",
        "%Y/%m/%d %H:%M",
    )

    # Handle a trip from the preceding year.
    if result.date() > invoice_date:
        result = result.replace(
            year=invoice_date.year - 1
        )

    return result


def normalize_origin(value: str) -> str:

    text = value.casefold()

    if "riverbend" in text:
        return "Riverbend Quarry"

    if "ohio valley" in text:
        return "Ohio Valley Stone"

    return value.strip()


def normalize_destination(value: str) -> str:

    text = value.casefold()

    if "cameron" in text or "gulf terminal" in text:
        return "Cameron"

    if "burnside" in text or "river road" in text:
        return "Burnside"

    if "waterproof" in text or "tensas landing" in text:
        return "Waterproof"

    return value.strip()


# ==================================================
# 3. TEXT AND EVIDENCE
# ==================================================

def build_text(lines: list[TextLine]):

    parts = []
    positions = []
    cursor = 0

    for line in lines:

        text = line.text.strip()

        start = cursor
        end = start + len(text)

        parts.append(text)

        positions.append(
            (start, end, line.evidence)
        )

        cursor = end + 1

    return " ".join(parts), positions


def get_evidence(match, positions):

    start, end = match.span()

    return [
        evidence
        for left, right, evidence in positions
        if left < end and right > start
    ]


def find_value(
    pattern: str,
    text: str,
    required: bool = False,
):

    match = re.search(
        pattern,
        text,
        re.IGNORECASE,
    )

    if match:
        return match.group(1).strip()

    if required:
        raise ValueError(
            f"Required field not found: {pattern}"
        )

    return None


# ==================================================
# 4. INVOICE HEADER
# ==================================================

def parse_header(
    lines: list[TextLine],
    source_file: str,
) -> Invoice:

    text, _ = build_text(lines)

    number = find_value(
        r"Number:\s*([A-Z]{2}\d{2}-\d+)",
        text,
        required=True,
    )

    raw_date = find_value(
        r"Date:\s*(\d{1,2}/\d{1,2}/\d{2,4})",
        text,
        required=True,
    )

    contract = find_value(
        r"Contract\s+No\.?:\s*(\d+)",
        text,
    )

    prefix = number[:2]

    invoice_types = {
        "FR": "Freight",
        "DA": "Demurrage",
        "DS": "Storage",
        "CM": "Credit Memo",
    }

    if prefix not in invoice_types:
        raise ValueError(
            f"Unsupported invoice type: {prefix}"
        )

    invoice = Invoice(
        number=number,
        invoice_type=invoice_types[prefix],
        invoice_date=to_date(raw_date),
        source_file=source_file,
        contract=contract,
        read_method=detect_read_method(lines),
    )

    if contract:

        try:
            client = get_client(contract)

            invoice.job = client["job"]
            invoice.site = client["name"]

        except ValueError:
            invoice.warnings.append(
                f"Unknown contract: {contract}"
            )

    else:
        invoice.warnings.append(
            "Contract number missing"
        )

    # Preserve header origin and destination.
    for item in lines:

        value = item.text.strip()

        if value.startswith("Origin:"):
            invoice.origin = normalize_origin(
                value.split(":", 1)[1]
            )

        if re.match(r"Dest\.?:", value):
            invoice.destination = (
                normalize_destination(
                    value.split(":", 1)[1]
                )
            )

    # Printed invoice total.
    if prefix == "CM":

        total = find_value(
            rf"Credit amount:\s*({MONEY})",
            text,
        )

    else:

        total = find_value(
            rf"Total:\s*(?:{NUMBER}\s+)?({MONEY})",
            text,
        )

        if total is None:

            total = find_value(
                rf"Invoice Amount\s*({MONEY})",
                text,
            )

    if total is not None:
        invoice.printed_total = to_decimal(total)

    else:
        invoice.warnings.append(
            "Printed invoice total not found"
        )

    return invoice


# ==================================================
# 5. FREIGHT AND ESCALATOR
# ==================================================

def parse_freight(
    invoice: Invoice,
    text: str,
    positions,
) -> list[Line]:

    pattern = re.compile(
        rf"(?P<barge>{BARGE})\s+"
        rf"(?P<loaded>{FULL_DATE})\s+"
        rf"(?P<reference>{FULL_DATE}|Escalator)\s+"
        rf"(?P<rate>{MONEY})\s+"
        rf"(?P<actual>{NUMBER})\s+"
        rf"(?P<billed>{NUMBER})\s+"
        rf"(?P<amount>{MONEY})",
        re.IGNORECASE,
    )

    results = []

    for index, match in enumerate(
        pattern.finditer(text),
        start=1,
    ):

        data = match.groupdict()

        is_fuel = (
            data["reference"].casefold()
            == "escalator"
        )

        loading_date = to_date(data["loaded"])

        results.append(
            Line(
                line_number=index,
                kind=(
                    ChargeKind.ESCALATOR
                    if is_fuel
                    else ChargeKind.FREIGHT
                ),
                barge=data["barge"],
                origin=invoice.origin,
                trip=(
                    f"{data['barge']}:"
                    f"{loading_date.isoformat()}"
                ),
                loading_date=loading_date,
                unloading_date=(
                    None if is_fuel
                    else to_date(data["reference"])
                ),
                actual_tons=to_decimal(data["actual"]),
                billed_tons=to_decimal(data["billed"]),
                billed_rate=to_decimal(data["rate"]),
                billed_amount=to_decimal(data["amount"]),
                evidence=get_evidence(
                    match, positions
                ),
            )
        )

    return results


# ==================================================
# 6. DEMURRAGE
# ==================================================

def parse_demurrage(
    invoice: Invoice,
    text: str,
    positions,
) -> list[Line]:

    pattern = re.compile(
        rf"(?P<barge>{BARGE})\s+"
        rf"(?P<origin>.+?)\s+"
        rf"(?P<op>{SHORT_TIME})\s+"
        rf"(?P<ore>{SHORT_TIME})\s+"
        rf"(?P<dp>{SHORT_TIME})\s+"
        rf"(?P<dre>{SHORT_TIME})\s+"
        rf"(?P<od>{NUMBER})\s+"
        rf"(?P<dd>{NUMBER})\s+"
        rf"(?P<td>{NUMBER})\s+"
        rf"(?P<fd>{NUMBER})\s+"
        rf"(?P<nd>{NUMBER})\s+"
        rf"(?P<rate>{MONEY})\s+"
        rf"(?P<amount>{MONEY})",
        re.IGNORECASE,
    )

    results = []

    for index, match in enumerate(
        pattern.finditer(text),
        start=1,
    ):

        data = match.groupdict()

        released = to_short_datetime(
            data["dre"],
            invoice.invoice_date,
        )

        results.append(
            Line(
                line_number=index,
                kind=ChargeKind.DEMURRAGE,
                barge=data["barge"],
                origin=normalize_origin(
                    data["origin"]
                ),
                trip=(
                    f"{data['barge']}:"
                    f"{released.isoformat()}"
                ),
                origin_placed=to_short_datetime(
                    data["op"],
                    invoice.invoice_date,
                ),
                origin_released=to_short_datetime(
                    data["ore"],
                    invoice.invoice_date,
                ),
                destination_placed=to_short_datetime(
                    data["dp"],
                    invoice.invoice_date,
                ),
                destination_released=released,
                trip_release_date=released.date(),
                billed_origin_days=to_decimal(data["od"]),
                billed_destination_days=to_decimal(data["dd"]),
                billed_total_days=to_decimal(data["td"]),
                billed_free_days=to_decimal(data["fd"]),
                billed_net_days=to_decimal(data["nd"]),
                billed_days=to_decimal(data["nd"]),
                billed_rate=to_decimal(data["rate"]),
                billed_amount=to_decimal(data["amount"]),
                evidence=get_evidence(
                    match, positions
                ),
            )
        )

    return results


# ==================================================
# 7. STORAGE
# ==================================================

def parse_storage(
    invoice: Invoice,
    text: str,
    positions,
) -> list[Line]:

    pattern = re.compile(
        rf"(?P<barge>{BARGE})\s+"
        rf"(?P<fin>{FULL_TIME})\s+"
        rf"(?P<fout>{FULL_TIME})\s+"
        rf"(?P<days>{NUMBER})\s+"
        rf"(?P<rate>{MONEY})\s+"
        rf"(?P<amount>{MONEY})",
        re.IGNORECASE,
    )

    results = []

    for index, match in enumerate(
        pattern.finditer(text),
        start=1,
    ):

        data = match.groupdict()

        fleet_in = to_datetime(data["fin"])
        fleet_out = to_datetime(data["fout"])

        results.append(
            Line(
                line_number=index,
                kind=ChargeKind.STORAGE,
                barge=data["barge"],
                trip=(
                    f"{data['barge']}:"
                    f"{fleet_in.isoformat()}"
                ),
                fleet_in=fleet_in,
                fleet_out=fleet_out,
                billed_days=to_decimal(data["days"]),
                billed_rate=to_decimal(data["rate"]),
                billed_amount=to_decimal(data["amount"]),
                evidence=get_evidence(
                    match, positions
                ),
            )
        )

    return results


# ==================================================
# 8. CREDIT MEMO
# ==================================================

def parse_credit(
    invoice: Invoice,
    text: str,
    positions,
) -> list[Line]:

    reference = find_value(
        r"Reference invoice:\s*([A-Z]{2}\d{2}-\d+)",
        text,
        required=True,
    )

    barge = find_value(
        rf"Barge\s+({BARGE})",
        text,
        required=True,
    )

    release = find_value(
        rf"trip released\s+({FULL_DATE})",
        text,
    )

    if invoice.printed_total is None:
        raise ValueError(
            "Credit memo amount not found"
        )

    release_date = (
        to_date(release)
        if release
        else None
    )

    evidence = [
        item[2]
        for item in positions
    ]

    return [
        Line(
            line_number=1,
            kind=ChargeKind.CREDIT,
            barge=barge,
            reference_invoice=reference,
            trip_release_date=release_date,
            billed_amount=invoice.printed_total,
            evidence=evidence,
        )
    ]


# ==================================================
# 9. VALIDATE EXTRACTION COMPLETENESS
# ==================================================

def validate_parsed_invoice(
    invoice: Invoice,
) -> None:

    if not invoice.lines:

        invoice.warnings.append(
            "No invoice charge lines parsed"
        )

        return

    parsed_total = sum(
        (
            line.billed_amount
            for line in invoice.lines
        ),
        Decimal("0.00"),
    )

    if (
        invoice.printed_total is not None
        and parsed_total != invoice.printed_total
    ):

        invoice.warnings.append(
            f"Parsed total {parsed_total:.2f} "
            f"does not match printed total "
            f"{invoice.printed_total:.2f}"
        )

    for line in invoice.lines:

        if not line.evidence:
            invoice.warnings.append(
                f"Missing evidence for line "
                f"{line.line_number}"
            )


# ==================================================
# 10. MAIN PARSER
# ==================================================

def parse_invoice(
    source: str | Path | bytes,
    source_file: str | None = None,
) -> Invoice:

    if isinstance(source, bytes):

        pdf_bytes = source
        filename = source_file or "uploaded.pdf"

    else:

        path = Path(source)

        pdf_bytes = path.read_bytes()
        filename = source_file or path.name

    lines = extract_pdf(pdf_bytes)

    invoice = parse_header(
        lines,
        filename,
    )

    invoice.document_hash = document_hash(
        pdf_bytes
    )

    text, positions = build_text(lines)

    parsers = {
        "Freight": parse_freight,
        "Demurrage": parse_demurrage,
        "Storage": parse_storage,
        "Credit Memo": parse_credit,
    }

    parser = parsers[invoice.invoice_type]

    invoice.lines = parser(
        invoice,
        text,
        positions,
    )

    validate_parsed_invoice(invoice)

    return invoice
