#!/usr/bin/env python3
"""Franchise Leakage Desk — local-first web app. Python stdlib only.

Run:  python3 app.py            (http://localhost:8765)
      python3 app.py --port 9000
"""
import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from leakage import CsvError, analyse, parse_csv

ROOT = os.path.dirname(os.path.abspath(__file__))
SAMPLE_TERMS = {
    "brand": "Chai Junction (sample)",
    "period": "December 2026",
    "rate_pct": 5,
    "min_guarantee": 8000,
    "due_date": "2027-01-07",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, content_type="application/json"):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.path = self.path.split("?")[0]
        if self.path in ("/", "/index.html"):
            with open(os.path.join(ROOT, "static", "index.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif self.path == "/api/sample":
            with open(os.path.join(ROOT, "sample_data.csv")) as f:
                csv_text = f.read()
            self._send(200, json.dumps({"csv": csv_text, "terms": SAMPLE_TERMS, "sample": True}))
        elif self.path == "/sample_data.csv":
            with open(os.path.join(ROOT, "sample_data.csv"), "rb") as f:
                self._send(200, f.read(), "text/csv; charset=utf-8")
        else:
            self._send(404, json.dumps({"error": "Not found"}))

    def do_POST(self):
        if self.path != "/api/analyze":
            self._send(404, json.dumps({"error": "Not found"}))
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(payload, dict):
                raise CsvError("Invalid request.")
            csv_text = payload.get("csv")
            if not isinstance(csv_text, str):
                raise CsvError("No CSV data received. Upload a file or load the sample data.")
            records, warnings = parse_csv(csv_text)
            result = analyse(
                records,
                rate_pct=float(payload.get("rate_pct") or 0),
                min_guarantee=float(payload.get("min_guarantee") or 0),
                due_date=str(payload.get("due_date") or ""),
                brand=str(payload.get("brand") or "Your brand")[:80],
                period=str(payload.get("period") or "this month")[:40],
                signal_gst_pct=float(payload.get("signal_gst_pct") or 0),
                paid_includes_gst=bool(payload.get("paid_includes_gst")),
                upi_id=str(payload.get("upi_id") or "")[:60],
            )
            result["warnings"] = warnings
            result["sample"] = bool(payload.get("sample"))
            self._send(200, json.dumps(result))
        except CsvError as e:
            self._send(400, json.dumps({"error": str(e)}))
        except (ValueError, TypeError):
            self._send(400, json.dumps({"error": "Check the royalty terms — rate and minimum guarantee must be numbers."}))
        except Exception:
            self._send(500, json.dumps({"error": "Something went wrong analysing that file. Try again."}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Franchise Leakage Desk running at http://localhost:{args.port}")
    server.serve_forever()
