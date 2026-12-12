"""Generate a fully fictitious data set: supplier invoice PDFs + a maintenance ledger.

Every company, plate number and amount below is invented. Deliberate
discrepancies are planted so the reconciliation has something to find:

    19 invoices that agree with the ledger
     3 invoices whose amount differs from the ledger
     3 invoices whose ledger date is 1-3 days off
     2 invoices with no ledger entry at all
     1 invoice whose ledger entry is 5 days off (outside the window -> "missing")
     2 invoice numbers billed twice (extra PDFs)
     2 ledger rows with no invoice

The expected outcome of every invoice is written to data/expected_outcomes.csv
so the test-suite can check the reconciliation against ground truth.

Usage:  python -m invoice_recon.generate_data [--out data] [--seed 7]
"""
from __future__ import annotations

import argparse
import csv
import random
import shutil
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

BUYER = "Northwind Haulage Ltd"
TAX_RATE = Decimal("0.08")
FOOTER = "Sample document - fictitious data, created for a portfolio demo."

VENDORS = {
    "A": dict(name="Ridgeback Auto Repair", prefix="RB", rate=92,
              addr=("12 Example Lane", "Sampletown, ST 00000"), phone="Tel 555-0101"),
    "B": dict(name="Bluefin Truck Service", prefix="BF", rate=98,
              addr=("480 Placeholder Road", "Demoville, DV 11111"), phone="Tel 555-0102"),
    "C": dict(name="Granite Fleet Works", prefix="GF", rate=105,
              addr=("7 Testing Avenue", "Mockton, MK 22222"), phone="Tel 555-0103"),
}

VEHICLES = ["TKR-3041", "TKR-3042", "VNX-5120", "VNX-5121",
            "HLG-7788", "HLG-7790", "PQR-2209", "PQR-2214"]

# (invoice wording, wording a clerk might type into the ledger, parts range)
JOBS = [
    ("Brake pad replacement - front axle", "Front brake pads replaced", (180, 520)),
    ("Engine oil and filter change", "Oil & filter change", (70, 160)),
    ("Tire rotation and wheel balance", "Tire rotation and balancing", (0, 40)),
    ("Alternator replacement", "Alternator replaced", (260, 640)),
    ("Annual safety inspection", "Annual safety inspection", (0, 35)),
    ("Coolant system flush", "Coolant flush", (45, 110)),
    ("Battery replacement", "Battery replaced", (140, 330)),
    ("Air filter replacement", "Replace air filter", (35, 90)),
    ("Clutch adjustment", "Clutch adjusted", (0, 60)),
    ("Wiper and washer pump repair", "Wiper washer pump repair", (30, 120)),
    ("Rear suspension bushing replacement", "Rear suspension bushings replaced", (150, 410)),
    ("Fuel filter replacement", "Fuel filter replaced", (50, 140)),
]


def money(x) -> Decimal:
    return Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fmt_money(x: Decimal) -> str:
    return f"${x:,.2f}"


@dataclass
class Plan:
    fmt: str
    invoice_no: str
    vehicle: str
    day: date
    job: int
    hours: Decimal
    parts: Decimal
    supplies: Decimal
    role: str                       # clean | amount | date | missing_none | missing_far
    detail: str = ""
    dup_of: str = ""                # invoice file this PDF re-bills, if any
    file: str = ""
    ledger: dict = field(default_factory=dict)   # {} = no ledger row

    @property
    def vendor(self):
        return VENDORS[self.fmt]

    @property
    def labour(self) -> Decimal:
        return money(self.hours * self.vendor["rate"])

    @property
    def subtotal(self) -> Decimal:
        return self.parts + self.labour + self.supplies

    @property
    def tax(self) -> Decimal:
        return money(self.subtotal * TAX_RATE)

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.tax

    @property
    def description(self) -> str:
        return JOBS[self.job][0]


# --------------------------------------------------------------------------
# PDF layouts (one per supplier)
# --------------------------------------------------------------------------
def _footer(c, vendor):
    c.setFont("Helvetica-Oblique", 7.5)
    c.setFillColor(colors.grey)
    c.drawString(50, 40, FOOTER)
    c.setFillColor(colors.black)


