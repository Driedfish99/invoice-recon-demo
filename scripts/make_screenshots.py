"""Re-create the README screenshots.

    python scripts/make_screenshots.py

What it does
  1. runs the real pipeline (generate data -> reconcile -> pytest) and captures the console output
  2. renders four PNGs into screenshots/ with a headless browser (Playwright; uses an
     installed Edge or Chrome, so no browser download is needed):
        01_excel_summary.png     (only with --mock-excel) Summary sheet drawn from the .xlsx cells
        02_excel_mismatches.png  (only with --mock-excel) Amount Mismatch sheet, same way
        03_html_summary.png      output/reconciliation_summary.html (the real page)
        04_terminal_run.png      the captured console output

01/02 in the repo are real spreadsheet-app screenshots taken by hand; the --mock-excel
versions are drawn from the generated workbook's own cells, values and
styles (read back with openpyxl) and laid out as a spreadsheet-style grid. They are
not screenshots of Microsoft Excel itself.
"""
from __future__ import annotations

import html
import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "screenshots"
XLSX = ROOT / "output" / "reconciliation_report.xlsx"
HTML = ROOT / "output" / "reconciliation_summary.html"


# ------------------------------------------------------------------ terminal
def run(cmd):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    proc = subprocess.run([sys.executable, *cmd], cwd=ROOT, env=env, capture_output=True,
                          text=True, encoding="utf-8")
    return (proc.stdout + proc.stderr).replace("\r", "").rstrip()


def terminal_html() -> str:
    steps = [
        (["-m", "invoice_recon.generate_data"], "python -m invoice_recon.generate_data"),
        (["-m", "invoice_recon"], "python -m invoice_recon"),
        (["-m", "pytest", "-q"], "python -m pytest -q"),
    ]
    blocks = []
    for args, shown in steps:
        out = run(args)
        # generic prompt on purpose: do not leak the local checkout path into the screenshot
        blocks.append(f'<span class="p">PS invoice-recon-demo&gt;</span> '
                      f'<span class="c">{html.escape(shown)}</span>\n{html.escape(out)}\n')
    body = "\n".join(blocks)
    return f"""<!DOCTYPE html><meta charset="utf-8"><style>
body{{margin:0;background:#0f1117;padding:24px;}}
.win{{display:inline-block;background:#1b1e27;border-radius:10px;overflow:hidden;
     box-shadow:0 8px 28px rgba(0,0,0,.5);min-width:880px;}}
.bar{{background:#2a2e3a;color:#aab;font:12px 'Segoe UI',sans-serif;padding:8px 14px;}}
pre{{margin:0;padding:16px 20px;color:#d7dae0;font:13.5px/20px Consolas,'Cascadia Mono',monospace;}}
.p{{color:#7fd1a0}} .c{{color:#fff;font-weight:600}}
</style><div class="win"><div class="bar">Terminal</div><pre>{body}</pre></div>"""


# ---------------------------------------------------------------- excel grid
def _argb(color, default=None):
    rgb = getattr(color, "rgb", None)
    if isinstance(rgb, str) and len(rgb) == 8:
        return "#" + rgb[2:]
    return default


def _fmt(value, number_format):
    """Return (display text, css extras) following the cell's number format."""
    if value is None:
        return "", ""
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d"), ""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value), ""
    css = ""
    if "%" in number_format:
        return f"{value * 100:.1f}%", css
    if "#,##0.00" in number_format:
        if value < 0 and "Red" in number_format:
            css = "color:#c00000;"
        return f"{value:,.2f}", css
    if number_format == "0":
        return f"{value:.0f}", css
    return (f"{value:g}"), css


