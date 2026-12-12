"""Write the reconciliation result to an Excel workbook (openpyxl)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# One colour per category, reused in the HTML report.
CATEGORY_COLORS = {
    "matched": "2E7D5B",
    "amount_mismatch": "D9822B",
    "suspected": "3F6FB5",
    "missing": "C0392B",
    "duplicate": "7B5EA7",
    "ledger_only": "6B7280",
}
LABELS = {
    "matched": "Matched",
    "amount_mismatch": "Amount mismatch",
    "suspected": "Suspected (date +/- tolerance)",
    "missing": "Missing from ledger",
    "duplicate": "Duplicate invoice number",
    "ledger_only": "Ledger rows with no invoice",
}

HEADER_FILL = PatternFill("solid", fgColor="1F2A44")
HEADER_FONT = Font(bold=True, color="FFFFFF")
THIN = Side(style="thin", color="D0D5DD")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
MONEY = '#,##0.00;[Red]-#,##0.00'
DATE = "yyyy-mm-dd"


def _sheet(wb, title, color, headers, rows, widths, money_cols=(), date_cols=(), note_cols=()):
    ws = wb.create_sheet(title)
    ws.sheet_properties.tabColor = color
    ws.append(headers)
    for cell in ws[1]:
        cell.fill, cell.font, cell.border = HEADER_FILL, HEADER_FONT, BORDER
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 30
    for row in rows:
        ws.append(row)
    for r in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for cell in r:
            cell.border = BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=cell.column in note_cols)
            if cell.column in money_cols:
                cell.number_format = MONEY
            if cell.column in date_cols:
                cell.number_format = DATE
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"
    return ws


def _f(x):
    """Decimal -> float for Excel cells."""
    return float(x)


def write_workbook(result, path: Path, source_info: dict | None = None) -> Path:
    s = result.summary()
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.sheet_properties.tabColor = "1F2A44"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions["B"].width = 38
    ws.column_dimensions["C"].width = 12
    ws.column_dimensions["D"].width = 18
    ws.column_dimensions["E"].width = 16
    ws.column_dimensions["F"].width = 52

    ws["B2"] = "Invoice x Maintenance Ledger - Reconciliation Summary"
    ws["B2"].font = Font(size=16, bold=True, color="1F2A44")
    ws["B3"] = "Demo run on fictitious data (no real company, vendor or vehicle)"
    ws["B3"].font = Font(italic=True, color="6B7280")

    # --- run parameters
    r = 5
    ws.cell(r, 2, "Run details").font = Font(bold=True, size=12)
    info = [
        ("Generated", datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("Invoice PDFs read", s["invoice_files"]),
        ("Ledger rows read", s["ledger_rows"]),
        ("Date tolerance for 'suspected'", f"+/- {result.tolerance_days} days"),
        ("Description match threshold", f"{result.desc_threshold:.0%} word overlap"),
    ]
    if source_info:
        info += list(source_info.items())
    for label, value in info:
        r += 1
        ws.cell(r, 2, label).font = Font(color="475467")
        c = ws.cell(r, 3, value)
        c.alignment = Alignment(horizontal="left")

    # --- results table
    r += 2
    heads = ["Result", "Count", "Invoice value", "% of invoices", "What it means"]
    for i, h in enumerate(heads):
        c = ws.cell(r, 2 + i, h)
        c.fill, c.font, c.border = HEADER_FILL, HEADER_FONT, BORDER
        c.alignment = Alignment(horizontal="left" if i in (0, 4) else "right")
    meaning = {
        "matched": "Same vehicle, date and work; amounts agree",
        "amount_mismatch": "Same vehicle, date and work; amounts differ",
        "suspected": "Same work, ledger date 1-3 days off - needs a human look",
        "missing": "Invoice has no ledger entry - not recorded or not matched",
        "duplicate": "Invoice number already seen - risk of paying twice",
        "ledger_only": "Ledger entries no invoice supports (amount = ledger value)",
    }
    unique = s["unique_invoices"] or 1
    first_row = r + 1
    for key in ("matched", "amount_mismatch", "suspected", "missing", "duplicate", "ledger_only"):
        r += 1
        ckey = "duplicates" if key == "duplicate" else key
        count, value = s["counts"][ckey], s["values"][ckey]
        row = [LABELS[key], count, _f(value),
               (count / unique) if key not in ("duplicate", "ledger_only") else None, meaning[key]]
        for i, v in enumerate(row):
            c = ws.cell(r, 2 + i, v)
            c.border = BORDER
            c.alignment = Alignment(horizontal="left" if i in (0, 4) else "right")
        ws.cell(r, 2).font = Font(bold=True, color=CATEGORY_COLORS[key])
        ws.cell(r, 4).number_format = MONEY
        ws.cell(r, 5).number_format = "0.0%"
        if row[3] is None:
            ws.cell(r, 5, "n/a").font = Font(color="98A2B3")
    last_row = r

    # --- key figures
    r += 2
    ws.cell(r, 2, "Key figures").font = Font(bold=True, size=12)
    figures = [
        ("Unique invoices (duplicates excluded)", s["unique_invoices"], "0"),
        ("Total invoiced (unique)", _f(s["total_invoiced"]), MONEY),
        ("Strict match rate", s["match_rate"], "0.0%"),
        ("Net amount variance (invoice - ledger)", _f(s["net_amount_variance"]), MONEY),
        ("Gross amount variance (absolute)", _f(s["abs_amount_variance"]), MONEY),
        ("Value of duplicate invoices (double-pay risk)", _f(s["values"]["duplicates"]), MONEY),
    ]
    for label, value, fmt in figures:
        r += 1
        ws.cell(r, 2, label).font = Font(color="475467")
        c = ws.cell(r, 3, value)
        c.number_format = fmt
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="left")

    if result.unparsed:
        r += 2
        ws.cell(r, 2, "Files that could not be read").font = Font(bold=True, size=12, color="C0392B")
        for name, reason in result.unparsed:
            r += 1
            ws.cell(r, 2, name)
            ws.cell(r, 3, reason)

    # ----------------------------------------------------------- detail sheets
    _sheet(wb, "Matched", CATEGORY_COLORS["matched"],
           ["Invoice No", "Vendor", "Vehicle", "Date", "Invoice work description",
            "Invoice amount", "Ledger row", "Ledger description", "Ledger amount", "Source file"],
           [[f.invoice.invoice_no, f.invoice.vendor, f.invoice.vehicle, f.invoice.date,
             f.invoice.description, _f(f.invoice.amount), f.ledger.row, f.ledger.description,
             _f(f.ledger.amount), f.invoice.file] for f in result.matched],
           [13, 24, 11, 12, 38, 14, 10, 36, 14, 24], money_cols=(6, 9), date_cols=(4,))

    _sheet(wb, "Amount Mismatch", CATEGORY_COLORS["amount_mismatch"],
           ["Invoice No", "Vendor", "Vehicle", "Date", "Work description",
            "Invoice amount", "Ledger amount", "Difference (inv - ledger)", "Diff %",
            "Ledger row", "Source file", "Note"],
           [[f.invoice.invoice_no, f.invoice.vendor, f.invoice.vehicle, f.invoice.date,
             f.invoice.description, _f(f.invoice.amount), _f(f.ledger.amount), _f(f.amount_diff),
             _f(f.amount_diff / f.ledger.amount) if f.ledger.amount else None,
             f.ledger.row, f.invoice.file, f.note] for f in result.amount_mismatch],
           [13, 24, 11, 12, 38, 14, 14, 16, 9, 10, 24, 36], money_cols=(6, 7, 8), date_cols=(4,),
           note_cols=(12,))
    wsm = wb["Amount Mismatch"]
    for row in wsm.iter_rows(min_row=2, min_col=9, max_col=9):
        for c in row:
            c.number_format = "0.0%"

    _sheet(wb, "Missing in Ledger", CATEGORY_COLORS["missing"],
           ["Invoice No", "Vendor", "Vehicle", "Date", "Work description", "Invoice amount",
            "Source file", "Note"],
           [[f.invoice.invoice_no, f.invoice.vendor, f.invoice.vehicle, f.invoice.date,
             f.invoice.description, _f(f.invoice.amount), f.invoice.file, f.note]
            for f in result.missing],
           [13, 24, 11, 12, 38, 14, 24, 58], money_cols=(6,), date_cols=(4,), note_cols=(8,))

    _sheet(wb, "Suspected", CATEGORY_COLORS["suspected"],
           ["Invoice No", "Vendor", "Vehicle", "Invoice date", "Ledger date", "Days off (ledger - inv)",
            "Invoice work description", "Ledger description", "Invoice amount", "Ledger amount",
            "Difference", "Ledger row", "Source file"],
           [[f.invoice.invoice_no, f.invoice.vendor, f.invoice.vehicle, f.invoice.date, f.ledger.date,
             f.day_diff, f.invoice.description, f.ledger.description, _f(f.invoice.amount),
             _f(f.ledger.amount), _f(f.amount_diff), f.ledger.row, f.invoice.file]
            for f in result.suspected],
           [13, 24, 11, 13, 12, 14, 36, 34, 14, 14, 12, 10, 24],
           money_cols=(9, 10, 11), date_cols=(4, 5))

    _sheet(wb, "Duplicates", CATEGORY_COLORS["duplicate"],
           ["Invoice No", "Vendor", "Vehicle", "This invoice date", "Amount", "This file",
            "First seen in", "First invoice date", "First invoice status", "Note"],
           [[f.invoice.invoice_no, f.invoice.vendor, f.invoice.vehicle, f.invoice.date,
             _f(f.invoice.amount), f.invoice.file, f.duplicate_of.file, f.duplicate_of.date,
             LABELS.get(f.original_category, f.original_category), f.note]
            for f in result.duplicates],
           [13, 24, 11, 16, 14, 28, 24, 16, 20, 46], money_cols=(5,), date_cols=(4, 8), note_cols=(10,))

    _sheet(wb, "Ledger Only", CATEGORY_COLORS["ledger_only"],
           ["Ledger row", "Vehicle", "Date", "Description", "Amount", "Note"],
           [[r_.row, r_.vehicle, r_.date, r_.description, _f(r_.amount),
             "No invoice found for this ledger entry"] for r_ in result.ledger_only],
           [11, 11, 12, 40, 14, 40], money_cols=(5,), date_cols=(3,))

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
