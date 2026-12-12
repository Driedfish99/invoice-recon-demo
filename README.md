# Invoice × Maintenance Ledger Auto-Reconciliation

Reconcile supplier repair invoices (PDF) against a fleet maintenance ledger (CSV) and get an Excel
report plus a one-page HTML summary that flags what needs a human look.

> **All data is fictitious.** Company names, suppliers, vehicle numbers, addresses, phone numbers
> and amounts are invented by `invoice_recon/generate_data.py`. No real company or personal data is
> used anywhere in this project, and any resemblance to a real business is coincidental.

![HTML summary](screenshots/03_html_summary.png)

## The problem

A fleet operator receives repair invoices from several garages, each in its own PDF layout, and
separately keeps a maintenance ledger. At month end someone compares them by hand, which is slow
and error-prone. The usual findings:

- the invoice total and the ledger amount disagree (tax left out, a surcharge missed, a typo)
- an invoice has no ledger entry at all
- the ledger date is a day or two off the invoice date, so a naive exact join misses it
- the same invoice number arrives twice, so it risks being paid twice

## Features

- **PDF parsing** with `pdfplumber`. Each supplier layout is described by a small `FormatSpec`
  (labels and date format), so adding a supplier is one dictionary entry. A PDF that cannot be read
  is reported in the summary instead of stopping the run.
- **Tolerant ledger loader** (Vehicle ID, Date, Description, Amount): copes with different header
  names, date formats and `$` / thousands separators.
- **Matching on vehicle number + date + work description:**

  | Condition | Result |
  |---|---|
  | same vehicle, same day, similar work, amounts equal | **Matched** |
  | same vehicle, same day, similar work, amounts differ | **Amount mismatch** |
  | same vehicle, similar work, date 1–3 days apart | **Suspected** (flagged for a human) |
  | nothing within the window | **Missing from ledger** (with a hint if a near-miss exists just outside the window) |
  | invoice number already seen for that vendor | **Duplicate** (kept out of matching) |
  | ledger row no invoice claimed | **Ledger only** (bonus sheet) |

  Same-day pairs are assigned first, so a "suspected" pairing can never steal a ledger row that a
  same-day invoice should have matched. A ledger row is never used twice.
  Work descriptions are compared by stemmed word overlap (default ≥ 60 %), so
  "Front brake pads replaced" matches "Brake pad replacement - front axle", while
  "Air filter replacement" does **not** match "Fuel filter replacement".
- **Reports:** `output/reconciliation_report.xlsx` (Summary + Matched / Amount Mismatch /
  Missing in Ledger / Suspected / Duplicates / Ledger Only) and `output/reconciliation_summary.html`.

## Quick start

Requires Python 3.10+. The repository already contains the fictitious sample data in `data/`, so
you can run the reconciliation straight away.

```bash
# 1. install
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2. run the reconciliation on the sample data   -> output/
python -m invoice_recon

# 3. run the tests
python -m pytest -q
```

Optional: `python -m invoice_recon.generate_data` re-creates the 30 invoice PDFs and the ledger CSV
in `data/` (fixed seed 7, so the content is the same every time).

Options: `python -m invoice_recon --help` (`--invoices`, `--ledger`, `--out`, `--tolerance-days`,
`--desc-threshold`). Point `--invoices` / `--ledger` at your own files to use it on other data;
a new PDF layout needs one `FormatSpec` entry in `invoice_recon/invoices.py`.

## Example results

On the sample data (30 PDFs, 28 ledger rows):

| Result | Count | Invoice value |
|---|---:|---:|
| Matched | 19 | 10,908.13 |
| Amount mismatch | 3 | 1,912.49 |
| Suspected (date ± 3 days) | 3 | 1,439.36 |
| Missing from ledger | 3 | 1,113.89 |
| Duplicate invoice number | 2 | 1,605.29 |
| Ledger rows with no invoice | 3 | 1,206.45 |

28 unique invoices, 15,373.87 invoiced, 68 % strict match rate, net amount variance +131.17.

**Excel report – Summary sheet**

![Excel summary sheet](screenshots/01_excel_summary.png)

**Excel report – Amount Mismatch sheet**

![Excel amount mismatch sheet](screenshots/02_excel_mismatches.png)

**HTML summary page** – see the screenshot at the top of this page.

**Console run: data generation, reconciliation, tests**

![Terminal run](screenshots/04_terminal_run.png)

`01` and `02` are screenshots of the generated workbook opened in a desktop spreadsheet application.
`python scripts/make_screenshots.py` regenerates `03` and `04` only (needs Playwright and an installed
Edge or Chrome); add `--mock-excel` to also redraw `01`/`02` from the workbook's cells as a
spreadsheet-style grid, which overwrites the real screenshots.

## The demo data

`generate_data` (seed 7) writes 30 PDFs in three supplier layouts and a 28-row ledger, with these
planted on purpose:

| Planted | Count |
|---|---|
| invoices that agree with the ledger (some with differently worded ledger text) | 19 |
| amount differs (tax omitted, −150, +75) | 3 |
| ledger date 1–3 days off | 3 |
| no ledger entry | 2 |
| ledger entry 5 days off (outside the window, so reported as missing) | 1 |
| same invoice number billed twice (extra PDFs) | 2 |
| ledger rows with no invoice | 2 (+1 from the 5-day case) |

`data/expected_outcomes.csv` records the intended outcome for every PDF, and the tests check the
reconciliation reproduces it exactly. The generated files are committed so the sample can be
browsed without running anything; the tests generate their own copy in a temporary directory.

## Project structure

```
invoice_recon/
    generate_data.py   fictitious PDFs + ledger CSV + expected outcomes
    invoices.py        PDF parsing, one FormatSpec per supplier layout
    ledger.py          ledger CSV loader
    matcher.py         matching rules
    models.py          data classes
    report_xlsx.py     Excel report
    report_html.py     HTML summary
    __main__.py        command line entry point
tests/                 test_recon.py
scripts/               make_screenshots.py
data/                  invoices/*.pdf  maintenance_ledger.csv  expected_outcomes.csv   (fictitious sample data)
screenshots/           images used in this README
output/                created by `python -m invoice_recon` (git-ignored)
```

## Tests

`python -m pytest -q` runs 29 tests: matching rules (same day / amount / ±1–3 days / tolerance
boundary / similar-looking jobs / duplicates / no double use of a ledger row), parsing of all
three layouts and bad input, the ledger loader, and an end-to-end check that every generated
invoice lands in its planted category and the Excel and HTML outputs are well formed.

## Limits

Text-based PDFs only (scanned images would need OCR). The description match is word-overlap, not
semantic, so very different wording for the same job would fall to "missing". Amounts are compared
to the cent. Greedy assignment is deterministic and sufficient for one-invoice-per-job data; if a
vehicle can have several near-identical jobs within the date window, a global assignment would be
the next step.

## License

[MIT](LICENSE) © 2026 Yuhang Chen
