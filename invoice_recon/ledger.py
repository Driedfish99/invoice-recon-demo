"""Load the maintenance ledger CSV."""
from __future__ import annotations

import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .models import LedgerRow

# Accepted header names (case-insensitive) for each logical column.
_ALIASES = {
    "vehicle": ("vehicle id", "vehicle", "vehicle no", "vehicle number", "plate"),
    "date": ("date", "service date", "repair date"),
    "description": ("description", "work", "work done", "repair"),
    "amount": ("amount", "cost", "total"),
}
_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%d %b %Y", "%Y/%m/%d")


def parse_date(value: str):
    value = value.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {value!r}")


def parse_amount(value: str) -> Decimal:
    cleaned = value.replace("$", "").replace(",", "").strip()
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"unrecognised amount {value!r}") from exc


def load_ledger(path: Path) -> list:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        header = {h.strip().lower(): h for h in (reader.fieldnames or [])}
        cols = {}
        for key, names in _ALIASES.items():
            found = next((header[n] for n in names if n in header), None)
            if found is None:
                raise ValueError(f"ledger is missing a '{key}' column (looked for {names})")
            cols[key] = found

        rows = []
        for rec in reader:
            i = reader.line_num                        # physical line = spreadsheet row (header = 1)
            if not any((v or "").strip() for v in rec.values()):
                continue                               # skip blank lines
            try:
                rows.append(LedgerRow(
                    row=i,
                    vehicle=rec[cols["vehicle"]].strip(),
                    date=parse_date(rec[cols["date"]]),
                    description=rec[cols["description"]].strip(),
                    amount=parse_amount(rec[cols["amount"]]),
                ))
            except ValueError as exc:
                raise ValueError(f"{Path(path).name} row {i}: {exc}") from exc
    return rows
