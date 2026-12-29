# Franchise Leakage Desk

**One feature: the Weekly Leakage Exception Report.**
A franchise owner uploads outlet-wise reported sales + royalty paid (CSV),
enters royalty terms, and optionally adds an independent sales signal per
outlet (POS/UPI total, or central-supply units × price). The report ranks
every outlet by estimated rupee leakage, shows the evidence, flags
peer-median outliers and late/missing reporters, and drafts a ready-to-send
WhatsApp chase message per flagged outlet. Nothing auto-sends; the owner
approves every message.

Leakage figures are **estimates from the evidence shown, not proof of
wrongdoing**. Short-paid is arithmetic on the outlet's own reported sales;
unreported-sales royalty is estimated where an independent signal exceeds
reported sales.

## Run it

```bash
python3 app.py            # http://localhost:8765
python3 app.py --port 9000
```

Python 3 standard library only — no installs, no API keys, no login.
Your data stays on your machine; the app makes no external calls.

Click **“Load sample data”** to see a full report for a fictional
14-outlet chain (₹32,750/month estimated leakage at 5% royalty), or upload
your own CSV.

## CSV format

Required columns: `outlet`, `reported_sales`, `royalty_paid`.
Optional: `signal_sales` (POS/UPI total) **or** `supply_units` + `unit_price`
(central-supply signal), and `report_date` (YYYY-MM-DD) for late-report
flags. Common aliases (`store`, `sales`, `paid`, `pos_sales`…) are accepted.
Blank `reported_sales` = missing report. Duplicate outlet rows are merged
with a warning. See `sample_data.csv`.

Royalty terms: rate % of sales, optional minimum guarantee ₹/month,
period label, report due date.

## How leakage is computed (deterministic, no LLM)

- Expected royalty = max(rate × max(reported, signal), minimum guarantee)
- Leakage = max(expected − paid, 0), split into *short-paid on reported
  sales* and *estimated royalty on unreported sales* (never double-counted)
- Overpayment is shown as credit due to the outlet, never negative leakage
- Peer outliers (<60% of peer-median sales) and late reports are flagged
  with no rupee figure until verified

## Tests

```bash
python3 -m unittest discover -s tests -v
```

32 tests cover expected-vs-paid, signal gaps, minimum guarantee, missing /
zero / duplicate / bad rows, peer outliers, late reports, supply-unit
signals, headline reconciliation and Indian number formatting.

## Status

MVP built for validation with small (5–40 outlet) franchise chains.
Sample data only so far — no real chain data yet, willingness to pay
untested. Price hypothesis: ₹4,999/brand/month.
