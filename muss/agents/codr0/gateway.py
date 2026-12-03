#!/usr/bin/env python3
import argparse, importlib.util, json, os, signal, sys, threading, time, traceback
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

VERSION, SERVER_NAME = "1.0.0", "muss-gateway"
PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
BASE = Path(os.environ.get("GW_BASE", "/srv/ccil/muss/agents/codr0"))
MCP_OUT = Path(os.environ.get("GW_MCP_OUT", str(BASE / "mcp_out")))
CHANNELS_DIR = Path(os.environ.get("GW_CHANNELS", "/var/lib/ccil/.ch"))
HOST, PORT = os.environ.get("GW_HOST", "127.0.77.1"), int(os.environ.get("GW_PORT", "7100"))
DEFAULT_CHANNEL = os.environ.get("GW_DEFAULT_CHANNEL", "mcpv1")
WEBHOOK_SECRET = os.environ.get("TG_WEBHOOK_SECRET", "")
STARTED_AT, INFRA_MODULES, SKIP_PREFIXES = time.time(), {"ctx"}, ("_", "test_")
STATE, STATE_LOCK = {"tools": {}, "failed": {}, "modules": {}, "scanned_at": None}, threading.Lock()
EMPTY_SCHEMA = {"type": "object", "properties": {}}

def log(lvl, msg):
    print(f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} [{lvl}] {msg}", file=sys.stderr, flush=True)

def public_name(raw):
    n = str(raw).strip()
    return ("gw_" + n[6:]) if n.startswith("codr0_") else (n if n.startswith("gw_") else "gw_" + n)

class Tool:
    def __init__(self, name, module, fn, description="", params=None, cost=None, approval=False):
        self.name, self.module, self.fn = name, module, fn
        self.description = description or (fn.__doc__ or "").strip().split("\n")[0]
        self.params = params if isinstance(params, dict) else dict(EMPTY_SCHEMA)
        self.cost, self.approval = cost, bool(approval)
    def as_mcp(self):
        d = self.description + (f" (battery cost: {self.cost})" if self.cost is not None else "") + (" [requires UAC approval_id]" if self.approval else "")
        return {"name": self.name, "description": d, "inputSchema": self.params}

def discover():
    tools, failed, modules = {}, {}, {}
    if MCP_OUT.is_dir() and str(MCP_OUT) not in sys.path: sys.path.insert(0, str(MCP_OUT))
    for path in (sorted(MCP_OUT.glob("*.py")) if MCP_OUT.is_dir() else []):
        stem = path.stem
        if stem in INFRA_MODULES or stem == "__init__" or stem.startswith(SKIP_PREFIXES): continue
        try:
            spec = importlib.util.spec_from_file_location(stem, path)
            mod = importlib.util.module_from_spec(spec); sys.modules[stem] = mod; spec.loader.exec_module(mod)
            modules[stem] = mod
            entries = dict(mod.TOOLS) if isinstance(getattr(mod, "TOOLS", None), dict) else {a[5:]: getattr(mod, a) for a in dir(mod) if a.startswith("tool_") and callable(getattr(mod, a))}
            for rn, ent in entries.items():
                t = Tool(public_name(rn), stem, ent) if callable(ent) else (Tool(public_name(rn), stem, ent["fn"], ent.get("description",""), ent.get("params"), ent.get("cost"), ent.get("approval", False)) if isinstance(ent, dict) and callable(ent.get("fn")) else None)
                if t and t.name not in tools: tools[t.name] = t
        except Exception as exc:
            failed[stem] = f"{type(exc).__name__}: {exc}"; log("WARN", f"skip {stem}: {exc}")
    ctx_p = MCP_OUT / "ctx.py"
    if ctx_p.is_file():
        try:
            spec = importlib.util.spec_from_file_location("ctx", ctx_p)
            mod = importlib.util.module_from_spec(spec); sys.modules["ctx"] = mod; spec.loader.exec_module(mod); modules["ctx"] = mod
        except Exception as exc: failed["ctx"] = str(exc)
    tools["gw_health"] = Tool("gw_health", "gateway", lambda ctx, args: {"ok": True, "name": SERVER_NAME, "version": VERSION, "channel": ctx.get("channel"), "tools": sorted(STATE["tools"]), "failed_modules": dict(STATE["failed"]), "uptime_secs": round(time.time() - STARTED_AT, 1)}, "Gateway health check")
    with STATE_LOCK: STATE.update({"tools": tools, "failed": failed, "modules": modules, "scanned_at": datetime.now(timezone.utc).isoformat()})
    log("INFO", f"discovery: {len(tools)} tools from {len(modules)} modules")

