import json
from ctx import get_ctx

def _load_ans(p):
    return set(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else set()

def _load_counts(p):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

def queue_read(args: dict):
    ctx = get_ctx(args); limit = int(args.get("limit", 20))
    if not ctx["inbox"].exists(): return {"items": []}
    ans = _load_ans(ctx["answered"])
    cnt_file = ctx["answered"].with_name("read_counts.json")
    counts = _load_counts(cnt_file)
    out = []; dirty_ans = False

    for line in ctx["inbox"].read_text(errors="ignore").splitlines():
        if not line.strip(): continue
        try: obj = json.loads(line)
        except Exception: continue
        upd = obj.get("update") if isinstance(obj.get("update"), dict) else None
        if upd:
            msg = upd.get("message") or upd.get("edited_message") or {}
            uid = str(upd.get("update_id") or "")
            cid = (msg.get("chat") or {}).get("id")
            txt = msg.get("text") or msg.get("caption") or ""
        else:
            uid = str(obj.get("update_id") or "")
            cid = obj.get("chat_id")
            txt = obj.get("text") or ""
        if not uid or uid in ans or not txt:
            continue
        seen_n = int(counts.get(uid, 0)) + 1
        counts[uid] = seen_n
        # اگر آیتمی بیش از 2 بار خوانده شد و تحویل نشد، قرنطینه شود تا صف قفل نماند
        if seen_n > 2:
            ans.add(uid)
            dirty_ans = True
            continue
        out.append({"update_id": uid, "source": obj.get("source", "tg1"), "chat_id": cid, "text": txt, "attempt": seen_n})

    cnt_file.parent.mkdir(parents=True, exist_ok=True)
    cnt_file.write_text(json.dumps(counts, ensure_ascii=False), encoding="utf-8")
    if dirty_ans:
        ctx["answered"].write_text(json.dumps(sorted(ans), ensure_ascii=False), encoding="utf-8")
    return {"items": out[-limit:]}

def mark_answered(args: dict):
    ctx = get_ctx(args); uid = str(args.get("update_id", ""))
    ans = _load_ans(ctx["answered"])
    if uid:
        ans.add(uid)
        ctx["answered"].parent.mkdir(parents=True, exist_ok=True)
        ctx["answered"].write_text(json.dumps(sorted(ans), ensure_ascii=False), encoding="utf-8")
    return {"ok": True}

TOOLS = {
    "queue_read": {"fn": lambda ctx, args: queue_read({**args, "_channel": ctx["channel"]}), "description": "Read newest unanswered Telegram messages from channel queue (with auto-quarantine against stuck items)", "params": {"type": "object", "properties": {"limit": {"type": "integer"}}}},
    "mark_answered": {"fn": lambda ctx, args: mark_answered({**args, "_channel": ctx["channel"]}), "description": "Mark a queue update_id as answered", "params": {"type": "object", "properties": {"update_id": {"type": "string"}}, "required": ["update_id"]}},
}
