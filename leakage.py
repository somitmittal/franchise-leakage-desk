"""Franchise Leakage Desk — deterministic royalty leakage engine.

One feature: the Weekly Leakage Exception Report.
Given outlet-wise reported sales + royalty paid, royalty terms, and an
optional independent sales signal (POS/UPI total, or central-supply units
x price), compute expected royalty vs paid, estimate under-reporting where
the signal exceeds reported sales, rank outlets by rupee leakage, flag
peer-median outliers and late/missing reporters, and draft a chase message
per flagged outlet. Inferred leakage is an estimate with evidence shown,
never proof of theft. No LLM anywhere near the numbers.
"""
import csv
import io
import statistics
from datetime import date

REQUIRED_COLUMNS = {"outlet", "reported_sales", "royalty_paid"}
ALIASES = {
    "outlet": ["outlet", "outlet_name", "store", "branch", "franchisee", "location"],
    "reported_sales": ["reported_sales", "sales", "reported", "net_sales", "revenue"],
    "royalty_paid": ["royalty_paid", "paid", "royalty", "amount_paid"],
    "signal_sales": ["signal_sales", "pos_sales", "upi_sales", "pos_total", "independent_sales"],
    "supply_units": ["supply_units", "units_dispatched", "premix_units", "units"],
    "unit_price": ["unit_price", "price_per_unit", "mrp"],
    "report_date": ["report_date", "date", "reported_on", "submitted_on"],
    "phone": ["phone", "mobile", "whatsapp", "contact_number"],
    "rate_pct": ["royalty_rate_pct", "rate_pct", "royalty_pct", "rate"],
    "min_guarantee": ["min_guarantee", "minimum_guarantee", "mg"],
}


class CsvError(ValueError):
    pass