def draw_format_a(c, p: Plan):
    v = p.vendor
    c.setFont("Helvetica-Bold", 20)
    c.drawString(50, 735, v["name"])
    c.setFont("Helvetica", 9)
    for i, line in enumerate((*v["addr"], v["phone"])):
        c.drawString(50, 720 - 12 * i, line)
    c.setFont("Helvetica-Bold", 24)
    c.setFillColor(colors.HexColor("#555555"))
    c.drawRightString(562, 735, "INVOICE")
    c.setFillColor(colors.black)

    c.setFont("Helvetica", 10.5)
    rows = [
        f"Invoice No: {p.invoice_no}",
        f"Invoice Date: {p.day.isoformat()}",
        f"Bill To: {BUYER}",
        f"Vehicle: {p.vehicle}",
        f"Work performed: {p.description}",
    ]
    for i, text in enumerate(rows):
        c.drawString(50, 660 - 17 * i, text)

    # table
    top = 550
    c.setFillColor(colors.HexColor("#e6e6e6"))
    c.rect(50, top, 512, 20, stroke=0, fill=1)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(58, top + 6, "Description")
    c.drawRightString(380, top + 6, "Qty")
    c.drawRightString(460, top + 6, "Rate")
    c.drawRightString(554, top + 6, "Amount")
    c.setFont("Helvetica", 10)
    lines = [
        ("Parts and materials", "1", "", p.parts),
        ("Labour", f"{p.hours} h", f"{p.vendor['rate']:.2f}", p.labour),
        ("Shop supplies", "1", "", p.supplies),
    ]
    y = top - 18
    for desc, qty, rate, amt in lines:
        c.drawString(58, y, desc)
        c.drawRightString(380, y, qty)
        c.drawRightString(460, y, rate)
        c.drawRightString(554, y, fmt_money(amt))
        y -= 18
    c.line(50, y + 10, 562, y + 10)
    y -= 8
    c.drawRightString(460, y, "Subtotal")
    c.drawRightString(554, y, fmt_money(p.subtotal))
    y -= 16
    c.drawRightString(460, y, "Tax (8%)")
    c.drawRightString(554, y, fmt_money(p.tax))
    y -= 24
    c.setFont("Helvetica-Bold", 12)
    c.drawString(350, y, "TOTAL DUE")
    c.drawRightString(554, y, fmt_money(p.total))
    c.setFont("Helvetica", 9)
    c.drawString(50, y - 40, "Payment terms: net 30 days.")
    _footer(c, v)


def draw_format_b(c, p: Plan):
    v = p.vendor
    c.setFillColor(colors.HexColor("#0b4f6c"))
    c.rect(0, 700, 612, 92, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 22)
    c.drawString(50, 750, v["name"])
    c.setFont("Helvetica", 11)
    c.drawString(50, 730, "Repair Invoice")
    c.setFillColor(colors.black)

    rows = [
        ("Inv #", p.invoice_no),
        ("Date", p.day.strftime("%d %b %Y")),
        ("Customer", BUYER),
        ("Unit No.", p.vehicle),
        ("Job", p.description),
        ("Labour", fmt_money(p.labour)),
        ("Parts", fmt_money(p.parts + p.supplies)),
        ("Total (incl. 8% tax)", fmt_money(p.total)),
    ]
    y = 650
    for i, (label, value) in enumerate(rows):
        last = i == len(rows) - 1
        if last:
            c.setFillColor(colors.HexColor("#dff1f7"))
            c.rect(50, y - 6, 512, 24, stroke=0, fill=1)
            c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 10.5)
        c.drawString(58, y, label)
        c.setFont("Helvetica-Bold" if last else "Helvetica", 10.5)
        # label and value are separate x positions on the same baseline
        c.drawString(200 if not last else 230, y, value)
        c.setStrokeColor(colors.HexColor("#c8d6dc"))
        c.line(50, y - 8, 562, y - 8)
        y -= 28
    c.setStrokeColor(colors.black)
    c.setFont("Helvetica", 9)
    c.drawString(50, y - 10, f"{v['addr'][0]}, {v['addr'][1]}  |  {v['phone']}")
    _footer(c, v)


