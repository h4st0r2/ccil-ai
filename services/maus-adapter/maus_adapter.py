#!/usr/bin/env python3
import json, os, re, sqlite3, sys, time, urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, "/srv/ccil/agents")
sys.path.insert(0, "/srv/ccil/services")
from loader import AGENTS_ROOT, run_agent_tool

BASE_DIR = Path("/srv/ccil/services/maus-adapter")
USERS_FILE = BASE_DIR / "users.json"
USER_DB_DIR = BASE_DIR / "data" / "users"
USER_STORAGE_ROOT = Path("/srv/ccil/storage/users")
INST_DIR = Path("/srv/ccil/nuls/instances")

UAC_GATE_URL = "http://127.0.77.1:7010/api/v1/gate"
UAC_REQ_URL = "http://127.0.77.1:7010/uac/request"

def load_env() -> dict:
    env = {}
    ep = BASE_DIR / ".env"
    if ep.exists():
        for line in ep.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env

ENV = load_env()
HOST = ENV.get("MAUS_ADAPTER_HOST", "127.0.77.1")
PORT = int(ENV.get("MAUS_ADAPTER_PORT", "7030"))
API_TOKEN = ENV.get("MAUS_ADAPTER_TOKEN", "")

def get_user_profile(user_id: str) -> dict | None:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", user_id or "admin") or "admin"
    data = json.loads(USERS_FILE.read_text(encoding="utf-8"))
    prof = data.get("users", {}).get(safe_id)
    if not prof or not prof.get("enabled", False):
        return None
    prof["user_id"] = safe_id
    return prof

