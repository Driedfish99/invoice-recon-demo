"""Command-line entry point:  python -m invoice_recon"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .invoices import load_invoices
from .ledger import load_ledger
from .matcher import reconcile
from .report_html import write_html
from .report_xlsx import LABELS, write_workbook


def build_parser():
    ap = argparse.ArgumentParser(
        prog="python -m invoice_recon",
        description="Reconcile supplier invoice PDFs against a maintenance ledger CSV.")
    ap.add_argument("--invoices", default="data/invoices", help="folder of invoice PDFs")
    ap.add_argument("--ledger", default="data/maintenance_ledger.csv", help="ledger CSV")
    ap.add_argument("--out", default="output", help="output folder")
    ap.add_argument("--tolerance-days", type=int, default=3,
                    help="max day gap for a 'suspected' match (default 3)")
    ap.add_argument("--desc-threshold", type=float, default=0.6,
                    help="min description word-overlap 0..1 (default 0.6)")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    inv_dir, ledger_path, out = Path(args.invoices), Path(args.ledger), Path(args.out)
    if not inv_dir.is_dir() or not ledger_path.is_file():
        print("Input not found. Run 'python -m invoice_recon.generate_data' first, "
              "or pass --invoices / --ledger.", file=sys.stderr)
        return 2

    print(f"Reading invoices from {inv_dir} ...")
    invoices, failures = load_invoices(inv_dir)
    print(f"  parsed {len(invoices)} PDFs" + (f", {len(failures)} unreadable" if failures else ""))
    for name, why in failures:
        print(f"  ! {name}: {why}")
    print(f"Reading ledger {ledger_path} ...")
    ledger = load_ledger(ledger_path)
    print(f"  {len(ledger)} ledger rows")

    result = reconcile(invoices, ledger, args.tolerance_days, args.desc_threshold)
    result.unparsed = failures
    result.n_invoice_files = len(invoices) + len(failures)

    xlsx = write_workbook(result, out / "reconciliation_report.xlsx")
    html = write_html(result, out / "reconciliation_summary.html")

    s = result.summary()
    print()
    print(f"{'Result':<34}{'Count':>6}{'Invoice value':>16}")
    print("-" * 56)
    for key, ckey in (("matched", "matched"), ("amount_mismatch", "amount_mismatch"),
                      ("suspected", "suspected"), ("missing", "missing"),
                      ("duplicate", "duplicates"), ("ledger_only", "ledger_only")):
        print(f"{LABELS[key]:<34}{s['counts'][ckey]:>6}{s['values'][ckey]:>16,.2f}")
    print("-" * 56)
    print(f"Unique invoices: {s['unique_invoices']}   total invoiced: {s['total_invoiced']:,.2f}   "
          f"strict match rate: {s['match_rate']:.0%}")
    print(f"Net amount variance (invoice - ledger): {s['net_amount_variance']:+,.2f}")
    print()
    print(f"Excel report : {xlsx}")
    print(f"HTML summary : {html}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
