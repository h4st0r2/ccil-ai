from datetime import datetime, timedelta, timezone
from .db import AGENTS, get_db
from .jit_notify import send_jit_card
from .tg_client import ADMIN_ID, tg_call

def send_red_alert(actor: str, perm: str, target: str):
    if not ADMIN_ID:
        return
    kb = {"inline_keyboard": [
        [
            {"text": "🔵 پرسیدن", "callback_data": f"uac:upg:{actor}:{perm}:2"},
            {"text": "🟡 یادگیری", "callback_data": f"uac:upg:{actor}:{perm}:3"},
            {"text": "🟢 مجاز", "callback_data": f"uac:upg:{actor}:{perm}:1"},
        ],
        [{"text": "🔇 نادیده بگیر", "callback_data": "uac:noop"}]
    ]}
    txt = (
        f"🛑 <b>[UAC · هشدار خط قرمز]</b>\n"
        f"🤖 <b>ایجنت:</b> <code>{actor}</code> | 🔑 <b>دسترسی:</b> <code>{perm}</code>\n"
        f"🎯 <b>هدف مسدودشده:</b> <code>{target}</code>\n\n"
        f"<i>این عملیات روی وضعیت 🔴 خط قرمز است و متوقف شد. برای تغییر سطح دسترسی انتخاب کنید:</i>"
    )
    tg_call("sendMessage", {"chat_id": ADMIN_ID, "text": txt, "parse_mode": "HTML", "reply_markup": kb})

def evaluate_request(body: dict):
    raw = str(body.get("agent", "codr")).strip().lower()
    ch = str(body.get("channel", "")).strip().lower()
    actor = "codr" if raw.startswith("mcpv") else (raw if raw in AGENTS else "codr")
    channel = raw if raw.startswith("mcpv") else (ch if ch.startswith("mcpv") else "mcpv1")
    target = str(body.get("route") or body.get("tool") or body.get("target") or "read").lower()
    perm = "web" if any(k in target for k in ["web","fetch","search","crawl","scout"]) else ("write" if any(k in target for k in ["write","save","github","gdrive","swp"]) else ("exec" if any(k in target for k in ["exec","dispatch","restart","nullclaw"]) else ("telegram" if any(k in target for k in ["telegram","send"]) else "read")))
    if actor == "uac":
        return {"allowed": True, "actor": "uac", "channel": channel, "perm": perm}

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    conn = get_db()
    p_row = conn.execute("SELECT state FROM agent_perms WHERE agent=? AND perm=?", (actor, perm)).fetchone()
    state = p_row["state"] if p_row else 0
    if state == 0:
        cutoff = (now - timedelta(seconds=60)).isoformat()
        recent = conn.execute("SELECT 1 FROM gate_logs WHERE actor=? AND perm=? AND decision='DENIED' AND ts > ?", (actor, perm, cutoff)).fetchone()
        conn.execute("INSERT INTO gate_logs (ts, actor, channel, perm, target, decision, reason) VALUES (?, ?, ?, ?, ?, 'DENIED', 'خط قرمز')", (now_iso, actor, channel, perm, target))
        conn.commit(); conn.close()
        if not recent:
            send_red_alert(actor, perm, target)
        return {"allowed": False, "reason": f"دسترسی '{perm}' برای '{actor}' روی خط قرمز است (هشدار به ادمین ارسال شد)."}

    app_id = str(body.get("approval_id") or "").strip()
    approved_ok = False
    if app_id.startswith("jit_"):
        jit_row = conn.execute("SELECT id FROM gate_logs WHERE actor=? AND perm=? AND target=? AND decision='JIT_GRANTED' AND reason=?", (actor, perm, target, app_id)).fetchone()
        if jit_row:
            approved_ok = True
            conn.execute("UPDATE gate_logs SET decision='JIT_USED' WHERE id=?", (jit_row["id"],))
    elif app_id:
        dec_row = conn.execute("SELECT 1 FROM decisions WHERE id=? AND agent=? AND target=? AND status='approved'", (app_id, actor, target)).fetchone()
        if dec_row:
            approved_ok = True

    if state in (2, 3) and not approved_ok:
        if state == 3 and conn.execute("SELECT 1 FROM learned_patterns WHERE agent=? AND perm=? AND pattern=?", (actor, perm, target)).fetchone():
            conn.execute("INSERT INTO gate_logs (ts, actor, channel, perm, target, decision, reason) VALUES (?, ?, ?, ?, ?, 'ALLOWED', 'الگوی یادگرفته')", (now_iso, actor, channel, perm, target))
            conn.commit(); conn.close()
            return {"allowed": True, "actor": actor, "channel": channel, "perm": perm}
        req_id = f"jit_{int(now.timestamp()*1000)}"
        conn.execute("INSERT INTO gate_logs (ts, actor, channel, perm, target, decision, reason) VALUES (?, ?, ?, ?, ?, 'ASK', ?)", (now_iso, actor, channel, perm, target, req_id))
        conn.commit(); conn.close()
        send_jit_card(state, actor, perm, target, req_id)
        return {"allowed": False, "pending": True, "approval_id": req_id, "reason": "نیازمند تایید ادمین"}

    conn.execute("UPDATE agent_perms SET last_used=? WHERE agent=? AND perm=?", (now_iso[11:19], actor, perm))
    conn.execute("INSERT INTO gate_logs (ts, actor, channel, perm, target, decision, reason) VALUES (?, ?, ?, ?, ?, 'ALLOWED', 'مجاز')", (now_iso, actor, channel, perm, target))
    conn.commit(); conn.close()
    return {"allowed": True, "actor": actor, "channel": channel, "perm": perm}
