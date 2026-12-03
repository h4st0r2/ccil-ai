#!/usr/bin/env python3
import sys
sys.path.insert(0, '/srv/ccil/services')
import json, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from funcs.db import get_db
from funcs.gate_eval import evaluate_request
from funcs.route_gate import select_backend, toggle_route
from funcs.webhook import handle_webhook

SECRET = os.environ.get("UAC_WEBHOOK_SECRET", "")

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        if path in ("", "/health"):
            self._send(200, {"ok": True, "service": "ccil-uac"}); return
        if path == "/uac/notifications":
            qs = parse_qs(parsed.query)
            cat = qs.get("category", ["all"])[0]
            limit = min(50, int(qs.get("limit", ["20"])[0]))
            conn = get_db()
            if cat in ("approval", "info_report"):
                rows = conn.execute("SELECT * FROM notifications WHERE category=? ORDER BY ts DESC LIMIT ?", (cat, limit)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM notifications ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
            conn.close()
            self._send(200, {"ok": True, "items": [dict(r) for r in rows]}); return
        self._send(404, {"ok": False})
    def do_POST(self):
        ln = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(ln).decode()) if ln else {}; path = urlparse(self.path).path.rstrip("/")
        if path in ("/uac/gate", "/api/v1/gate"): self._send(200, evaluate_request(body)); return
        if path == "/uac/decide": self._send(200, select_backend(str(body.get("agent", "codr")), str(body.get("preferred", "")))); return
        if path == "/uac/switch":
            target_r = str(body.get("route", ""))
            for r in ("9router", "mcpv1", "mcpv2"):
                toggle_route(r, 1 if r == target_r else 0)
            self._send(200, {"ok": True, "active": select_backend()}); return
        if path == "/uac/request":
            from funcs.tg_card import create_request
            from funcs.tg_client import ADMIN_ID, tg_call
            from dav.funcs.advise import get_advice
            rec, text, kb = create_request(body, get_advice)
            if text:
                tg_call("sendMessage", {"chat_id": ADMIN_ID, "text": text, "parse_mode": "HTML", "reply_markup": kb})
            self._send(200, {"ok": True, "decision": rec}); return
        if path == "/uac/notify":
            from funcs.tg_card import create_info_notification
            from funcs.tg_client import ADMIN_ID, tg_call
            from dav.funcs.advise import get_advice
            rec, text = create_info_notification(body, get_advice)
            if body.get("send_telegram", True):
                tg_call("sendMessage", {"chat_id": ADMIN_ID, "text": text, "parse_mode": "HTML"})
            self._send(200, {"ok": True, "notification": rec}); return
        if path == "/uac/webhook":
            if SECRET and self.headers.get("X-Telegram-Bot-Api-Secret-Token", "") != SECRET: self._send(403, {"ok": False}); return
            handle_webhook(body); self._send(200, {"ok": True}); return
        self._send(404, {"ok": False})

if __name__ == "__main__":
    get_db().close(); ThreadingHTTPServer(("127.0.77.1", 7010), H).serve_forever()