def get_user_db(user_id: str) -> sqlite3.Connection:
    USER_DB_DIR.mkdir(parents=True, exist_ok=True)
    db_path = USER_DB_DIR / f"{user_id}.db"
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            core TEXT DEFAULT 'forge'
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            action TEXT NOT NULL,
            decision TEXT NOT NULL,
            detail TEXT DEFAULT ''
        )
    """)
    conn.commit()
    return conn

def check_uac_gate(user_id: str, role: str, target: str) -> tuple[str, str]:
    perm = "write" if role == "owner" else "read"
    payload = {
        "actor": f"maus:{user_id}",
        "channel": "maus_adapter",
        "perm": perm,
        "target": target,
    }
    try:
        req = urllib.request.Request(
            UAC_GATE_URL,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        res = json.loads(urllib.request.urlopen(req, timeout=5).read().decode("utf-8"))
        decision = str(res.get("decision") or res.get("status") or "ALLOW").upper()
        reason = str(res.get("reason") or "")
        if decision == "ASK":
            req2 = urllib.request.Request(
                UAC_REQ_URL,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req2, timeout=5).read()
        return decision, reason
    except Exception as e:
        return "DENY", f"UAC unreachable: {e}"

def select_core(text: str, default_core: str) -> str:
    q = text.lower()
    if any(k in q for k in ("پادکست", "تصویر", "عکس", "فایل", "سند", "podcast", "image")):
        return "prism"
    if any(k in q for k in ("جستجو", "خزنده", "لینک", "تحقیق", "crawl", "search")):
        return "intel"
    if any(k in q for k in ("دیسک", "درایو", "بکاپ", "تخلیه", "swp", "storage")):
        return "ops"
    return default_core if default_core in ("forge", "prism", "intel", "ops") else "forge"

def execute_with_core(user_prof: dict, user_text: str) -> tuple[str, str]:
    uid = user_prof["user_id"]
    user_dir = USER_STORAGE_ROOT / uid
    user_dir.mkdir(parents=True, exist_ok=True)

    core = select_core(user_text, user_prof.get("default_core", "forge"))
    cfg = json.loads((INST_DIR / core / "config.json").read_text(encoding="utf-8"))
    id_file = INST_DIR / core / "workspace" / "IDENTITY.md"
    identity = id_file.read_text(encoding="utf-8") if id_file.exists() else core

    conn = get_user_db(uid)
    limit = int(user_prof.get("max_history", 15))
    hist_rows = conn.execute("SELECT role, content FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    history = [{"role": r["role"], "content": r["content"]} for r in reversed(hist_rows)]

    # استعلام از UAC برای انتخاب پویا بین 9router، mcpv1 و mcpv2
    uac_req = urllib.request.Request(
        "http://127.0.77.1:7010/uac/decide",
        data=json.dumps({"agent": f"maus:{uid}", "preferred": user_prof.get("preferred_route", "")}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    route_dec = json.loads(urllib.request.urlopen(uac_req, timeout=5).read().decode("utf-8"))
    if not route_dec.get("allowed"):
        raise RuntimeError(route_dec.get("message", "UAC blocked all routes"))

    selected_route = route_dec["selected"]
    sys_prompt = (
        f"{identity}\n"
        f"کاربر فعلی: {uid} | مسیر فعال تاییدشده توسط UAC: {selected_route}\n"
        "پاسخ را کاملاً طبیعی، روان، واضح و کامل (بدون جملات بریده یا کدهای وضعیتی تلگرافی) به همان زبان پیام کاربر بنویس."
    )

    if selected_route.startswith("mcpv"):
        # اجرای درخواست از طریق کانال انتخابی mcp-hub (mcpv1 یا mcpv2)
        mcp_payload = {
            "jsonrpc": "2.0",
            "id": int(time.time()),
            "method": "tools/list",
            "params": {}
        }
        mcp_req = urllib.request.Request(
            route_dec["url"],
            data=json.dumps(mcp_payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-MCP-Channel": selected_route, "X-CCIL-Agent": f"maus:{uid}"},
            method="POST",
        )
        mcp_res = json.loads(urllib.request.urlopen(mcp_req, timeout=15).read().decode("utf-8"))
        tools = [t.get("name") for t in (mcp_res.get("result") or {}).get("tools", [])]
        reply = f"[مسیر فعال UAC: {selected_route}] کانال متصل است. ابزارهای در دسترس: {', '.join(tools) if tools else 'بدون ابزار خارجی'}"
        return f"{core}:{selected_route}", reply

    prov = cfg["models"]["providers"]["9R"]
    raw_m = cfg["agents"]["defaults"]["model"]["primary"]
    model = raw_m.split("/", 1)[1] if "/" in raw_m else raw_m
    messages = [{"role": "system", "content": sys_prompt}] + history + [{"role": "user", "content": user_text}]

    req = urllib.request.Request(
        f"{prov['base_url']}/chat/completions",
        data=json.dumps({"model": model, "temperature": 0.6, "messages": messages, "stream": False}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {prov['api_key']}"},
        method="POST",
    )
    res = _post_llm(req)
    reply = res["choices"][0]["message"]["content"].strip()
    return f"{core}:{selected_route}", reply


def _post_llm(req):
    for attempt in range(3):
        try:
            raw_body = urllib.request.urlopen(req, timeout=60).read().decode("utf-8").strip()
            last_line = [l.removeprefix("data: ").strip() for l in raw_body.splitlines() if l.strip() and l.strip() != "data: [DONE]"][-1]
            obj, _ = json.JSONDecoder().raw_decode(last_line)
            return obj
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(1.5)

class AdapterHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code: int, obj: dict):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _auth_ok(self) -> bool:
        if not API_TOKEN:
            return True
        auth = self.headers.get("Authorization", "")
        x_tok = self.headers.get("X-Adapter-Token", "")
        return auth == f"Bearer {API_TOKEN}" or x_tok == API_TOKEN

    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/")
        if path in ("", "/health"):
            self._send(200, {"ok": True, "service": "ccil-maus-adapter", "uac_gate": UAC_GATE_URL})
            return
        if not self._auth_ok():
            self._send(401, {"error": {"message": "Unauthorized"}})
            return
        if path == "/v1/models":
            self._send(200, {
                "object": "list",
                "data": [
                    {"id": "ccil-governed", "object": "model", "owned_by": "ccil-uac"},
                    {"id": "ccil-forge", "object": "model", "owned_by": "ccil-uac"},
                    {"id": "ccil-prism", "object": "model", "owned_by": "ccil-uac"},
                ],
            })
            return
        self._send(404, {"error": {"message": "Not found"}})

    def do_POST(self):
        if not self._auth_ok():
            self._send(401, {"error": {"message": "Unauthorized"}})
            return
        ln = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(ln).decode("utf-8")) if ln else {}
        path = urlparse(self.path).path.rstrip("/")

        if path not in ("/v1/chat/completions", "/maus/chat"):
            self._send(404, {"error": {"message": "Not found"}})
            return

        user_id = self.headers.get("X-User-Id") or body.get("user") or "admin"
        prof = get_user_profile(user_id)
        if not prof:
            self._send(403, {"error": {"message": f"User '{user_id}' is not enabled in CCIL."}})
            return

        msgs = body.get("messages") or []
        user_text = ""
        if msgs:
            last = msgs[-1].get("content", "")
            user_text = last if isinstance(last, str) else json.dumps(last, ensure_ascii=False)
        else:
            user_text = str(body.get("text") or "").strip()

        if not user_text:
            self._send(400, {"error": {"message": "Empty prompt"}})
            return

        uid = prof["user_id"]
        now = datetime.now(timezone.utc).isoformat()
        decision, reason = check_uac_gate(uid, prof.get("role", "member"), f"maus_chat:{uid}")

        conn = get_user_db(uid)
        conn.execute("INSERT INTO audit_log (ts, action, decision, detail) VALUES (?, 'chat', ?, ?)", (now, decision, reason))
        conn.commit()

        if decision == "DENY":
            conn.close()
            self._send(403, {"error": {"message": f"Blocked by UAC Gate: {reason}"}})
            return
        if decision == "ASK":
            conn.close()
            reply_txt = "⏳ درخواست شما برای تایید امنیتی به کارت UAC ادمین ارسال شد."
            core = "uac"
        else:
            try:
                core, reply_txt = execute_with_core(prof, user_text)
                conn.execute("INSERT INTO messages (ts, role, content, core) VALUES (?, 'user', ?, ?)", (now, user_text, core))
                conn.execute("INSERT INTO messages (ts, role, content, core) VALUES (?, 'assistant', ?, ?)", (datetime.now(timezone.utc).isoformat(), reply_txt, core))
                conn.commit()
            except Exception as e:
                conn.close()
                self._send(502, {"error": {"message": f"Core execution error: {e}"}})
                return
        conn.close()

        if path == "/maus/chat":
            self._send(200, {"ok": True, "user_id": uid, "core": core, "reply": reply_txt})
            return

        cid = f"chatcmpl-{int(time.time())}"
        created = int(time.time())
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            chunk1 = {
                "id": cid, "object": "chat.completion.chunk", "created": created,
                "model": f"ccil-{core}",
                "choices": [{"index": 0, "delta": {"role": "assistant", "content": reply_txt}, "finish_reason": None}]
            }
            chunk2 = {
                "id": cid, "object": "chat.completion.chunk", "created": created,
                "model": f"ccil-{core}",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]
            }
            self.wfile.write(f"data: {json.dumps(chunk1, ensure_ascii=False)}\n\n".encode("utf-8"))
            self.wfile.write(f"data: {json.dumps(chunk2, ensure_ascii=False)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        self._send(200, {
            "id": cid,
            "object": "chat.completion",
            "created": created,
            "model": f"ccil-{core}",
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": reply_txt},
                "finish_reason": "stop",
            }],
        })

if __name__ == "__main__":
    ThreadingHTTPServer((HOST, PORT), AdapterHandler).serve_forever()
