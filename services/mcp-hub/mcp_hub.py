import sys
sys.path.insert(0, '/srv/ccil/services/uac')
from funcs.battery_tehran import get_battery_report, save_channel_manifest
#!/usr/bin/env python3
import json, os, re, secrets, sqlite3, urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

def _get_expected_token(ch: str) -> str:
    env_map = {}
    ep = Path("/srv/ccil/services/mcp-hub/.env")
    if ep.exists():
        for l in ep.read_text(encoding="utf-8").splitlines():
            if "=" in l and not l.strip().startswith("#"):
                k, v = l.split("=", 1)
                env_map[k.strip()] = v.strip().strip('"').strip("'")
    num = ch.replace("mcpv", "")
    return env_map.get(f"MCP_V{num}_TOKEN") or env_map.get("MCP_TOKEN") or ""

from urllib.parse import parse_qs, urlparse

HUB_DIR = Path("/srv/ccil/services/mcp-hub")
ROUTES_FILE = HUB_DIR / "mcp_routes.json"
LOG_FILE = HUB_DIR / "mcp_hub.log"
HUB_TOKEN = os.environ.get("MCP_HUB_TOKEN", "")

NATIVE_TOOLS = [
    {
        "name": "mcpv_bootstrap",
        "description": "Fetch canonical CCIL operational rules, anti-lock queue protocol, and active shift schedule for this mcpv channel.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "ment_health_report",
        "description": "Read the latest CCIL infrastructure & NullHub health audit.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "uac_battery_status",
        "description": "Check remaining daily battery quota for CCIL agents and Muse channels.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "registry_lookup",
        "description": "Query fast compiled CCIL registry (council.db) for allowed tools and costs.",
        "inputSchema": {
            "type": "object",
            "properties": {"agent_id": {"type": "string"}},
            "required": ["agent_id"],
        },
    },
]

def log(msg):
    line = f"{datetime.now(timezone.utc).isoformat()} {msg}\n"
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass

def forward_rpc(url, payload):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))

def check_uac_gate(agent: str, target: str) -> dict:
    try:
        return forward_rpc("http://127.0.77.1:7010/uac/gate", {"agent": agent, "target": target})
    except Exception as e:
        return {"allowed": False, "message": f"UAC Gate unreachable: {e}"}

def run_native_tool(name, args):
    if name == "mcpv_bootstrap":
        ch = args.get("_channel", "mcpv1")
        return json.dumps({
            "identity": {
                "system": "CCIL Autonomous Intelligence & Research Infrastructure",
                "channel": ch,
                "mission": "تو بازوی اجرایی و پژوهشی مستقل سیستم CCIL هستی که از طریق درگاه مرکزی با ربات‌های تلگرام، مخزن دانش و هسته نظارتی UAC کار می‌کنی."
            },
            "core_workflows": {
                "1_queue_and_telegram": "پیام‌های ورودی را از gw_queue_read بخوان، پردازش کن، پاسخ را با gw_telegram_send بفرست و بلافاصله gw_mark_answered بزن.",
                "2_governance_uac": "برای هر عملیات حساس یا تغییردهنده فایل/سیستم، ابتدا از uac_request مجوز بگیر و مصرف سهمیه خودت را با uac_battery_status گزارش بده.",
                "3_research_methodology": "در کارهای پژوهشی از دو رویکرد غیرخطی شکافت (تفکیک موضوعات چسبیده و پیشنهاد نقاط گسست با مشورت کاربر) و بافت (آموزش پله‌به‌پله از سطح پایه تا مرز علم روز با سنجش سطح کاربر) پیروی کن."
            },
            "anti_lock_rules": [
                "1. در هر اجرای زمان‌بندی‌شده فقط یک‌بار gw_queue_read را صدا بزن.",
                "2. فقط زمانی ساعت last_activity.txt را به الان تغییر بده و به بازه ۱ دقیقه‌ای برگرد که یک update_id کاملاً جدید (که در seen_ids.txt نیست) آمده باشد.",
                "3. هر update_id پردازش‌شده را بلافاصله در seen_ids.txt ثبت و gw_mark_answered را اجرا کن تا صف هرگز قفل نشود.",
                "4. نردبان تطبیقی ۳ پله‌ای: فعال (<۶۰ دقیقه از آخرین پیام جدید) -> هر ۱ دقیقه | نیمه‌فعال (>۳ ساعت بی‌کاری) -> هر ۳۰ دقیقه | خواب شبانه -> هر ۶۰ دقیقه یا توقف."
            ],
            "battery": get_battery_report(ch)
        }, ensure_ascii=False)
    if name == "ment_health_report":
        p = Path("/srv/ccil/muss/ment/reports/latest.json")
        return p.read_text(encoding="utf-8") if p.exists() else '{"error": "No report yet"}'
    if name == "uac_battery_status":
        ch=args.get("_channel","mcpv1"); upd={k:args[k] for k in ("used_pct","reset_wd","reset_h","reset_m") if k in args}
        if upd: upd["configured"]=True; save_channel_manifest(ch,upd)
        return get_battery_report(ch)["summary"]

    if name == "registry_lookup":
        agent_id = str(args.get("agent_id", "codr0"))
        db = Path("/srv/ccil/registry/compiled/council.db")
        if not db.exists():
            return '{"error": "council.db missing"}'
        conn = sqlite3.connect(db)
        rows = conn.execute("SELECT section, item_id, access, risk, battery_cost, endpoint FROM registry_items WHERE agent_id=?", (agent_id,)).fetchall()
        conn.close()
        return json.dumps({"agent_id": agent_id, "items": [{"section": r[0], "id": r[1], "access": r[2], "risk": r[3], "battery_cost": r[4], "endpoint": r[5]} for r in rows]}, ensure_ascii=False)
    return '{"error": "Unknown native tool"}'

class MCPHubHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        log(f"{self.address_string()} {fmt % args}")

    def _channel_id(self) -> str:
        hdr = self.headers.get("X-MCP-Channel", "").strip()
        if re.match(r"^mcpv\d+$", hdr): return hdr
        m = re.search(r"/mcp/v([0-9]+)", urlparse(self.path).path)
        return f"mcpv{m.group(1)}" if m else "invalid"
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self, channel: str):
        if channel == "invalid":
            return False
        expected = _get_expected_token(channel) if channel != "mcpv1" else (HUB_TOKEN or _get_expected_token(channel))
        if not expected:
            return True
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer ") and secrets.compare_digest(auth[7:].strip(), expected):
            return True
        qs = parse_qs(urlparse(self.path).query)
        q_tok = (qs.get("token") or [""])[0]
        return bool(q_tok and secrets.compare_digest(q_tok, expected))

    def do_GET(self):
        ch = self._channel_id()
        self._send(200, {"ok": True, "service": "ccil-mcp-hub", "channel": ch, "gatekeeper": "uac-active"})

    def do_POST(self):
        channel = self._channel_id()
        if not self._authorized(channel):
            self._send(401, {"jsonrpc": "2.0", "error": {"code": -32001, "message": f"Unauthorized on {channel}: Invalid Bearer Token"}})
            return

        length = int(self.headers.get("Content-Length") or 0)
        rpc = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        rpc_id = rpc.get("id")
        method = rpc.get("method", "")
        params = rpc.get("params") or {}
        routes = json.loads(ROUTES_FILE.read_text(encoding="utf-8")).get("backends", {})

        if method == "initialize":
            self._send(200, {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": f"ccil-mcp-router-{channel}", "version": "2.0.0"},
                    "capabilities": {"tools": {}},
                },
            })
            return

        if method == "notifications/initialized":
            self._send(200, {"jsonrpc": "2.0", "result": {}})
            return

        if method == "tools/list":
            all_tools = list(NATIVE_TOOLS)
            for b_name, b_cfg in routes.items():
                if not b_cfg.get("enabled"):
                    continue
                try:
                    resp = forward_rpc(b_cfg["url"], {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
                    for t in (resp.get("result") or {}).get("tools", []):
                        t_copy = dict(t)
                        t_copy["name"] = t["name"] if t["name"].startswith(f"{b_name}_") else f"{b_name}_{t['name']}"
                        all_tools.append(t_copy)
                except Exception as e:
                    log(f"tools/list backend {b_name} err: {e}")
            self._send(200, {"jsonrpc": "2.0", "id": rpc_id, "result": {"tools": all_tools}})
            return

        if method == "tools/call":
            t_name = params.get("name", "")
            t_args = dict(params.get("arguments") or {}); t_args["_channel"] = channel
            caller = self.headers.get("X-CCIL-Agent") or t_args.get("_agent") or channel

            # مرحله ۱ گلوگاه UAC: آیا خود کانال (مثلاً mcp1 یا mcp2) باز است؟
            ch_gate = check_uac_gate(caller, channel)
            if not ch_gate.get("allowed"):
                self._send(200, {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "result": {"isError": True, "content": [{"type": "text", "text": ch_gate.get("message", f"Channel {channel} blocked by UAC")}]}
                })
                return

            # مرحله ۲ گلوگاه UAC: آیا ابزار درخواستی مجاز است و شارژ دارد؟
            tool_gate = check_uac_gate(caller, t_name)
            if not tool_gate.get("allowed"):
                self._send(200, {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "result": {"isError": True, "content": [{"type": "text", "text": tool_gate.get("message", f"Tool {t_name} blocked by UAC")}]}
                })
                return

            native_names = {t["name"] for t in NATIVE_TOOLS}
            if t_name in native_names:
                text_out = run_native_tool(t_name, t_args)
                self._send(200, {"jsonrpc": "2.0", "id": rpc_id, "result": {"content": [{"type": "text", "text": text_out}]}})
                return

            for b_name, b_cfg in routes.items():
                prefix = f"{b_name}_"
                if t_name.startswith(prefix) and b_cfg.get("enabled"):
                    real_name = t_name if b_name == "gw" else t_name[len(prefix):]
                    try:
                        resp = forward_rpc(b_cfg["url"], {
                            "jsonrpc": "2.0",
                            "id": rpc_id,
                            "method": "tools/call",
                            "params": {"name": real_name, "arguments": t_args},
                        })
                        self._send(200, resp)
                    except Exception as e:
                        self._send(200, {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32000, "message": str(e)}})
                    return

            self._send(200, {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32601, "message": f"Tool not found: {t_name}"}})
            return

        self._send(200, {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32601, "message": f"Unsupported method: {method}"}})

if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.77.1", 7101), MCPHubHandler).serve_forever()
