"""Plain data containers shared by the parser, matcher and report writers."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional


@dataclass(frozen=True)
class Invoice:
    file: str              # PDF file name
    invoice_no: str
    vendor: str
    date: date
    vehicle: str
    description: str
    amount: Decimal        # invoice total, tax included
    fmt: str = ""          # which PDF layout was recognised


@dataclass(frozen=True)
class LedgerRow:
    row: int               # spreadsheet row number in the CSV (header = row 1)
    vehicle: str
    date: date
    description: str
    amount: Decimal


@dataclass
class Finding:
    """One invoice and (optionally) the ledger row it was paired with."""
    category: str          # matched | amount_mismatch | suspected | missing | duplicate
    invoice: Invoice
    ledger: Optional[LedgerRow] = None
    similarity: float = 0.0
    note: str = ""
    duplicate_of: Optional["Invoice"] = None
    original_category: str = ""

    @property
    def day_diff(self) -> Optional[int]:
        """Ledger date minus invoice date, in days."""
        if self.ledger is None:
            return None
        return (self.ledger.date - self.invoice.date).days

    @property
    def amount_diff(self) -> Optional[Decimal]:
        """Invoice amount minus ledger amount."""
        if self.ledger is None:
            return None
        return self.invoice.amount - self.ledger.amount


@dataclass
class ReconResult:
    matched: list = field(default_factory=list)
    amount_mismatch: list = field(default_factory=list)
    suspected: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    duplicates: list = field(default_factory=list)
    ledger_only: list = field(default_factory=list)      # LedgerRow objects
    unparsed: list = field(default_factory=list)         # (file name, reason)
    tolerance_days: int = 3
    desc_threshold: float = 0.6
    n_invoice_files: int = 0
    n_ledger_rows: int = 0

    @property
    def unique_invoices(self) -> int:
        return (len(self.matched) + len(self.amount_mismatch)
                + len(self.suspected) + len(self.missing))

    def all_findings(self):
        return (self.matched + self.amount_mismatch + self.suspected
                + self.missing + self.duplicates)

    def summary(self) -> dict:
        zero = Decimal("0.00")

        def total(items):
            return sum((f.invoice.amount for f in items), zero)

        unique = self.unique_invoices
        return {
            "invoice_files": self.n_invoice_files,
            "ledger_rows": self.n_ledger_rows,
            "unique_invoices": unique,
            "counts": {
                "matched": len(self.matched),
                "amount_mismatch": len(self.amount_mismatch),
                "suspected": len(self.suspected),
                "missing": len(self.missing),
                "duplicates": len(self.duplicates),
                "ledger_only": len(self.ledger_only),
            },
            "values": {
                "matched": total(self.matched),
                "amount_mismatch": total(self.amount_mismatch),
                "suspected": total(self.suspected),
                "missing": total(self.missing),
                "duplicates": total(self.duplicates),
                "ledger_only": sum((r.amount for r in self.ledger_only), zero),
            },
            "total_invoiced": (total(self.matched) + total(self.amount_mismatch)
                               + total(self.suspected) + total(self.missing)),
            "net_amount_variance": sum((f.amount_diff for f in self.amount_mismatch), zero),
            "abs_amount_variance": sum((abs(f.amount_diff) for f in self.amount_mismatch), zero),
            "match_rate": (len(self.matched) / unique) if unique else 0.0,
        }
