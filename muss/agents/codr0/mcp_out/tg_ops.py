import json, os, urllib.request
from pathlib import Path
from queue_ops import mark_answered

def _tokens():
    env = dict(os.environ)
    for f in Path("/srv/ccil").glob("**/.env"):
        for line in f.read_text(errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1); env.setdefault(k.strip(), v.strip().strip("'\""))
    return env

def _pick_tok(source: str):
    e = _tokens(); s = (source or "tg1").lower()
    if "muss" in s: return e.get("MUSS_BOT_TOKEN") or e.get("TELEGRAM_BOT_TOKEN", "")
    if "nuls" in s: return e.get("NULS_BOT_TOKEN") or e.get("TELEGRAM_BOT_TOKEN", "")
    if "uac" in s: return e.get("UAC_BOT_TOKEN") or e.get("TELEGRAM_BOT_TOKEN", "")
    return e.get("CODR1_BOT_TOKEN", "") if s == "tg0" else e.get("TELEGRAM_BOT_TOKEN", "")

def _call(token, method, payload):
    if not token: return {"ok": False, "error": "missing_token"}
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    try: return json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
    except Exception as e: return {"ok": False, "error": str(e)}

def telegram_send(args: dict):
    e = _tokens()
    cid = args.get("chat_id")
    if not cid or int(cid) == 0:
        cid = int(e.get("ADMIN_TELEGRAM_ID") or 0)
    res = _call(_pick_tok(args.get("source", "tg1")), "sendMessage", {"chat_id": cid, "text": args.get("text", "")})
    # چه ارسال موفق باشد چه به دلیل آیدی نامعتبر رد شود، برای جلوگیری از قفل صف mark_answered ثبت می‌شود
    if args.get("update_id"):
        mark_answered(args)
    return {"ok": bool(res.get("ok")), "error": res.get("error", "")}

def telegram_send_photo(args: dict):
    res = _call(_pick_tok(args.get("source", "tg1")), "sendPhoto", {"chat_id": args.get("chat_id"), "photo": args.get("photo_url"), "caption": args.get("caption", "")})
    return {"ok": bool(res.get("ok"))}

def telegram_send_document(args: dict):
    res = _call(_pick_tok(args.get("source", "tg1")), "sendDocument", {"chat_id": args.get("chat_id"), "document": args.get("document_url"), "caption": args.get("caption", "")})
    return {"ok": bool(res.get("ok"))}

TOOLS = {
    "telegram_send": {"fn": lambda ctx, args: telegram_send({**args, "_channel": ctx["channel"]}), "description": "Send Telegram message auto-routed by source (tg1, tg0, muss, nuls, uac, uac_debugger)", "params": {"type": "object", "properties": {"chat_id": {"type": "integer"}, "text": {"type": "string"}, "update_id": {"type": "string"}, "source": {"type": "string"}}, "required": ["chat_id", "text"]}},
    "telegram_send_photo": {"fn": lambda ctx, args: telegram_send_photo({**args, "_channel": ctx["channel"]}), "description": "Send a photo to Telegram", "params": {"type": "object", "properties": {"chat_id": {"type": "integer"}, "photo_url": {"type": "string"}, "caption": {"type": "string"}, "source": {"type": "string"}}, "required": ["chat_id", "photo_url"]}},
    "telegram_send_document": {"fn": lambda ctx, args: telegram_send_document({**args, "_channel": ctx["channel"]}), "description": "Send a document to Telegram", "params": {"type": "object", "properties": {"chat_id": {"type": "integer"}, "document_url": {"type": "string"}, "caption": {"type": "string"}, "source": {"type": "string"}}, "required": ["chat_id", "document_url"]}},
}
