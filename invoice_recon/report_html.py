"""Single-file HTML summary (stat cards + difference lists), easy to screenshot."""
from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path

from .report_xlsx import CATEGORY_COLORS, LABELS


def _m(x) -> str:
    return f"{x:,.2f}"


def _signed(x) -> str:
    return f"{x:+,.2f}"


def _table(headers, rows, num_cols=()):
    head = "".join(f'<th class="{"num" if i in num_cols else ""}">{escape(h)}</th>'
                   for i, h in enumerate(headers))
    body = []
    for row in rows:
        cells = "".join(f'<td class="{"num" if i in num_cols else ""}">{c}</td>'
                        for i, c in enumerate(row))
        body.append(f"<tr>{cells}</tr>")
    return f'<table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def _section(key, title, blurb, table_html, count):
    color = CATEGORY_COLORS[key]
    return f"""
<section>
  <h2><span class="dot" style="background:#{color}"></span>{escape(title)}
      <span class="badge" style="background:#{color}1a;color:#{color}">{count}</span></h2>
  <p class="blurb">{escape(blurb)}</p>
  {table_html if count else '<p class="empty">Nothing to report.</p>'}
</section>"""


def render_html(result) -> str:
    s = result.summary()
    c, v = s["counts"], s["values"]
    unique = s["unique_invoices"] or 1
    e = escape

    cards = [
        ("Invoices read", f'{s["invoice_files"]}', f'{s["unique_invoices"]} unique + {c["duplicates"]} duplicate', "1F2A44"),
        ("Matched", f'{c["matched"]}', f'{s["match_rate"]:.0%} of unique invoices', CATEGORY_COLORS["matched"]),
        ("Amount mismatch", f'{c["amount_mismatch"]}', f'net {_signed(s["net_amount_variance"])} vs ledger', CATEGORY_COLORS["amount_mismatch"]),
        ("Suspected", f'{c["suspected"]}', f'date within +/-{result.tolerance_days} days', CATEGORY_COLORS["suspected"]),
        ("Missing from ledger", f'{c["missing"]}', f'${_m(v["missing"])} unrecorded', CATEGORY_COLORS["missing"]),
        ("Duplicates", f'{c["duplicates"]}', f'${_m(v["duplicates"])} double-pay risk', CATEGORY_COLORS["duplicate"]),
    ]
    cards_html = "".join(
        f'<div class="card" style="border-top-color:#{col}"><div class="k">{e(k)}</div>'
        f'<div class="n">{e(n)}</div><div class="s">{e(sub)}</div></div>'
        for k, n, sub, col in cards)

    # proportion bar over unique invoices
    segs = [("matched", c["matched"]), ("amount_mismatch", c["amount_mismatch"]),
            ("suspected", c["suspected"]), ("missing", c["missing"])]
    bar = "".join(
        f'<div class="seg" style="width:{n / unique * 100:.2f}%;background:#{CATEGORY_COLORS[k]}" '
        f'title="{e(LABELS[k])}: {n}">{n if n else ""}</div>' for k, n in segs if n)
    legend = "".join(
        f'<span><i style="background:#{CATEGORY_COLORS[k]}"></i>{e(LABELS[k])} ({n})</span>' for k, n in segs)

    sec = []
    sec.append(_section(
        "amount_mismatch", "Amount mismatches", "Same vehicle, date and work - but the totals differ.",
        _table(["Invoice", "Vendor", "Vehicle", "Date", "Work", "Invoice", "Ledger", "Difference"],
               [[e(f.invoice.invoice_no), e(f.invoice.vendor), e(f.invoice.vehicle), f.invoice.date.isoformat(),
                 e(f.invoice.description), _m(f.invoice.amount), _m(f.ledger.amount),
                 f'<b class="neg">{_signed(f.amount_diff)}</b>'] for f in result.amount_mismatch],
               num_cols=(5, 6, 7)), len(result.amount_mismatch)))
    sec.append(_section(
        "missing", "Invoices missing from the ledger", "No ledger entry within the date window for this vehicle and work.",
        _table(["Invoice", "Vendor", "Vehicle", "Date", "Work", "Amount", "Note"],
               [[e(f.invoice.invoice_no), e(f.invoice.vendor), e(f.invoice.vehicle), f.invoice.date.isoformat(),
                 e(f.invoice.description), _m(f.invoice.amount), e(f.note)] for f in result.missing],
               num_cols=(5,)), len(result.missing)))
    sec.append(_section(
        "suspected", "Suspected matches", f"Same vehicle and work, but the ledger date is 1-{result.tolerance_days} days off.",
        _table(["Invoice", "Vendor", "Vehicle", "Invoice date", "Ledger date", "Days off", "Work", "Amount"],
               [[e(f.invoice.invoice_no), e(f.invoice.vendor), e(f.invoice.vehicle), f.invoice.date.isoformat(),
                 f.ledger.date.isoformat(), f"{f.day_diff:+d}", e(f.invoice.description), _m(f.invoice.amount)]
                for f in result.suspected], num_cols=(5, 7)), len(result.suspected)))
    sec.append(_section(
        "duplicate", "Duplicate invoice numbers", "Same invoice number received more than once - hold payment on the copy.",
        _table(["Invoice", "Vendor", "Vehicle", "Amount", "Duplicate file", "First seen in", "First invoice status"],
               [[e(f.invoice.invoice_no), e(f.invoice.vendor), e(f.invoice.vehicle), _m(f.invoice.amount),
                 e(f.invoice.file), e(f.duplicate_of.file), e(LABELS.get(f.original_category, ""))]
                for f in result.duplicates], num_cols=(3,)), len(result.duplicates)))
    sec.append(_section(
        "ledger_only", "Ledger rows with no invoice", "Recorded in the maintenance ledger, but no supplier invoice supports them.",
        _table(["Ledger row", "Vehicle", "Date", "Description", "Amount"],
               [[str(r.row), e(r.vehicle), r.date.isoformat(), e(r.description), _m(r.amount)]
                for r in result.ledger_only], num_cols=(4,)), len(result.ledger_only)))

    unparsed = ""
    if result.unparsed:
        items = "".join(f"<li>{e(n)} - {e(why)}</li>" for n, why in result.unparsed)
        unparsed = f'<section><h2>Files that could not be read</h2><ul>{items}</ul></section>'

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Invoice x Ledger Reconciliation</title>
<style>
  :root {{ --ink:#1b2437; --muted:#667085; --line:#e4e7ec; --bg:#f6f7f9; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--ink);
         font:14px/1.45 "Segoe UI", system-ui, -apple-system, Roboto, Arial, sans-serif; }}
  .wrap {{ max-width:1120px; margin:0 auto; padding:32px 24px 48px; }}
  header h1 {{ margin:0; font-size:24px; letter-spacing:-.01em; }}
  header p {{ margin:4px 0 0; color:var(--muted); }}
  .cards {{ display:grid; grid-template-columns:repeat(6,1fr); gap:12px; margin:24px 0 20px; }}
  .card {{ background:#fff; border:1px solid var(--line); border-top:4px solid; border-radius:8px; padding:12px 14px; }}
  .card .k {{ font-size:12px; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }}
  .card .n {{ font-size:32px; font-weight:700; line-height:1.15; margin:2px 0; }}
  .card .s {{ font-size:12px; color:var(--muted); }}
  .panel {{ background:#fff; border:1px solid var(--line); border-radius:8px; padding:16px 18px; }}
  .bar {{ display:flex; height:30px; border-radius:6px; overflow:hidden; margin:8px 0 10px; }}
  .seg {{ color:#fff; font-weight:600; display:flex; align-items:center; justify-content:center; font-size:13px; }}
  .legend {{ display:flex; flex-wrap:wrap; gap:6px 18px; color:var(--muted); font-size:12.5px; }}
  .legend i {{ display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; }}
  section {{ background:#fff; border:1px solid var(--line); border-radius:8px; padding:16px 18px 6px; margin-top:16px; }}
  h2 {{ font-size:16px; margin:0 0 2px; display:flex; align-items:center; gap:8px; }}
  .dot {{ width:10px; height:10px; border-radius:50%; display:inline-block; }}
  .badge {{ font-size:12px; font-weight:700; padding:1px 9px; border-radius:999px; }}
  .blurb {{ margin:0 0 10px; color:var(--muted); }}
  .empty {{ color:var(--muted); font-style:italic; }}
  table {{ width:100%; border-collapse:collapse; margin-bottom:10px; font-size:13px; }}
  th {{ text-align:left; font-size:11.5px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted);
       border-bottom:2px solid var(--line); padding:6px 8px; white-space:nowrap; }}
  td {{ padding:7px 8px; border-bottom:1px solid var(--line); vertical-align:top; }}
  tr:last-child td {{ border-bottom:0; }}
  .num {{ text-align:right; font-variant-numeric:tabular-nums; }}
  .neg {{ color:#b42318; }}
  footer {{ margin-top:22px; color:var(--muted); font-size:12px; }}
  @media (max-width:900px) {{ .cards {{ grid-template-columns:repeat(2,1fr); }} }}
</style></head>
<body><div class="wrap">
<header>
  <h1>Invoice &times; Maintenance Ledger Reconciliation</h1>
  <p>{s["invoice_files"]} supplier invoices checked against {s["ledger_rows"]} ledger rows
     &middot; total invoiced ${_m(s["total_invoiced"])} &middot; generated {stamp}</p>
</header>
<div class="cards">{cards_html}</div>
<div class="panel">
  <b>Outcome of the {s["unique_invoices"]} unique invoices</b>
  <div class="bar">{bar}</div>
  <div class="legend">{legend}</div>
</div>
{"".join(sec)}
{unparsed}
<footer>Demo on fictitious data. Matching key: vehicle number + date + work description
(same day = strict; &plusmn;{result.tolerance_days} days = suspected).</footer>
</div></body></html>
"""


def write_html(result, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html(result), encoding="utf-8")
    return path