def sheet_html(ws, title_file: str, max_cols=None) -> str:
    ncols = max_cols or ws.max_column
    widths = []
    for i in range(1, ncols + 1):
        w = ws.column_dimensions[get_column_letter(i)].width or 8.43
        widths.append(int(w * 7 + 5))
    gridlines = ws.sheet_view.showGridLines is not False
    grid_css = "#d4d4d4" if gridlines else "transparent"

    head = "".join(f'<th style="width:{w}px">{get_column_letter(i + 1)}</th>' for i, w in enumerate(widths))
    rows_html = []
    for r in range(1, ws.max_row + 1):
        height = ws.row_dimensions[r].height
        cells = [f'<th class="rn">{r}</th>']
        for c in range(1, ncols + 1):
            cell = ws.cell(r, c)
            fill = cell.fill.fgColor if cell.fill and cell.fill.fill_type == "solid" else None
            bg = _argb(fill, "#ffffff") if fill is not None else "#ffffff"
            font = cell.font
            color = _argb(font.color, "#000000") if font and font.color else "#000000"
            text, extra = _fmt(cell.value, cell.number_format)
            is_num = isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool)
            align = cell.alignment.horizontal or ("right" if is_num else "left")
            if isinstance(cell.value, (datetime, date)):
                align = cell.alignment.horizontal or "right"
            border = ""
            if cell.border and cell.border.left and cell.border.left.style:
                border = "border:1px solid #d0d5dd;"
            style = (f"background:{bg};color:{color};text-align:{align};{border}{extra}"
                     f"{'font-weight:700;' if font and font.bold else ''}"
                     f"{'font-style:italic;' if font and font.italic else ''}"
                     f"{'font-size:%spx;' % round(font.size * 1.333) if font and font.size and font.size != 11 else ''}")
            wrap = "white-space:normal;" if cell.alignment.wrap_text else ""
            cells.append(f'<td style="{style}{wrap}">{html.escape(text)}</td>')
        rows_html.append(f'<tr style="height:{int((height or 15) * 1.333)}px">{"".join(cells)}</tr>')

    return f"""
<table class="grid"><thead><tr><th class="rn"></th>{head}</tr></thead>
<tbody>{"".join(rows_html)}</tbody></table>"""


def excel_html(sheet_name: str, max_cols=None) -> str:
    wb = load_workbook(XLSX)
    ws = wb[sheet_name]
    tabs = "".join(
        f'<span class="tab{" on" if n == sheet_name else ""}" '
        f'style="border-bottom-color:#{(wb[n].sheet_properties.tabColor.rgb[2:] if wb[n].sheet_properties.tabColor else "999999")}">'
        f'{html.escape(n)}</span>' for n in wb.sheetnames)
    grid = "#d4d4d4" if ws.sheet_view.showGridLines is not False else "transparent"
    return f"""<!DOCTYPE html><meta charset="utf-8"><style>
body{{margin:0;background:#e9ebee;padding:20px;font-family:'Segoe UI',Calibri,sans-serif;}}
.win{{display:inline-block;background:#fff;border:1px solid #b9bec7;box-shadow:0 4px 18px rgba(0,0,0,.18);}}
.title{{background:#217346;color:#fff;font-size:12px;padding:6px 12px;}}
table.grid{{border-collapse:collapse;table-layout:fixed;font-size:14.5px;}}
.grid th{{background:#f0f1f3;color:#555;font-weight:400;font-size:12px;border:1px solid #d4d4d4;height:20px;}}
.grid th.rn{{width:36px;}}
.grid td{{padding:0 5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
         border:1px solid {grid};vertical-align:middle;}}
.tabs{{background:#f0f1f3;border-top:1px solid #c6c9ce;padding:4px 8px 0;font-size:12.5px;display:flex;gap:2px;}}
.tab{{padding:4px 12px;color:#444;border-bottom:3px solid;background:#e3e5e8;}}
.tab.on{{background:#fff;font-weight:600;color:#111;}}
</style><div class="win"><div class="title">{XLSX.name}</div>
{sheet_html(wb[sheet_name], XLSX.name, max_cols)}
<div class="tabs">{tabs}</div></div>"""


# ------------------------------------------------------------------- driver
def main():
    SHOTS.mkdir(exist_ok=True)
    term = terminal_html()                      # also (re)creates data/ and output/
    (ROOT / "output" / "_terminal.html").write_text(term, encoding="utf-8")
    pages = {"04_terminal_run.png": (term, 1000)}
    if "--mock-excel" in sys.argv:      # off by default: 01/02 are real spreadsheet screenshots
        pages["01_excel_summary.png"] = (excel_html("Summary", max_cols=6), 1080)
        pages["02_excel_mismatches.png"] = (excel_html("Amount Mismatch"), 1680)
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="msedge")
        except Exception:
            browser = p.chromium.launch(channel="chrome")
        for name, (page_html, width) in pages.items():
            page = browser.new_page(viewport={"width": width, "height": 600}, device_scale_factor=2)
            page.set_content(page_html)
            page.locator(".win").screenshot(path=str(SHOTS / name))
            page.close()
            print("wrote", SHOTS / name)
        page = browser.new_page(viewport={"width": 1240, "height": 800}, device_scale_factor=2)
        page.goto(HTML.as_uri())
        page.screenshot(path=str(SHOTS / "03_html_summary.png"), full_page=True)
        print("wrote", SHOTS / "03_html_summary.png")
        browser.close()
    (ROOT / "output" / "_terminal.html").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
