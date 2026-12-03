
def dbg_history(args: dict):
    import sys
    sys.path.insert(0, "/srv/ccil/services/uac")
    from funcs.dbg_mgr import get_recent_changes_and_history
    return get_recent_changes_and_history(int(args.get("limit", 15)))
import json, urllib.request
from datetime import datetime, timezone
from ctx import BASE_DIR, get_ctx

def uac_request(args: dict):
    ctx = get_ctx(args)
    payload = {"agent": args.get("agent", "codr"), "channel": ctx["channel"], "route": args.get("target", "general"), "title": args.get("title", "")}
    req = urllib.request.Request("http://127.0.77.1:7010/api/v1/gate", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req, timeout=8).read().decode())

def nullclaw_dispatch(args: dict):
    ctx = get_ctx(args); q = BASE_DIR / "queue" / "nullclaw.jsonl"
    job = {"channel": ctx["channel"], "task": args.get("task", ""), "kind": args.get("kind", "task"), "payload": args.get("payload") or {}, "approval_id": args.get("approval_id"), "ts": datetime.now(timezone.utc).isoformat()}
    with open(q, "a", encoding="utf-8") as f: f.write(json.dumps(job, ensure_ascii=False) + "\n")
    return {"ok": True, "queued": True}

def health(args: dict):
    return {"ok": True, "service": "codr0-mcp-out", "status": "isolated"}

TOOLS = {
    "dbg_history": {"fn": lambda ctx, args: dbg_history(args), "description": "Get debugger mode (dbg vs dbg(root)), active scope, recent debug commands, UAC gate logs, and recently modified files", "params": {"type": "object", "properties": {"limit": {"type": "integer"}}}},
    "uac_request": {"fn": lambda ctx, args: uac_request({**args, "_channel": ctx["channel"]}), "description": "Request admin approval via UAC", "params": {"type": "object", "properties": {"title": {"type": "string"}, "detail": {"type": "string"}, "target": {"type": "string"}}, "required": ["title"]}},
    "nullclaw_dispatch": {"fn": lambda ctx, args: nullclaw_dispatch({**args, "_channel": ctx["channel"]}), "description": "Queue a task for NullClaw (requires UAC approval_id)", "approval": True, "params": {"type": "object", "properties": {"task": {"type": "string"}, "kind": {"type": "string"}, "payload": {"type": "object"}, "approval_id": {"type": "string"}}, "required": ["task", "approval_id"]}},
}