def channel_ctx(ch):
    with STATE_LOCK: cm = STATE["modules"].get("ctx")
    if cm and callable(getattr(cm, "get_ctx", None)):
        try: return cm.get_ctx(ch)
        except Exception: pass
    sb = CHANNELS_DIR / ch / "sandbox"; sb.mkdir(parents=True, exist_ok=True)
    return {"channel": ch, "sandbox": str(sb), "manifest_path": str(CHANNELS_DIR / ch / "manifest.json"), "base": str(BASE)}

def tools_for_channel(ch):
    mp = CHANNELS_DIR / ch / "manifest.json"
    m = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {}
    allowed, blocked = m.get("allowed_tools"), {public_name(x) for x in (m.get("blocked_tools") or []) if isinstance(x, str)}
    with STATE_LOCK: all_t = dict(STATE["tools"])
    if isinstance(allowed, list) and allowed:
        allow_s = {public_name(x) for x in allowed if isinstance(x, str)}
        return {k: v for k, v in all_t.items() if k in allow_s and k not in blocked}
    return {k: v for k, v in all_t.items() if k not in blocked}

def handle_rpc(payload, ch):
    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0": return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid"}}, False
    m, rid, params = payload.get("method"), payload.get("id"), payload.get("params") or {}
    if m == "initialize": return {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": SERVER_NAME, "version": VERSION}}}, False
    if m == "ping": return {"jsonrpc": "2.0", "id": rid, "result": {}}, False
    if isinstance(m, str) and m.startswith("notifications/"): return None, True
    if m == "tools/list": return {"jsonrpc": "2.0", "id": rid, "result": {"tools": [t.as_mcp() for t in sorted(tools_for_channel(ch).values(), key=lambda x: x.name)]}}, False
    if m == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        tool = tools_for_channel(ch).get(name)
        if not tool: return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": f"unknown tool {name}"}], "isError": True}}, False
        if tool.approval and not args.get("approval_id"): return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": f"{name} requires approval_id"}], "isError": True}}, False
        try:
            res = tool.fn(channel_ctx(ch), args)
            txt = res if isinstance(res, str) else json.dumps(res, ensure_ascii=False)
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": txt}], "isError": False}}, False
        except Exception as e:
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}}, False
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {m}"}}, False

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def _send(self, code, data, ctype="application/json"):
        b = (data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        p = urlsplit(self.path).path
        if p == "/": return self._send(200, "muss-gateway ok\n", "text/plain; charset=utf-8")
        if p == "/health":
            with STATE_LOCK: return self._send(200, {"ok": True, "name": SERVER_NAME, "version": VERSION, "tools": sorted(STATE["tools"]), "failed_modules": dict(STATE["failed"]), "uptime_secs": round(time.time() - STARTED_AT, 1)})
        self._send(404, {"ok": False})
    def do_POST(self):
        p = urlsplit(self.path).path.rstrip("/")
        ch = self.headers.get("X-Muse-Channel") or self.headers.get("X-Channel") or (parse_qs(urlsplit(self.path).query).get("channel") or [DEFAULT_CHANNEL])[0]
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.loads(raw.decode("utf-8")) if raw else {}
        if p in ("/mcp/v1", "/mcp"):
            resp, is_notif = handle_rpc(body, ch)
            if is_notif or resp is None: self.send_response(202); self.send_header("Content-Length", "0"); self.end_headers(); return
            return self._send(200, resp)
        if p in ("/tg1", "/tg0", "/uac"):
            route = p.lstrip("/")
            if route == "uac":
                with STATE_LOCK: mods = dict(STATE["modules"])
                for mod in mods.values():
                    if callable(getattr(mod, "handle_uac_webhook", None)): mod.handle_uac_webhook(channel_ctx(DEFAULT_CHANNEL), body)
                return self._send(200, {"ok": True})
            msg = body.get("message") or body.get("edited_message") or {}
            txt = msg.get("text") or msg.get("caption") or ""
            if txt:
                q_file = BASE / "queue" / "inbox.jsonl"; q_file.parent.mkdir(parents=True, exist_ok=True)
                item = {"update_id": str(body.get("update_id", "")), "source": route, "chat_id": (msg.get("chat") or {}).get("id"), "sender_id": (msg.get("from") or {}).get("id"), "text": txt, "answered": False, "received_at": datetime.now(timezone.utc).isoformat()}
                with q_file.open("a", encoding="utf-8") as f: f.write(json.dumps(item, ensure_ascii=False) + "\n")
            return self._send(200, {"ok": True, "queued": bool(txt)})
        self._send(404, {"ok": False})

if __name__ == "__main__":
    discover()
    signal.signal(signal.SIGHUP, lambda *a: discover())
    srv = ThreadingHTTPServer((HOST, PORT), Handler); srv.daemon_threads = True
    log("INFO", f"{SERVER_NAME} {VERSION} on {HOST}:{PORT}")
    srv.serve_forever()
