import re, urllib.request
from ctx import get_ctx, safe_path, is_hidden

def web_fetch(args: dict):
    req = urllib.request.Request(args.get("url", ""), headers={"User-Agent": "CCIL-Codr0/1.0"})
    raw = urllib.request.urlopen(req, timeout=15).read().decode("utf-8", errors="ignore")
    return {"url": args.get("url"), "text": re.sub(r"<[^>]+>", " ", raw)[:20000]}

def file_list(args: dict):
    t = safe_path(get_ctx(args), args.get("path", "."))
    if not t or not t.exists(): raise ValueError("path not in sandbox")
    return {"path": str(t.name), "files": [p.name for p in t.iterdir() if not is_hidden(p)]}

def file_read(args: dict):
    t = safe_path(get_ctx(args), args.get("path", ""))
    if not t or not t.exists(): raise ValueError("file not in sandbox")
    return {"path": t.name, "text": t.read_text(errors="ignore")[:20000]}

def file_write(args: dict):
    t = safe_path(get_ctx(args), args.get("path", ""))
    if not t: raise ValueError("path outside sandbox")
    t.parent.mkdir(parents=True, exist_ok=True); t.write_text(args.get("content", ""), encoding="utf-8")
    return {"ok": True, "path": t.name}

TOOLS = {
    "web_fetch": {"fn": lambda ctx, args: web_fetch({**args, "_channel": ctx["channel"]}), "description": "Fetch a web page and return plain text", "params": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
    "file_list": {"fn": lambda ctx, args: file_list({**args, "_channel": ctx["channel"]}), "description": "List files inside channel sandbox", "params": {"type": "object", "properties": {"path": {"type": "string"}}}},
    "file_read": {"fn": lambda ctx, args: file_read({**args, "_channel": ctx["channel"]}), "description": "Read a text file inside channel sandbox", "params": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    "file_write": {"fn": lambda ctx, args: file_write({**args, "_channel": ctx["channel"]}), "description": "Write a file inside channel sandbox", "approval": True, "params": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}, "approval_id": {"type": "string"}}, "required": ["path", "content"]}},
}
