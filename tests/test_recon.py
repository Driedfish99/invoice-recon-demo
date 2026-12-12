"""Tests: parsing, matching rules, and the full pipeline against planted ground truth."""
import csv
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from invoice_recon import generate_data
from invoice_recon.invoices import ParseError, load_invoices, parse_pdf, parse_text
from invoice_recon.ledger import load_ledger
from invoice_recon.matcher import description_similarity, norm_vehicle, reconcile
from invoice_recon.models import Invoice, LedgerRow
from invoice_recon.report_html import render_html
from invoice_recon.report_xlsx import write_workbook


# ------------------------------------------------------------------ helpers
def inv(no="X-1", vehicle="TKR-3041", day=date(2026, 10, 1), desc="Brake pad replacement",
        amount="100.00", vendor="V", file=None):
    return Invoice(file=file or f"{no}.pdf", invoice_no=no, vendor=vendor, date=day,
                   vehicle=vehicle, description=desc, amount=Decimal(amount))


def led(row=2, vehicle="TKR-3041", day=date(2026, 10, 1), desc="Brake pad replacement", amount="100.00"):
    return LedgerRow(row=row, vehicle=vehicle, date=day, description=desc, amount=Decimal(amount))


# ----------------------------------------------------------- matching rules
def test_same_day_same_amount_is_matched():
    r = reconcile([inv()], [led()])
    assert [f.category for f in r.all_findings()] == ["matched"]


def test_same_day_different_amount_is_amount_mismatch():
    r = reconcile([inv(amount="120.00")], [led(amount="100.00")])
    assert len(r.amount_mismatch) == 1
    assert r.amount_mismatch[0].amount_diff == Decimal("20.00")


@pytest.mark.parametrize("offset", [1, 2, 3, -1, -3])
def test_date_within_tolerance_is_suspected(offset):
    r = reconcile([inv()], [led(day=date(2026, 10, 1) + timedelta(days=offset))])
    assert len(r.suspected) == 1 and not r.matched


def test_date_outside_tolerance_is_missing_with_hint():
    r = reconcile([inv()], [led(day=date(2026, 10, 6))])          # 5 days away
    assert len(r.missing) == 1
    assert "5 days away" in r.missing[0].note
    assert len(r.ledger_only) == 1                                # the ledger row stays unclaimed


def test_tolerance_is_configurable():
    r = reconcile([inv()], [led(day=date(2026, 10, 6))], tolerance_days=5)
    assert len(r.suspected) == 1


def test_different_vehicle_or_work_does_not_match():
    r = reconcile([inv()], [led(vehicle="TKR-3042"), led(row=3, desc="Fuel filter replacement")])
    assert len(r.missing) == 1 and len(r.ledger_only) == 2


def test_similar_looking_jobs_are_not_confused():
    assert description_similarity("Air filter replacement", "Fuel filter replacement") < 0.6
    assert description_similarity("Brake pad replacement - front axle", "Front brake pads replaced") >= 0.6


def test_vehicle_number_formatting_is_ignored():
    assert norm_vehicle("tkr 3041") == norm_vehicle("TKR-3041")
    assert len(reconcile([inv()], [led(vehicle="tkr 3041")]).matched) == 1


def test_duplicate_invoice_number_is_flagged_and_not_matched_twice():
    first = inv(no="RB-1", file="a.pdf")
    again = inv(no="RB-1", file="b.pdf", day=date(2026, 10, 8))
    r = reconcile([first, again], [led()])
    assert len(r.matched) == 1
    assert len(r.duplicates) == 1
    assert r.duplicates[0].invoice.file == "b.pdf"
    assert r.duplicates[0].duplicate_of.file == "a.pdf"
    assert r.duplicates[0].original_category == "matched"
    assert r.unique_invoices == 1


def test_one_ledger_row_is_never_used_twice():
    a, b = inv(no="A-1"), inv(no="A-2")
    r = reconcile([a, b], [led()])
    assert len(r.matched) == 1 and len(r.missing) == 1


def test_same_day_match_wins_over_nearby_date():
    exact = inv(no="A-1", day=date(2026, 10, 1))
    other = inv(no="A-2", day=date(2026, 10, 3))
    rows = [led(row=2, day=date(2026, 10, 1)), led(row=3, day=date(2026, 10, 2))]
    r = reconcile([other, exact], rows)
    by_no = {f.invoice.invoice_no: f for f in r.all_findings()}
    assert by_no["A-1"].category == "matched" and by_no["A-1"].ledger.row == 2
    assert by_no["A-2"].category == "suspected" and by_no["A-2"].ledger.row == 3


# ------------------------------------------------------------------ parsing
SAMPLES = {
    "A": ("Ridgeback Auto Repair\nInvoice No: RB-1234\nInvoice Date: 2026-10-03\nVehicle: TKR-3041\n"
          "Work performed: Alternator replacement\nTOTAL DUE $1,234.56\n", date(2026, 10, 3)),
    "B": ("Bluefin Truck Service\nRepair Invoice\nInv # BF-2222\nDate 03 Oct 2026\nUnit No. TKR-3041\n"
          "Job Alternator replacement\nTotal (incl. 8% tax) $1,234.56\n", date(2026, 10, 3)),
    "C": ("Granite Fleet Works\nTAX INVOICE\nDocument No. GF-3333\nIssued 10/03/2026\nFleet # TKR-3041\n"
          "Service: Alternator replacement\nAmount payable $1,234.56\n", date(2026, 10, 3)),
}


