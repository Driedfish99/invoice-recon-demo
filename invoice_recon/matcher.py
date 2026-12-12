"""Reconcile parsed invoices against the maintenance ledger.

Matching key: vehicle number + date + work description.

* Same vehicle, same date, similar description  -> strict match
    - amounts equal      -> "matched"
    - amounts differ     -> "amount_mismatch"
* Same vehicle, similar description, date 1..N days apart -> "suspected"
* Nothing in the ledger                                    -> "missing"
* Same invoice number billed again                         -> "duplicate"
  (kept out of matching so one ledger row is never consumed twice)

Strict (same-day) pairs are assigned first, so a suspected pairing can never
steal a ledger row that a same-day invoice would have matched.
"""
from __future__ import annotations

import re
from decimal import Decimal

from .models import Finding, ReconResult

_STOPWORDS = {"and", "the", "of", "a", "an", "for", "to", "with", "-", "&"}
_SUFFIXES = ("ments", "ment", "ings", "ing", "ed", "es", "s")


def norm_vehicle(value: str) -> str:
    """'tkr 3041' / 'TKR-3041' -> 'TKR3041'."""
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def _stem(word: str) -> str:
    if len(word) > 3:
        for suf in _SUFFIXES:
            if word.endswith(suf) and len(word) - len(suf) >= 3:
                word = word[: -len(suf)]
                break
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def description_tokens(text: str) -> frozenset:
    words = re.findall(r"[a-z0-9]+", text.lower().replace("&", " and "))
    return frozenset(_stem(w) for w in words if w not in _STOPWORDS)


def description_similarity(a: str, b: str) -> float:
    """Jaccard overlap of stemmed word sets (0..1).

    Word-set overlap is used rather than character similarity on purpose:
    'Air filter replacement' and 'Fuel filter replacement' look alike
    character-by-character but are different jobs.
    """
    ta, tb = description_tokens(a), description_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _same_amount(a: Decimal, b: Decimal, tol: Decimal) -> bool:
    return abs(a - b) <= tol


def reconcile(invoices, ledger, tolerance_days: int = 3, desc_threshold: float = 0.6,
              amount_tolerance: Decimal = Decimal("0.01")) -> ReconResult:
    result = ReconResult(tolerance_days=tolerance_days, desc_threshold=desc_threshold,
                         n_invoice_files=len(invoices), n_ledger_rows=len(ledger))

    # ---- 1. duplicates: same vendor + invoice number seen more than once ----
    ordered = sorted(invoices, key=lambda i: (i.date, i.file))
    first_seen, active, dups = {}, [], []
    for inv in ordered:
        key = (inv.vendor.lower(), inv.invoice_no.upper())
        if key in first_seen:
            dups.append((inv, first_seen[key]))
        else:
            first_seen[key] = inv
            active.append(inv)

    available = list(ledger)
    pairing = {}                                   # invoice file -> Finding

    def candidates(inv, day_filter):
        out = []
        for row in available:
            if norm_vehicle(row.vehicle) != norm_vehicle(inv.vehicle):
                continue
            if not day_filter(abs((row.date - inv.date).days)):
                continue
            sim = description_similarity(inv.description, row.description)
            if sim >= desc_threshold:
                out.append((row, sim))
        return out

    # ---- 2. strict pass: same day ----
    # Equal-amount pairs first, then same-day pairs whose amounts differ.
    for need_equal in (True, False):
        for inv in active:
            if inv.file in pairing:
                continue
            cands = candidates(inv, lambda d: d == 0)
            if need_equal:
                cands = [c for c in cands if _same_amount(inv.amount, c[0].amount, amount_tolerance)]
            if not cands:
                continue
            row, sim = max(cands, key=lambda c: c[1])
            available.remove(row)
            equal = _same_amount(inv.amount, row.amount, amount_tolerance)
            pairing[inv.file] = Finding(
                category="matched" if equal else "amount_mismatch",
                invoice=inv, ledger=row, similarity=sim,
                note="" if equal else _amount_note(inv.amount, row.amount),
            )

    # ---- 3. fuzzy pass: 1..tolerance days apart ----
    for inv in active:
        if inv.file in pairing:
            continue
        cands = candidates(inv, lambda d: 1 <= d <= tolerance_days)
        if not cands:
            continue
        row, sim = min(cands, key=lambda c: (abs((c[0].date - inv.date).days), -c[1]))
        available.remove(row)
        gap = (row.date - inv.date).days
        note = f"Ledger date is {abs(gap)} day{'s' if abs(gap) != 1 else ''} {'after' if gap > 0 else 'before'} invoice date"
        if not _same_amount(inv.amount, row.amount, amount_tolerance):
            note += "; " + _amount_note(inv.amount, row.amount)
        pairing[inv.file] = Finding(category="suspected", invoice=inv, ledger=row,
                                    similarity=sim, note=note)

    # ---- 4. leftovers: invoices with no ledger entry ----
    for inv in active:
        if inv.file in pairing:
            continue
        pairing[inv.file] = Finding(category="missing", invoice=inv,
                                    note=_missing_note(inv, available, desc_threshold, tolerance_days))

    # ---- 5. sort into buckets (invoice date order) ----
    buckets = {"matched": result.matched, "amount_mismatch": result.amount_mismatch,
               "suspected": result.suspected, "missing": result.missing}
    for inv in active:
        f = pairing[inv.file]
        buckets[f.category].append(f)

    for inv, original in dups:
        orig_cat = pairing[original.file].category
        same_amt = _same_amount(inv.amount, original.amount, amount_tolerance)
        result.duplicates.append(Finding(
            category="duplicate", invoice=inv, duplicate_of=original, original_category=orig_cat,
            note=("Same invoice number and amount billed again" if same_amt
                  else "Same invoice number billed again with a different amount"),
        ))

    result.ledger_only = sorted(available, key=lambda r: (r.date, r.row))
    return result


def _amount_note(inv_amt: Decimal, led_amt: Decimal) -> str:
    diff = inv_amt - led_amt
    direction = "higher" if diff > 0 else "lower"
    return f"Invoice is {abs(diff):,.2f} {direction} than ledger"


def _missing_note(inv, available, desc_threshold, tolerance_days) -> str:
    """Say whether a near-miss exists just outside the tolerance window."""
    near = []
    for row in available:
        if norm_vehicle(row.vehicle) == norm_vehicle(inv.vehicle):
            if description_similarity(inv.description, row.description) >= desc_threshold:
                near.append((abs((row.date - inv.date).days), row))
    if not near:
        return "No ledger entry for this vehicle and work"
    gap, row = min(near, key=lambda t: t[0])
    return (f"Closest ledger row {row.row} is {gap} days away, "
            f"outside the +/-{tolerance_days}-day window")