def _num(value, field, row_no):
    if value is None or str(value).strip() == "":
        return None
    cleaned = str(value).replace(",", "").replace("₹", "").replace("Rs.", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        raise CsvError(f"Row {row_no}: '{field}' value '{value}' is not a number.")


def parse_csv(text):
    """Parse outlet CSV text into records. Raises CsvError with a plain message."""
    if not text or not text.strip():
        raise CsvError("The file is empty. Upload a CSV with outlet, reported_sales and royalty_paid columns.")
    text = text.lstrip("\ufeff").strip()
    first_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise CsvError("No header row found. First row must name the columns.")
    header_map = {}
    lowered = {h.strip().lower().replace(" ", "_"): h for h in reader.fieldnames if h}
    for canonical, names in ALIASES.items():
        for name in names:
            if name in lowered:
                header_map[canonical] = lowered[name]
                break
    missing = REQUIRED_COLUMNS - set(header_map)
    if missing:
        raise CsvError(
            "Missing required column(s): " + ", ".join(sorted(missing)) +
            ". Your CSV needs outlet, reported_sales and royalty_paid "
            "(signal_sales or supply_units + unit_price are optional)."
        )
    records, warnings = [], []
    seen = {}
    for i, row in enumerate(reader, start=2):
        outlet = str(row.get(header_map["outlet"]) or "").strip()
        if not outlet:
            if any(str(v or "").strip() for v in row.values()):
                warnings.append(f"Row {i}: skipped — outlet name is blank.")
            continue
        if outlet.lower().strip(" :").startswith(("total", "grand total", "sum")) or outlet.lower().strip(" :") == "all outlets":
            warnings.append(f"Row {i}: '{outlet}' row skipped — looks like a sheet total, not an outlet.")
            continue
        rec = {
            "outlet": outlet,
            "reported_sales": _num(row.get(header_map["reported_sales"]), "reported_sales", i),
            "royalty_paid": _num(row.get(header_map["royalty_paid"]), "royalty_paid", i) or 0.0,
            "signal_sales": _num(row.get(header_map["signal_sales"]), "signal_sales", i) if "signal_sales" in header_map else None,
            "report_date": str(row.get(header_map["report_date"]) or "").strip() if "report_date" in header_map else "",
            "phone": "".join(ch for ch in str(row.get(header_map["phone"]) or "") if ch.isdigit()) if "phone" in header_map else "",
            "rate_pct": _num(row.get(header_map["rate_pct"]), "royalty_rate_pct", i) if "rate_pct" in header_map else None,
            "min_guarantee": _num(row.get(header_map["min_guarantee"]), "min_guarantee", i) if "min_guarantee" in header_map else None,
        }
        if rec["report_date"] and not _parse_date(rec["report_date"]):
            warnings.append(f"Row {i} ({outlet}): report_date '{rec['report_date']}' not understood (use YYYY-MM-DD) — late check skipped for this outlet.")
            rec["report_date"] = ""
        if rec["signal_sales"] is None and "supply_units" in header_map and "unit_price" not in header_map:
            warnings.append(f"Row {i} ({outlet}): supply_units given without unit_price — supply signal NOT checked for this outlet.")
        if rec["signal_sales"] is None and "supply_units" in header_map and "unit_price" in header_map:
            units = _num(row.get(header_map["supply_units"]), "supply_units", i)
            price = _num(row.get(header_map["unit_price"]), "unit_price", i)
            if units is not None and price is not None:
                rec["signal_sales"] = units * price
                rec["signal_source"] = f"supply dispatched ({units:,.0f} units × ₹{price:,.0f})"
        if rec["signal_sales"] is not None and "signal_source" not in rec:
            rec["signal_source"] = "POS/UPI total"
        for field in ("reported_sales", "royalty_paid", "signal_sales"):
            if rec[field] is not None and rec[field] < 0:
                raise CsvError(f"Row {i} ({outlet}): '{field}' is negative. Fix the value and re-upload.")
        key = outlet.lower()
        if key in seen:
            warnings.append(f"Duplicate row for '{outlet}' (row {i}) IGNORED — first row kept. If both rows are real, combine them in your sheet and re-upload; adding them automatically would double-count.")
            continue
        seen[key] = rec
        records.append(rec)
    if not records:
        raise CsvError("No outlet rows found under the header. Add at least one outlet row.")
    return records, warnings


def _parse_date(s):
    parts = s.replace("/", "-").split("-")
    try:
        a, b, c = (int(p) for p in parts)
        if a > 31:  # YYYY-MM-DD
            return date(a, b, c)
        return date(c, b, a)  # DD-MM-YYYY (Indian Excel export)
    except Exception:
        return None


def analyse(records, rate_pct, min_guarantee=0.0, due_date=None, brand="Your brand", period="this month",
            signal_gst_pct=0.0, paid_includes_gst=False, upi_id="", pay_due_days=None):
    """Compute the exception report. All money in rupees, rounded to paise."""
    if rate_pct is None or rate_pct <= 0 or rate_pct > 100:
        raise CsvError("Royalty rate must be between 0 and 100 (% of sales).")
    rate = rate_pct / 100.0
    min_guarantee = max(0.0, min_guarantee or 0.0)
    due = _parse_date(due_date) if due_date else None

    reported_values = [r["reported_sales"] for r in records if r["reported_sales"]]
    peer_median = statistics.median(reported_values) if reported_values else 0.0

    outlets = []
    for r in records:
        o_rate = (rate_pct if r.get("rate_pct") is None else r["rate_pct"]) / 100.0
        o_min = r.get("min_guarantee")
        o_min = min_guarantee if o_min is None else max(0.0, o_min)
        reported = r["reported_sales"]
        paid_gross = r["royalty_paid"]
        paid = paid_gross / 1.18 if paid_includes_gst else paid_gross
        signal_gross = r["signal_sales"]
        signal = signal_gross
        if signal is not None and signal_gst_pct:
            signal = signal / (1 + signal_gst_pct / 100.0)
        flags = []
        missing_report = reported is None
        if missing_report:
            flags.append({"kind": "missing", "label": "No sales report received"})
            reported = 0.0
        elif reported == 0:
            flags.append({"kind": "zero", "label": "Reported zero sales"})

        # Materiality: a signal gap under 2% of reported (or under ₹500 of
        # sales) is timing/rounding noise, not leakage. Never manufacture
        # a ₹50 accusation.
        raw_gap = max((signal or 0.0) - reported, 0.0)
        material_gap = raw_gap if (missing_report or raw_gap >= max(0.02 * reported, 500)) else 0.0
        effective_signal = reported + material_gap if signal is not None else None
        best_known_sales = max(reported, effective_signal or 0.0)
        expected_on_reported = max(o_rate * reported, o_min) if not missing_report else o_min
        expected_total = max(o_rate * best_known_sales, o_min)
        min_binding = o_min > 0 and o_rate * best_known_sales < o_min

        shortfall = 0.0 if missing_report else max(expected_on_reported - paid, 0.0)
        leakage = max(expected_total - paid, 0.0)
        if leakage < 100:  # de minimis: not worth a chase message
            leakage = 0.0
            shortfall = min(shortfall, leakage)
        # Portion of leakage attributable to unreported sales, so that
        # shortfall + unreported == leakage exactly (cards sum to headline).
        unreported_royalty = 0.0 if missing_report else max(leakage - shortfall, 0.0)
        overpaid = max(paid - expected_total, 0.0)
        if overpaid < 100:
            overpaid = 0.0

        signal_gap = material_gap
        if signal is not None and signal_gap > 0 and reported > 0 and signal_gap / reported >= 0.05 and leakage > 0:
            flags.append({"kind": "under_reported",
                          "label": f"Signal is {signal_gap / reported * 100:.0f}% above reported sales"})
        if shortfall > 0 and not missing_report:
            flags.append({"kind": "short_paid", "label": "Royalty paid is below expected on reported sales"})
        if overpaid > 0:
            flags.append({"kind": "overpaid", "label": "Paid more than expected — credit due"})
        if peer_median and reported and reported < 0.6 * peer_median and not missing_report:
            flags.append({"kind": "peer_outlier",
                          "label": f"Sales {reported / peer_median * 100:.0f}% of peer median — verify"})
        days_late = 0
        rep_date = _parse_date(r["report_date"]) if r["report_date"] else None
        if due and rep_date and rep_date > due:
            days_late = (rep_date - due).days
            flags.append({"kind": "late", "label": f"Report {days_late} day(s) late"})

        outlets.append({
            "outlet": r["outlet"],
            "reported_sales": round(reported, 2),
            "signal_sales": round(signal, 2) if signal is not None else None,
            "phone": r.get("phone", ""),
            "signal_gross": round(signal_gross, 2) if signal_gross is not None else None,
            "signal_gst_pct": signal_gst_pct if signal_gross is not None else 0,
            "paid_gross": round(paid_gross, 2),
            "paid_includes_gst": bool(paid_includes_gst),
            "rate_pct": round(o_rate * 100, 2),
            "min_guarantee": o_min,
            "signal_source": r.get("signal_source"),
            "signal_gap": round(signal_gap, 2),
            "royalty_paid": round(paid, 2),
            "expected_on_reported": round(expected_on_reported, 2),
            "expected_total": round(expected_total, 2),
            "shortfall": round(shortfall, 2),
            "unreported_royalty": round(unreported_royalty, 2),
            "leakage": round(leakage, 2),
            "overpaid": round(overpaid, 2),
            "min_guarantee_binding": bool(min_binding),
            "missing_report": missing_report,
            "days_late": days_late,
            "flags": flags,
        })

    outlets.sort(key=lambda o: (-o["leakage"], -o["signal_gap"], o["outlet"].lower()))
    total_leakage = round(sum(o["leakage"] for o in outlets), 2)
    total_shortfall = round(sum(o["shortfall"] for o in outlets), 2)
    total_unreported = round(sum(o["unreported_royalty"] for o in outlets), 2)
    total_overpaid = round(sum(o["overpaid"] for o in outlets), 2)
    total_expected = round(sum(o["expected_total"] for o in outlets), 2)
    total_paid = round(sum(o["royalty_paid"] for o in outlets), 2)
    leaking = [o for o in outlets if o["leakage"] > 0]
    missing_outlets = [o for o in outlets if o["missing_report"]]
    total_missing_leakage = round(sum(o["leakage"] for o in missing_outlets), 2)

    for o in outlets:
        if o["leakage"] > 0 or o["missing_report"]:
            o["chase_draft"] = chase_draft(o, brand, period, o["rate_pct"], upi_id, pay_due_days)
            o["chase_draft_en"] = chase_draft_en(o, brand, period, o["rate_pct"], upi_id, pay_due_days)
        else:
            o["chase_draft"] = o["chase_draft_en"] = None

    return {
        "brand": brand,
        "period": period,
        "rate_pct": rate_pct,
        "min_guarantee": min_guarantee,
        "peer_median_sales": round(peer_median, 2),
        "outlet_count": len(outlets),
        "flagged_count": len(leaking),
        "missing_count": len(missing_outlets),
        "total_missing_leakage": total_missing_leakage,
        "late_count": sum(1 for o in outlets if o["days_late"] > 0),
        "total_leakage": total_leakage,
        "total_shortfall": total_shortfall,
        "total_unreported_royalty": total_unreported,
        "total_overpaid": total_overpaid,
        "total_expected": total_expected,
        "total_paid": total_paid,
        "leakage_pct_of_expected": round(total_leakage / total_expected * 100, 1) if total_expected else 0.0,
        "outlets": outlets,
    }


def inr(amount):
    """Indian-format rupees: ₹1,23,456 (no paise unless needed)."""
    amount = round(float(amount), 2)
    sign = "-" if amount < 0 else ""
    whole = int(abs(amount))
    paise = round(abs(amount) - whole, 2)
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    out = f"{sign}₹{s}"
    if paise:
        out += f".{int(round(paise * 100)):02d}"
    return out


def _pay_line_hi(upi_id, pay_due_days):
    if upi_id:
        when = f"{pay_due_days} din ke andar " if pay_due_days else ""
        return f"Confirm hone par difference {when}UPI {upi_id} par bhej dijiyega."
    return None


def _signal_phrase_hi(o):
    if o.get("signal_gst_pct"):
        return f"{o['signal_source'] or 'POS/UPI total'} {inr(round(o['signal_gross']))} dikha raha hai (GST nikaal kar {inr(round(o['signal_sales']))})"
    return f"{o['signal_source'] or 'POS/UPI total'} {inr(round(o['signal_sales']))} dikha raha hai"


def _signal_phrase_en(o):
    if o.get("signal_gst_pct"):
        return f"{o['signal_source'] or 'the POS/UPI total'} shows {inr(round(o['signal_gross']))} ({inr(round(o['signal_sales']))} after removing GST)"
    return f"{o['signal_source'] or 'the POS/UPI total'} shows {inr(round(o['signal_sales']))}"


def chase_draft(o, brand, period, rate_pct, upi_id="", pay_due_days=None):
    brand = brand.replace(" (sample)", "")
    lines = [f"Namaste {o['outlet']} team, {brand} head office se."]
    if o["missing_report"]:
        lines.append(f"{period.capitalize()} ka sales report abhi tak nahi mila.")
        if o["signal_sales"] is not None:
            lines.append(
                f"Hamare record mein {_signal_phrase_hi(o)}. "
                f"Is par royalty ({rate_pct:g}%) lagbhag {inr(round(o['expected_total']))} banta hai."
            )
        elif o["expected_total"] > 0:
            lines.append(f"Agreement ke hisaab se is period ki minimum royalty {inr(round(o['expected_total']))} banti hai.")
        lines.append("Kripya aaj apna sales report bhej dijiye, taaki hum dono ke numbers match ho jayein. Galti hamari taraf se ho to hum correct kar denge.")
    else:
        lines.append(
            f"{period.capitalize()} ke numbers check kiye: reported sales {inr(round(o['reported_sales']))}, "
            f"royalty paid {inr(round(o.get('paid_gross', o['royalty_paid'])))}."
        )
        if o["signal_sales"] is not None and o["signal_gap"] > 0:
            lines.append(
                f"Lekin {_signal_phrase_hi(o)} — "
                f"{inr(round(o['signal_gap']))} ka difference hai. Ho sakta hai kuch entries miss ho gayi hon."
            )
        lines.append(
            f"Is hisaab se expected royalty lagbhag {inr(round(o['expected_total']))} banta hai, "
            f"matlab {inr(round(o['leakage']))} ka difference clear karna hai."
        )
        lines.append("Please apne records se match karke confirm kar dijiye — galti ho to hum correct kar denge.")
    pay = _pay_line_hi(upi_id, pay_due_days)
    if pay:
        lines.append(pay)
    lines.append("Dhanyavaad.")
    return "\n".join(lines)


def chase_draft_en(o, brand, period, rate_pct, upi_id="", pay_due_days=None):
    brand = brand.replace(" (sample)", "")
    lines = [f"Hello {o['outlet']} team, this is {brand} head office."]
    if o["missing_report"]:
        lines.append(f"We have not received your sales report for {period} yet.")
        if o["signal_sales"] is not None:
            lines.append(
                f"Our records show {_signal_phrase_en(o)}. "
                f"Royalty at {rate_pct:g}% on that works out to about {inr(round(o['expected_total']))}."
            )
        elif o["expected_total"] > 0:
            lines.append(f"Under the agreement, minimum royalty for this period is {inr(round(o['expected_total']))}.")
        lines.append("Please share your sales report today so both sets of numbers match. If the error is ours, we will correct it.")
    else:
        lines.append(
            f"We checked the {period} numbers: reported sales {inr(round(o['reported_sales']))}, "
            f"royalty paid {inr(round(o.get('paid_gross', o['royalty_paid'])))}."
        )
        if o["signal_sales"] is not None and o["signal_gap"] > 0:
            lines.append(
                f"However, {_signal_phrase_en(o)} — "
                f"a difference of {inr(round(o['signal_gap']))}. Some entries may have been missed."
            )
        lines.append(
            f"On that basis, expected royalty is about {inr(round(o['expected_total']))}, "
            f"so {inr(round(o['leakage']))} remains to be cleared."
        )
        lines.append("Please match this against your records and confirm — if we are wrong, we will correct it.")
    if upi_id:
        when = f"within {pay_due_days} days " if pay_due_days else ""
        lines.append(f"Once confirmed, please send the difference {when}to UPI {upi_id}.")
    lines.append("Thank you.")
    return "\n".join(lines)
