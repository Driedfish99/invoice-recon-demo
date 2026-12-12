"""Read supplier invoice PDFs with pdfplumber and turn them into Invoice records.

Each supplier uses its own template, so the parser is data-driven: a small
``FormatSpec`` per layout says which labels to look for. Adding a fourth
supplier means adding one entry to ``FORMATS``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

import pdfplumber

from .models import Invoice


class ParseError(Exception):
    """Raised when a PDF cannot be recognised or a field cannot be read."""


@dataclass(frozen=True)
class FormatSpec:
    name: str
    signature: re.Pattern      # identifies the layout
    invoice_no: re.Pattern
    date: re.Pattern
    date_fmt: str
    vehicle: re.Pattern
    description: re.Pattern
    total: re.Pattern


_M = re.MULTILINE
_TITLES = {"invoice", "tax invoice", "repair invoice"}
_PLATE = r"([A-Z]{3}-\d{4})"
_MONEY = r"\$\s*([\d,]+\.\d{2})"

FORMATS = {
    # Format A: classic table invoice, ISO dates
    "A": FormatSpec(
        name="A",
        signature=re.compile(r"^Invoice No:", _M),
        invoice_no=re.compile(r"^Invoice No:\s*(\S+)", _M),
        date=re.compile(r"^Invoice Date:\s*(\d{4}-\d{2}-\d{2})", _M),
        date_fmt="%Y-%m-%d",
        vehicle=re.compile(r"^Vehicle:\s*" + _PLATE, _M),
        description=re.compile(r"^Work performed:\s*(.+)$", _M),
        total=re.compile(r"^TOTAL DUE\s*" + _MONEY, _M),
    ),
    # Format B: compact label/value sheet, "03 Oct 2026" dates
    "B": FormatSpec(
        name="B",
        signature=re.compile(r"^Inv #", _M),
        invoice_no=re.compile(r"^Inv #\s*(\S+)", _M),
        date=re.compile(r"^Date\s+(\d{1,2} [A-Za-z]{3} \d{4})", _M),
        date_fmt="%d %b %Y",
        vehicle=re.compile(r"^Unit No\.\s*" + _PLATE, _M),
        description=re.compile(r"^Job\s+(.+)$", _M),
        total=re.compile(r"^Total \(incl\. [\d.]+% tax\)\s*" + _MONEY, _M),
    ),
    # Format C: "tax invoice" statement, US-style MM/DD/YYYY dates
    "C": FormatSpec(
        name="C",
        signature=re.compile(r"^Document No\.", _M),
        invoice_no=re.compile(r"^Document No\.\s*(\S+)", _M),
        date=re.compile(r"^Issued\s+(\d{2}/\d{2}/\d{4})", _M),
        date_fmt="%m/%d/%Y",
        vehicle=re.compile(r"^Fleet #\s*" + _PLATE, _M),
        description=re.compile(r"^Service:\s*(.+)$", _M),
        total=re.compile(r"^Amount payable\s*" + _MONEY, _M),
    ),
}


def _first(pattern: re.Pattern, text: str, label: str) -> str:
    m = pattern.search(text)
    if not m:
        raise ParseError(f"could not find {label}")
    return m.group(1).strip()


def detect_format(text: str) -> Optional[FormatSpec]:
    for spec in FORMATS.values():
        if spec.signature.search(text):
            return spec
    return None


def parse_text(text: str, file: str = "") -> Invoice:
    """Parse the extracted text of one invoice."""
    spec = detect_format(text)
    if spec is None:
        raise ParseError("unrecognised invoice layout")

    # Vendor = first line that is not a generic document title ("INVOICE" etc.).
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    vendor = next((ln for ln in lines if ln.lower() not in _TITLES), "")

    raw_date = _first(spec.date, text, "invoice date")
    try:
        inv_date = datetime.strptime(raw_date, spec.date_fmt).date()
    except ValueError as exc:
        raise ParseError(f"bad date {raw_date!r}") from exc

    raw_total = _first(spec.total, text, "invoice total")
    try:
        amount = Decimal(raw_total.replace(",", ""))
    except InvalidOperation as exc:
        raise ParseError(f"bad amount {raw_total!r}") from exc

    return Invoice(
        file=file,
        invoice_no=_first(spec.invoice_no, text, "invoice number"),
        vendor=vendor,
        date=inv_date,
        vehicle=_first(spec.vehicle, text, "vehicle number"),
        description=_first(spec.description, text, "work description"),
        amount=amount,
        fmt=spec.name,
    )


def extract_text(path: Path) -> str:
    with pdfplumber.open(path) as pdf:
        return "\n".join((page.extract_text() or "") for page in pdf.pages)


def parse_pdf(path: Path) -> Invoice:
    return parse_text(extract_text(path), file=path.name)


def load_invoices(folder: Path):
    """Parse every PDF in ``folder``.

    Returns ``(invoices, failures)``; a file that cannot be parsed is reported
    in ``failures`` as ``(file name, reason)`` instead of stopping the run.
    """
    invoices, failures = [], []
    for path in sorted(Path(folder).glob("*.pdf")):
        try:
            invoices.append(parse_pdf(path))
        except ParseError as exc:
            failures.append((path.name, str(exc)))
        except Exception as exc:  # corrupt / encrypted / not really a PDF
            failures.append((path.name, f"{type(exc).__name__}: {exc}"))
    return invoices, failures
