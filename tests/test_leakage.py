import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from leakage import CsvError, analyse, inr, parse_csv  # noqa: E402

HEADER = "outlet,reported_sales,royalty_paid,signal_sales,report_date\n"


def run(csv_text, **kw):
    records, warnings = parse_csv(csv_text)
    return analyse(records, **kw), warnings


class EngineTests(unittest.TestCase):
    def test_clean_outlet_no_leakage(self):
        r, _ = run(HEADER + "A,400000,20000,400000,2027-01-05\n", rate_pct=5)
        self.assertEqual(r["total_leakage"], 0)
        self.assertEqual(r["flagged_count"], 0)

    def test_short_paid(self):
        r, _ = run(HEADER + "A,400000,15000,,2027-01-05\n", rate_pct=5)
        o = r["outlets"][0]
        self.assertEqual(o["expected_on_reported"], 20000)
        self.assertEqual(o["shortfall"], 5000)
        self.assertEqual(o["leakage"], 5000)

    def test_signal_gap_unreported(self):
        r, _ = run(HEADER + "A,300000,15000,400000,2027-01-05\n", rate_pct=5)
        o = r["outlets"][0]
        self.assertEqual(o["signal_gap"], 100000)
        self.assertEqual(o["unreported_royalty"], 5000)
        self.assertEqual(o["leakage"], 5000)
        self.assertIn("under_reported", [f["kind"] for f in o["flags"]])

    def test_shortfall_and_gap_not_double_counted(self):
        # Expected on signal 20,000; paid 11,000 -> leakage 9,000 exactly once.
        r, _ = run(HEADER + "A,265000,11000,352000,2027-01-05\n", rate_pct=5)
        o = r["outlets"][0]
        self.assertEqual(o["expected_total"], 17600)
        self.assertEqual(o["leakage"], 6600)
        self.assertEqual(round(o["shortfall"] + o["unreported_royalty"], 2), 6600)

    def test_minimum_guarantee_binding(self):
        r, _ = run(HEADER + "A,120000,5000,118000,2027-01-05\n", rate_pct=5, min_guarantee=8000)
        o = r["outlets"][0]
        self.assertTrue(o["min_guarantee_binding"])
        self.assertEqual(o["expected_total"], 8000)
        self.assertEqual(o["leakage"], 3000)

    def test_overpaid_is_credit_not_negative_leakage(self):
        r, _ = run(HEADER + "A,335000,18500,336500,2027-01-05\n", rate_pct=5)
        o = r["outlets"][0]
        self.assertEqual(o["leakage"], 0)
        self.assertEqual(o["overpaid"], 1750)  # 0.4% signal gap is noise, ignored
        self.assertEqual(r["total_leakage"], 0)

    def test_missing_report_with_signal(self):
        r, _ = run(HEADER + "A,,0,210000,\nB,400000,20000,400000,2027-01-05\n", rate_pct=5)
        a = [o for o in r["outlets"] if o["outlet"] == "A"][0]
        self.assertTrue(a["missing_report"])
        self.assertEqual(a["leakage"], 10500)
        self.assertIsNotNone(a["chase_draft"])

    def test_zero_sales_flagged(self):
        r, _ = run(HEADER + "A,0,0,0,2027-01-05\n", rate_pct=5, min_guarantee=8000)
        o = r["outlets"][0]
        self.assertIn("zero", [f["kind"] for f in o["flags"]])
        self.assertEqual(o["leakage"], 8000)

    def test_duplicate_rows_ignored_with_warning(self):
        r, w = run(HEADER + "A,200000,10000,200000,2027-01-05\nA,200000,10000,200000,2027-01-06\n", rate_pct=5)
        self.assertEqual(r["outlet_count"], 1)
        self.assertEqual(r["outlets"][0]["reported_sales"], 200000)  # never double-counted
        self.assertTrue(any("IGNORED" in x for x in w))

    def test_peer_outlier(self):
        csv_text = HEADER + "A,400000,20000,,2027-01-05\nB,420000,21000,,2027-01-05\nC,180000,9000,,2027-01-05\n"
        r, _ = run(csv_text, rate_pct=5)
        c = [o for o in r["outlets"] if o["outlet"] == "C"][0]
        self.assertIn("peer_outlier", [f["kind"] for f in c["flags"]])
        self.assertEqual(c["leakage"], 0)  # outlier alone is not rupee leakage

    def test_late_report(self):
        r, _ = run(HEADER + "A,400000,20000,,2027-01-14\n", rate_pct=5, due_date="2027-01-07")
        self.assertEqual(r["outlets"][0]["days_late"], 7)

    def test_supply_units_signal(self):
        csv_text = "outlet,reported_sales,royalty_paid,supply_units,unit_price\nA,300000,15000,4000,100\n"
        r, _ = run(csv_text, rate_pct=5)
        o = r["outlets"][0]
        self.assertEqual(o["signal_sales"], 400000)
        self.assertIn("supply dispatched", o["signal_source"])

    def test_headline_equals_sum_of_outlets(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "sample_data.csv")) as f:
            r, _ = run(f.read(), rate_pct=5, min_guarantee=8000, due_date="2027-01-07")
        self.assertEqual(r["total_leakage"], round(sum(o["leakage"] for o in r["outlets"]), 2))
        self.assertEqual(r["outlet_count"], 14)
        self.assertEqual(r["total_leakage"], 32750)
        self.assertEqual(r["flagged_count"], 6)
        self.assertEqual(r["missing_count"], 1)
        self.assertEqual(round(r["total_shortfall"] + r["total_unreported_royalty"] + r["total_missing_leakage"], 2), r["total_leakage"])

    def test_ranking_by_leakage_desc(self):
        r, _ = run(HEADER + "Small,300000,14000,300000,2027-01-05\nBig,300000,5000,300000,2027-01-05\n", rate_pct=5)
        self.assertEqual(r["outlets"][0]["outlet"], "Big")

    def test_bad_csv_missing_column(self):
        with self.assertRaises(CsvError):
            parse_csv("outlet,sales\nA,100\n")

    def test_bad_csv_non_numeric(self):
        with self.assertRaises(CsvError):
            parse_csv(HEADER + "A,abc,100,,2027-01-05\n")

    def test_bad_csv_empty(self):
        with self.assertRaises(CsvError):
            parse_csv("")

    def test_negative_rejected(self):
        with self.assertRaises(CsvError):
            parse_csv(HEADER + "A,-5000,100,,2027-01-05\n")

    def test_rupee_and_comma_formatting_in_csv(self):
        r, _ = run(HEADER + 'A,"₹4,00,000","20,000",,2027-01-05\n', rate_pct=5)
        self.assertEqual(r["outlets"][0]["reported_sales"], 400000)

    def test_column_aliases(self):
        r, _ = run("Store,Sales,Paid,POS Sales\nA,400000,20000,400000\n", rate_pct=5)
        self.assertEqual(r["total_leakage"], 0)

    def test_inr_indian_format(self):
        self.assertEqual(inr(123456), "₹1,23,456")
        self.assertEqual(inr(1000), "₹1,000")
        self.assertEqual(inr(10000000), "₹1,00,00,000")
        self.assertEqual(inr(0), "₹0")

    def test_chase_draft_has_evidence_no_theft_claim(self):
        r, _ = run(HEADER + "Vashi,265000,11000,352000,2027-01-05\n", rate_pct=5, brand="Chai Junction", period="December 2026")
        draft = r["outlets"][0]["chase_draft"]
        self.assertIn("₹3,52,000", draft)
        self.assertIn("₹6,600", draft)
        self.assertNotIn("chori", draft.lower())
        self.assertNotIn("theft", draft.lower())

    def test_bom_and_semicolon_excel_exports(self):
        r, _ = run("\ufeff" + HEADER + "A,400000,20000,400000,2027-01-05\n", rate_pct=5)
        self.assertEqual(r["total_leakage"], 0)
        r, _ = run("outlet;reported_sales;royalty_paid\nA;400000;20000\n", rate_pct=5)
        self.assertEqual(r["total_leakage"], 0)

    def test_total_row_skipped(self):
        r, w = run(HEADER + "A,400000,20000,,2027-01-05\nTOTAL,400000,20000,,\n", rate_pct=5)
        self.assertEqual(r["outlet_count"], 1)
        self.assertTrue(any("total" in x.lower() for x in w))

    def test_gst_inclusive_signal_not_leakage(self):
        # POS gross incl 18% GST vs net reported: no manufactured leakage.
        r, _ = run(HEADER + "A,400000,20000,472000,2027-01-05\n", rate_pct=5, signal_gst_pct=18)
        self.assertEqual(r["total_leakage"], 0)

    def test_royalty_paid_including_gst(self):
        r, _ = run(HEADER + "A,400000,23600,400000,2027-01-05\n", rate_pct=5, paid_includes_gst=True)
        self.assertEqual(r["total_leakage"], 0)
        self.assertEqual(r["outlets"][0]["overpaid"], 0)

    def test_materiality_ignores_tiny_gap(self):
        r, _ = run(HEADER + "A,340000,17000,341000,2027-01-05\n", rate_pct=5)
        self.assertEqual(r["total_leakage"], 0)  # no ₹50 accusation

    def test_per_outlet_rate_override(self):
        csv_text = "outlet,reported_sales,royalty_paid,royalty_rate_pct\nA,400000,20000,8\nB,400000,20000,\n"
        r, _ = run(csv_text, rate_pct=5)
        a = [o for o in r["outlets"] if o["outlet"] == "A"][0]
        self.assertEqual(a["leakage"], 12000)

    def test_missing_draft_has_evidence(self):
        r, _ = run(HEADER + "Kurla,,0,210000,\n", rate_pct=5, min_guarantee=8000, brand="Chai Junction", period="December 2026")
        draft = r["outlets"][0]["chase_draft"]
        self.assertIn("₹2,10,000", draft)
        self.assertIn("₹10,500", draft)

    def test_zero_rate_outlet_honoured(self):
        csv_text = "outlet,reported_sales,royalty_paid,royalty_rate_pct\nA,400000,0,0\n"
        r, _ = run(csv_text, rate_pct=5)
        self.assertEqual(r["total_leakage"], 0)

    def test_total_sales_row_skipped_and_indian_date(self):
        r, w = run(HEADER + "A,400000,15000,,14-01-2027\nTOTAL SALES,400000,15000,,\n", rate_pct=5, due_date="2027-01-07")
        self.assertEqual(r["outlet_count"], 1)
        self.assertEqual(r["outlets"][0]["days_late"], 7)

    def test_gst_draft_shows_gross(self):
        r, _ = run(HEADER + "A,400000,20000,472000,2027-01-05\n", rate_pct=5, signal_gst_pct=18, brand="X", period="December 2026")
        # net signal == reported, so no draft; use a real gap case instead
        r, _ = run(HEADER + "A,300000,15000,472000,2027-01-05\n", rate_pct=5, signal_gst_pct=18, brand="X", period="December 2026")
        draft = r["outlets"][0]["chase_draft"]
        self.assertIn("₹4,72,000", draft)
        self.assertIn("GST nikaal kar ₹4,00,000", draft)


if __name__ == "__main__":
    unittest.main()
