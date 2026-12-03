import json, os, sqlite3, subprocess, urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = Path("/srv/ccil")
UAC_DB = BASE / "services/uac/uac.db"

SERVICES = [
    "ccil-uac",
    "codr0",
    "ccil-muss-spokesperson",
    "ccil-nuls-spokesperson",
    "ccil-mcp-hub",
    "ccil-maus-adapter",
    "openmausbot",
    "9router",
    "nullhub",
]

def _get_tg_creds():
    token, chat_id = "", "274004907"
    env_p = BASE / "services/uac/.env"
    if env_p.exists():
        for line in env_p.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                if "BOT_TOKEN" in k or "UAC_TOKEN" in k:
                    token = v.strip().strip('"').strip("'")
                elif "ADMIN_CHAT" in k or "CHAT_ID" in k:
                    chat_id = v.strip().strip('"').strip("'")
    return token, chat_id

def _send_tg_alert(text: str, notif_id: int):
    token, chat_id = _get_tg_creds()
    if not token:
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "reply_markup": {
            "inline_keyboard": [[
                {"text": f"🔍 باز کردن پرونده #{notif_id}", "callback_data": f"uac:ntf:open:{notif_id}"},
                {"text": "🛠 ارجاع به dbugr", "callback_data": f"uac:ntf:act:{notif_id}:dispatch"}
            ]]
        }
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception:
        pass

def check_and_heal():
    import sys
    sys.path.insert(0, str(BASE / "services/uac"))
    from funcs.notif_ledger import log_notification

    broken = []
    for svc in SERVICES:
        st = subprocess.run(["systemctl", "is-active", svc], capture_output=True, text=True).stdout.strip()
        if st != "active":
            # تلاش برای خودترمیمی فوری سرویس
            subprocess.run(["systemctl", "restart", svc], check=False)
            new_st = subprocess.run(["systemctl", "is-active", svc], capture_output=True, text=True).stdout.strip()
            tail_log = subprocess.run(
                ["journalctl", "-u", svc, "-n", "12", "--no-pager"],
                capture_output=True, text=True
            ).stdout.strip()[-600:]
            broken.append((svc, st, new_st, tail_log))

    for svc, old_st, new_st, tail_log in broken:
        title = f"خطا و توقف سرویس {svc} (وضعیت جدید: {new_st})"
        body = f"سرویس {svc} در وضعیت {old_st} شناسایی شد و Watchdog دستور restart صادر کرد.\n\nآخرین لاگ خطا:\n{tail_log}"
        nid = log_notification("watchdog-sentinel", title, body, urgency="urgent", dav_note="نیاز به بررسی ریشه کرش توسط dbugr در صورت تکرار")
        _send_tg_alert(
            f"🚨 <b>[هشدار مرکزی Watchdog · پرونده #{nid}]</b>\n"
            f"• <b>سرویس:</b> <code>{svc}</code> ({old_st} ➔ {new_st})\n"
            f"• <b>دستور مشاهده:</b> /ntf_{nid}\n"
            f"💬 <i>برای دستور دادن روی این پیام Reply کنید یا پرونده را باز کنید.</i>",
            nid
        )

    print(json.dumps({"checked": len(SERVICES), "incidents": len(broken)}, ensure_ascii=False))

if __name__ == "__main__":
    check_and_heal()