def draw_format_c(c, p: Plan):
    v = p.vendor
    c.setFont("Times-Bold", 21)
    c.drawString(50, 740, v["name"])
    c.setFont("Times-Roman", 10)
    c.drawString(50, 725, f"{v['addr'][0]}, {v['addr'][1]}")
    c.setFont("Times-Bold", 16)
    c.drawString(50, 690, "TAX INVOICE")
    c.setLineWidth(1.2)
    c.line(50, 682, 562, 682)

    c.setFont("Times-Roman", 11)
    rows = [
        f"Document No. {p.invoice_no}",
        f"Issued {p.day.strftime('%m/%d/%Y')}",
        f"Customer {BUYER}",
        f"Fleet # {p.vehicle}",
        f"Service: {p.description}",
    ]
    for i, text in enumerate(rows):
        c.drawString(50, 660 - 18 * i, text)

    y = 540
    c.setFont("Times-Bold", 11)
    c.drawString(50, y, "Item")
    c.drawRightString(554, y, "Charge")
    c.line(50, y - 5, 562, y - 5)
    c.setFont("Times-Roman", 11)
    y -= 22
    for label, amt in (("Parts", p.parts),
                       (f"Labour ({p.hours} hrs @ {p.vendor['rate']:.2f})", p.labour),
                       ("Consumables", p.supplies),
                       ("Subtotal", p.subtotal),
                       ("Sales tax (8%)", p.tax)):
        c.drawString(50, y, label)
        c.drawRightString(554, y, fmt_money(amt))
        y -= 18
    c.line(300, y + 8, 562, y + 8)
    y -= 8
    c.setFont("Times-Bold", 12.5)
    c.drawString(300, y, "Amount payable")
    c.drawRightString(554, y, fmt_money(p.total))
    _footer(c, v)


DRAWERS = {"A": draw_format_a, "B": draw_format_b, "C": draw_format_c}


def write_pdf(path: Path, p: Plan):
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setTitle(f"Invoice {p.invoice_no}")
    c.setAuthor(p.vendor["name"])
    DRAWERS[p.fmt](c, p)
    c.showPage()
    c.save()