@pytest.mark.parametrize("fmt", "ABC")
def test_parse_each_layout(fmt):
    text, expected_date = SAMPLES[fmt]
    parsed = parse_text(text)
    assert parsed.fmt == fmt
    assert parsed.date == expected_date
    assert parsed.vehicle == "TKR-3041"
    assert parsed.description == "Alternator replacement"
    assert parsed.amount == Decimal("1234.56")


def test_vendor_skips_generic_title_line():
    text = "INVOICE\n" + SAMPLES["A"][0]
    assert parse_text(text).vendor == "Ridgeback Auto Repair"


def test_unknown_layout_raises():
    with pytest.raises(ParseError):
        parse_text("Some random letter\nnot an invoice")


def test_missing_field_raises():
    with pytest.raises(ParseError):
        parse_text("V\nInvoice No: X-1\nInvoice Date: 2026-10-03\nVehicle: TKR-3041\n")


def test_bad_pdf_is_reported_not_fatal(tmp_path):
    (tmp_path / "broken.pdf").write_bytes(b"this is not a pdf")
    invoices, failures = load_invoices(tmp_path)
    assert invoices == [] and failures[0][0] == "broken.pdf"


# ------------------------------------------------------------ ledger loader
def test_ledger_loader_reads_rows_and_row_numbers(tmp_path):
    p = tmp_path / "l.csv"
    p.write_text("Vehicle ID,Date,Description,Amount\nTKR-3041,2026-10-01,Oil change,\"1,050.50\"\n\n"
                 "TKR-3042,10/02/2026,Battery,$99\n", encoding="utf-8")
    rows = load_ledger(p)
    assert [r.row for r in rows] == [2, 4]
    assert rows[0].amount == Decimal("1050.50") and rows[1].date == date(2026, 10, 2)


def test_ledger_missing_column_is_a_clear_error(tmp_path):
    p = tmp_path / "l.csv"
    p.write_text("Vehicle ID,Date,Description\nA,2026-10-01,x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="amount"):
        load_ledger(p)


# ----------------------------------------- full pipeline on generated data
@pytest.fixture(scope="module")
def pipeline(tmp_path_factory):
    out = tmp_path_factory.mktemp("data")
    generate_data.generate(out, seed=7)
    invoices, failures = load_invoices(out / "invoices")
    ledger = load_ledger(out / "maintenance_ledger.csv")
    result = reconcile(invoices, ledger)
    expected = {r["file"]: r["expected_category"]
                for r in csv.DictReader(open(out / "expected_outcomes.csv", encoding="utf-8"))}
    return out, invoices, failures, ledger, result, expected


def test_generated_pdfs_round_trip_through_pdfplumber(pipeline):
    out, invoices, failures, *_ = pipeline
    assert failures == []
    assert len(invoices) == 30
    assert {i.fmt for i in invoices} == {"A", "B", "C"}          # all three layouts in play
    assert {i.vendor for i in invoices} == {v["name"] for v in generate_data.VENDORS.values()}
    sample = parse_pdf(next((out / "invoices").glob("*.pdf")))
    assert sample.amount > 0 and sample.vehicle[3] == "-"


def test_every_invoice_lands_in_the_planted_category(pipeline):
    *_, result, expected = pipeline
    got = {f.invoice.file: f.category for f in result.all_findings()}
    assert got == expected


def test_planted_discrepancy_counts(pipeline):
    *_, result, _ = pipeline
    counts = result.summary()["counts"]
    assert counts == {"matched": 19, "amount_mismatch": 3, "suspected": 3,
                      "missing": 3, "duplicates": 2, "ledger_only": 3}
    assert sorted(abs(f.day_diff) for f in result.suspected) == [1, 2, 3]


def test_excel_report_has_all_sheets_and_consistent_counts(pipeline, tmp_path):
    *_, result, _ = pipeline
    path = write_workbook(result, tmp_path / "r.xlsx")
    wb = load_workbook(path)
    assert wb.sheetnames == ["Summary", "Matched", "Amount Mismatch", "Missing in Ledger",
                             "Suspected", "Duplicates", "Ledger Only"]
    assert wb["Matched"].max_row - 1 == 19
    assert wb["Amount Mismatch"].max_row - 1 == 3
    assert wb["Duplicates"].max_row - 1 == 2


def test_html_report_contains_numbers_and_escapes_text(pipeline):
    *_, result, _ = pipeline
    page = render_html(result)
    assert "Amount mismatches" in page and "19" in page
    tricky = reconcile([inv(desc="<script>alert(1)</script>")], [])
    assert "<script>alert(1)</script>" not in render_html(tricky)
