
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum


class ChargeKind(str, Enum):
    FREIGHT = "freight"
    ESCALATOR = "escalator"
    DEMURRAGE = "demurrage"
    STORAGE = "storage"
    CREDIT = "credit"


class Decision(str, Enum):
    ACCEPT = "accept"
    DISPUTE = "dispute"
    UNKNOWN = "unknown"


class ReadMethod(str, Enum):
    TEXT = "text"
    OCR = "ocr"
    MIXED = "mixed"


@dataclass
class Evidence:
    page: int
    bbox: tuple[float, float, float, float]
    raw_text: str = ""
    method: ReadMethod = ReadMethod.TEXT


@dataclass
class TextLine:
    text: str
    evidence: Evidence


@dataclass
class Line:
    line_number: int
    kind: ChargeKind
    billed_amount: Decimal

    barge: str | None = None
    trip: str | None = None

    actual_tons: Decimal | None = None
    billed_tons: Decimal | None = None
    billed_rate: Decimal | None = None

    loading_date: date | None = None

    origin_placed: datetime | None = None
    origin_released: datetime | None = None

    destination_placed: datetime | None = None
    destination_released: datetime | None = None

    fleet_in: datetime | None = None
    fleet_out: datetime | None = None

    billed_days: Decimal | None = None
    origin: str | None = None
    unloading_date: date | None = None

    billed_origin_days: Decimal | None = None
    billed_destination_days: Decimal | None = None
    billed_total_days: Decimal | None = None
    billed_free_days: Decimal | None = None
    billed_net_days: Decimal | None = None
    trip_release_date: date | None = None

    reference_invoice: str | None = None

    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class Invoice:
    number: str
    invoice_type: str
    invoice_date: date
    source_file: str

    contract: str | None = None
    job: str | None = None
    site: str | None = None
    origin: str | None = None
    destination: str | None = None

    printed_total: Decimal | None = None

    read_method: ReadMethod = ReadMethod.TEXT
    document_hash: str | None = None

    lines: list[Line] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class Check:
    invoice_number: str
    line_number: int
    decision: Decision

    billed_amount: Decimal
    owed_amount: Decimal | None
    reason: str

    clause: str | None = None
    formula: str | None = None

    credit_received: Decimal = Decimal("0.00")

    @property
    def overcharge(self) -> Decimal | None:
        if self.owed_amount is None:
            return None

        return max(
            Decimal("0.00"),
            self.billed_amount - self.owed_amount
        )

    @property
    def outstanding_dispute(self) -> Decimal | None:
        if self.overcharge is None:
            return None

        return max(
            Decimal("0.00"),
            self.overcharge - self.credit_received
        )