# --------------------------------------------------------------------------
# Scenario construction
# --------------------------------------------------------------------------
def build_plans(rng: random.Random):
    roles = ["clean"] * 19 + ["amount"] * 3 + ["date"] * 3 + ["missing_none"] * 2 + ["missing_far"]
    rng.shuffle(roles)

    used_pairs, used_numbers, plans = set(), set(), []
    start = date(2026, 9, 1)
    for role in roles:
        while True:                                  # unique (vehicle, job) pair
            vehicle, job = rng.choice(VEHICLES), rng.randrange(len(JOBS))
            if (vehicle, job) not in used_pairs:
                used_pairs.add((vehicle, job))
                break
        fmt = rng.choice("ABC")
        while True:
            number = f"{VENDORS[fmt]['prefix']}-{rng.randint(1000, 9999)}"
            if number not in used_numbers:
                used_numbers.add(number)
                break
        day = start + timedelta(days=rng.randrange(0, 90))
        lo, hi = JOBS[job][2]
        plans.append(Plan(
            fmt=fmt, invoice_no=number, vehicle=vehicle, day=day, job=job,
            hours=Decimal(rng.choice([1, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6])).quantize(Decimal("0.1")),
            parts=money(rng.randint(lo * 100, hi * 100) / 100),
            supplies=money(rng.randint(1500, 4500) / 100),
            role=role,
        ))
        plans[-1].file = f"{number}.pdf"

    # ---- ledger rows for each invoice, according to its role ----
    amount_cases = iter(["tax", "short", "over"])
    date_shifts = iter([-1, 2, -3])
    for i, p in enumerate(plans):
        ledger_desc = p.description
        if p.role == "clean":
            if i % 3 == 0:                               # clerk's own wording
                ledger_desc = JOBS[p.job][1]
            p.ledger = dict(day=p.day, desc=ledger_desc, amount=p.total)
        elif p.role == "amount":
            case = next(amount_cases)
            if case == "tax":
                amt, p.detail = p.total - p.tax, "Ledger recorded the amount before tax"
            elif case == "short":
                amt, p.detail = p.total - Decimal("150.00"), "Ledger is 150.00 lower than invoice"
            else:
                amt, p.detail = p.total + Decimal("75.00"), "Ledger is 75.00 higher than invoice"
            p.ledger = dict(day=p.day, desc=p.description, amount=amt)
        elif p.role == "date":
            shift = next(date_shifts)
            p.detail = f"Ledger date is {shift:+d} day(s) from invoice date"
            p.ledger = dict(day=p.day + timedelta(days=shift), desc=ledger_desc, amount=p.total)
        elif p.role == "missing_far":
            p.detail = "Ledger row exists but is 5 days away (outside the window)"
            p.ledger = dict(day=p.day + timedelta(days=5), desc=p.description, amount=p.total)
        else:
            p.detail = "No ledger entry"

    # ---- two re-billed invoices (same number, extra PDF), from different vendors ----
    dups, seen_fmt = [], set()
    for p in plans:
        if p.role == "clean" and p.fmt not in seen_fmt and len(dups) < 2:
            seen_fmt.add(p.fmt)
            copy = Plan(**{**p.__dict__, "ledger": {}, "role": "duplicate"})
            copy.day = p.day + timedelta(days=0 if not dups else 7)
            copy.file = f"{p.invoice_no}_reissue.pdf"
            copy.dup_of = p.file
            copy.detail = f"Invoice number {p.invoice_no} billed again"
            dups.append(copy)
    plans.extend(dups)

    # ---- two ledger rows with no invoice behind them ----
    extra = []
    while len(extra) < 2:
        vehicle, job = rng.choice(VEHICLES), rng.randrange(len(JOBS))
        if (vehicle, job) in used_pairs:
            continue
        used_pairs.add((vehicle, job))
        lo, hi = JOBS[job][2]
        extra.append(dict(vehicle=vehicle, day=start + timedelta(days=rng.randrange(0, 90)),
                          desc=JOBS[job][0], amount=money(rng.randint((lo + 80) * 100, (hi + 300) * 100) / 100)))
    return plans, extra


def generate(out_dir: Path, seed: int = 7) -> dict:
    out_dir = Path(out_dir)
    inv_dir = out_dir / "invoices"
    if inv_dir.exists():
        shutil.rmtree(inv_dir)
    inv_dir.mkdir(parents=True)

    plans, extra = build_plans(random.Random(seed))
    for p in plans:
        write_pdf(inv_dir / p.file, p)

    ledger = [(p.vehicle, p.ledger["day"], p.ledger["desc"], p.ledger["amount"]) for p in plans if p.ledger]
    ledger += [(e["vehicle"], e["day"], e["desc"], e["amount"]) for e in extra]
    ledger.sort(key=lambda r: (r[1], r[0]))
    with open(out_dir / "maintenance_ledger.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Vehicle ID", "Date", "Description", "Amount"])
        for vehicle, day, desc, amount in ledger:
            w.writerow([vehicle, day.isoformat(), desc, f"{amount:.2f}"])

    category = {"clean": "matched", "amount": "amount_mismatch", "date": "suspected",
                "missing_none": "missing", "missing_far": "missing", "duplicate": "duplicate"}
    with open(out_dir / "expected_outcomes.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["file", "invoice_no", "vehicle", "invoice_date", "expected_category", "detail"])
        for p in sorted(plans, key=lambda p: p.file):
            w.writerow([p.file, p.invoice_no, p.vehicle, p.day.isoformat(), category[p.role], p.detail])

    return {"invoices": len(plans), "ledger_rows": len(ledger)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="data", help="output folder (default: data)")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)
    stats = generate(Path(args.out), args.seed)
    print(f"Wrote {stats['invoices']} invoice PDFs to {args.out}/invoices/")
    print(f"Wrote {stats['ledger_rows']} ledger rows to {args.out}/maintenance_ledger.csv")
    print(f"Wrote ground truth to {args.out}/expected_outcomes.csv")


if __name__ == "__main__":
    main()
