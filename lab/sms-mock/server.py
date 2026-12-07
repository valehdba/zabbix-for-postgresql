#!/usr/bin/env python3
"""Fake SMS gateway for the lab (stdlib only). Never sends anything.

POST /send      accepts JSON or form data, stores it, returns {"status": "queued"}
                (requires "Authorization: Bearer <SMS_MOCK_TOKEN>" when that variable is set)
GET  /messages  lists everything received (JSON)
GET  /          tiny HTML view of the same list
"""
from __future__ import annotations

import html
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

MESSAGES: list[dict] = []
TOKEN = os.environ.get("SMS_MOCK_TOKEN", "")


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: str, ctype: str = "application/json") -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/messages"):
            self._send(200, json.dumps(MESSAGES, ensure_ascii=False, indent=2))
            return
        rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            html.escape(m["time"]), html.escape(str(m.get("to"))), html.escape(str(m.get("text")))) for m in reversed(MESSAGES))
        self._send(200, "<h3>SMS mock</h3><table border=1 cellpadding=4><tr><th>time</th><th>to</th><th>text</th></tr>%s</table>" % rows,
                   "text/html")

    def do_POST(self) -> None:  # noqa: N802
        if TOKEN and self.headers.get("Authorization") != "Bearer " + TOKEN:
            self._send(401, json.dumps({"error": "bad token"}))
            return
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)).decode()
        if "json" in (self.headers.get("Content-Type") or ""):
            data = json.loads(raw or "{}")
        else:
            data = {k: v[0] for k, v in parse_qs(raw).items()}
        msg = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "to": data.get("to") or data.get("To"),
               "text": data.get("text") or data.get("Body"), "from": data.get("from") or data.get("From")}
        MESSAGES.append(msg)
        print("SMS to=%s len=%s text=%r" % (msg["to"], len(msg["text"] or ""), msg["text"]), flush=True)
        self._send(200, json.dumps({"status": "queued", "id": len(MESSAGES)}))

    def log_message(self, *a) -> None:  # silence default access log
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8081
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()
