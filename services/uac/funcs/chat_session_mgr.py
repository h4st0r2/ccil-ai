import html, json, re, sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .tg_client import tg_call

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
UAC_DB = Path("/srv/ccil/services/uac/uac.db")
HIST_FILE = Path("/srv/ccil/services/uac/compiled/chat_history.json")
EXPORT_DIR = Path("/var/www/ccil-exports")

def _init_chat_db():
    conn = sqlite3.connect(UAC_DB)
    conn.execute("""
    CREATE TABLE IF NOT EXISTS chat_sessions_v3 (
        bot_name TEXT NOT NULL,
        code TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open',
        parent_code TEXT DEFAULT '',
        branch_summary TEXT DEFAULT '',
        turns_count INTEGER DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        messages_json TEXT NOT NULL,
        PRIMARY KEY (bot_name, chat_id, code)
    )""")
    conn.execute("""
    CREATE TABLE IF NOT EXISTS active_chat_ptr_v3 (
        bot_name TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        session_code TEXT NOT NULL,
        PRIMARY KEY (bot_name, chat_id)
    )""")
    conn.execute("""
    CREATE TABLE IF NOT EXISTS tg_msg_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        ts TEXT NOT NULL
    )""")
    conn.commit()
    conn.close()

_init_chat_db()

def _clean_bot(bot_name: str) -> str:
    b = re.sub(r"[^a-zA-Z0-9_-]", "", str(bot_name or "uac").lower())
    return b or "uac"

def _count_turns(msgs: list) -> int:
    user_msgs = sum(1 for m in msgs if m.get("role") == "user")
    bot_msgs = sum(1 for m in msgs if m.get("role") != "user")
    return max(user_msgs, bot_msgs)

def record_tg_message(chat_id: int, message_id: int):
    if not chat_id or not message_id:
        return
    conn = sqlite3.connect(UAC_DB)
    conn.execute(
        "INSERT INTO tg_msg_log (chat_id, message_id, ts) VALUES (?, ?, ?)",
        (int(chat_id), int(message_id), datetime.now(timezone.utc).isoformat())
    )
    conn.commit()
    conn.close()

def _load_live_msgs(chat_id: int) -> list:
    if not HIST_FILE.exists():
        return []
    try:
        data = json.loads(HIST_FILE.read_text(encoding="utf-8"))
        return data.get(str(chat_id), []) if isinstance(data, dict) else []
    except Exception:
        return []

def _save_live_msgs(chat_id: int, msgs: list):
    data = {}
    if HIST_FILE.exists():
        try:
            loaded = json.loads(HIST_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            pass
    data[str(chat_id)] = msgs
    HIST_FILE.parent.mkdir(parents=True, exist_ok=True)
    HIST_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def _next_session_code(conn, bot: str, chat_id: int) -> str:
    prefix = datetime.now(TEHRAN_TZ).strftime("%y%m%d")
    rows = conn.execute(
        "SELECT code FROM chat_sessions_v3 WHERE bot_name=? AND chat_id=? AND code LIKE ? ORDER BY code DESC LIMIT 1",
        (bot, int(chat_id), f"{prefix}-%")
    ).fetchall()
    if not rows:
        return f"{prefix}-01"
    last_num = int(rows[0][0].split("-")[1])
    return f"{prefix}-{last_num + 1:02d}"

def _get_or_create_active(conn, bot: str, chat_id: int, default_title: str = "") -> tuple:
    row = conn.execute("SELECT session_code FROM active_chat_ptr_v3 WHERE bot_name=? AND chat_id=?", (bot, int(chat_id))).fetchone()
    now_iso = datetime.now(TEHRAN_TZ).isoformat()
    if row:
        code = row[0]
        s_row = conn.execute("SELECT title, status FROM chat_sessions_v3 WHERE bot_name=? AND chat_id=? AND code=?", (bot, int(chat_id), code)).fetchone()
        if s_row and s_row[1] == "open":
            return code, s_row[0]
    code = _next_session_code(conn, bot, chat_id)
    title = default_title.strip() or f"گفتگوی {code}"
    conn.execute(
        "INSERT OR REPLACE INTO chat_sessions_v3 (bot_name, code, chat_id, title, status, created_at, updated_at, messages_json) VALUES (?, ?, ?, ?, 'open', ?, ?, '[]')",
        (bot, code, int(chat_id), title, now_iso, now_iso)
    )
    conn.execute("INSERT OR REPLACE INTO active_chat_ptr_v3 (bot_name, chat_id, session_code) VALUES (?, ?, ?)", (bot, int(chat_id), code))
    return code, title

def _render_html_file(bot: str, code: str, title: str, msgs: list, parent_code: str = "", branch_summary: str = "") -> str:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    now_str = datetime.now(TEHRAN_TZ).strftime("%Y-%m-%d %H:%M")
    turns = _count_turns(msgs)
    cards = []
    if parent_code or branch_summary:
        cards.append(f'<div class="branch">🌿 <b>انشعاب از نشست {html.escape(parent_code)}</b><br>{html.escape(branch_summary).replace(chr(10), "<br>")}</div>')
    for idx, m in enumerate(msgs, 1):
        role = m.get("role", "user")
        who = "👤 hamidr" if role == "user" else f"🛡️ {bot.upper()}"
        cls = "user" if role == "user" else "bot"
        body = html.escape(str(m.get("content", ""))).replace("\n", "<br>")
        cards.append(f'<div class="msg {cls}"><div class="meta">#{idx} · {who}</div><div class="body">{body}</div></div>')

    page = f"""<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta property="og:title" content="[{html.escape(code)}] {html.escape(title)}">
<meta property="og:description" content="بات: {html.escape(bot)} | {turns} نوبت گفتگو">
<title>[{html.escape(code)}] {html.escape(title)}</title>
<style>
body{{font-family:Tahoma,sans-serif;background:#0f172a;color:#e2e8f0;max-width:820px;margin:24px auto;padding:16px;line-height:1.8}}
h1{{font-size:18px;border-bottom:1px solid #334155;padding-bottom:10px;color:#38bdf8}}
.badge{{background:#1e293b;color:#38bdf8;padding:3px 8px;border-radius:6px;font-family:monospace;font-size:14px;margin-left:8px}}
.branch{{background:#1e1b4b;border:1px solid #4f46e5;padding:12px 14px;border-radius:10px;margin-bottom:14px;font-size:13px}}
.msg{{padding:14px 16px;border-radius:12px;margin:12px 0}}
.user{{background:#1e293b;border-right:4px solid #38bdf8}}
.bot{{background:#172033;border-right:4px solid #10b981}}
.meta{{font-size:12px;color:#94a3b8;margin-bottom:6px;font-weight:bold}}
@media print{{body{{background:#fff;color:#000}}.msg{{border:1px solid #ccc;background:#f8fafc}}}}
</style></head><body><article><h1><span class="badge">{html.escape(bot)}:{html.escape(code)}</span> {html.escape(title)} <small style="color:#94a3b8;font-size:12px">({turns} نوبت · {now_str})</small></h1>
{''.join(cards) if cards else '<p>پیامی در این نشست ثبت نشده است.</p>'}
</article></body></html>"""
    fname = f"{bot}-{code}.html"
    (EXPORT_DIR / fname).write_text(page, encoding="utf-8")
    return f"https://0m.ykno.ir/exports/{fname}"

def manage_chat_session(
    chat_id: int,
    bot_name: str = "uac",
    action: str = "export",
    title: str = "",
    target_code: str = "",
    branch_summary: str = "",
    wipe_tg: bool = False,
    wipe_since: str = "",
) -> dict:
    """
    action:
      - 'rename': تغییر عنوان زنده نشست فعلی با حفظ پیام‌های قبلی و بعدی
      - 'export': خروجی صفحه وب/Obsidian از نشست فعلی یا target_code
      - 'new_chat': بستن نشست فعلی و شروع نشست جدید
      - 'branch': انشعاب چت جدید با انتقال خلاصه نکات مهم چت قبلی (parent_code)
      - 'resume': فراخوانی و باز کردن مجدد یک چت قدیمی (target_code) برای ادامه دادن همان موضوع
      - 'inspect': خواندن کامل محتوای یک نشست (فعلی یا target_code) برای استخراج نکات، تسک یا خروجی Obsidian
      - 'list': نمایش لیست چت‌های این ربات همراه با کد YYMMDD-NN، عنوان و تعداد نوبت‌ها (Turns)
    """
    bot = _clean_bot(bot_name)
    conn = sqlite3.connect(UAC_DB)
    now_iso = datetime.now(TEHRAN_TZ).isoformat()
    live_msgs = _load_live_msgs(chat_id)
    code, cur_title = _get_or_create_active(conn, bot, chat_id, title)

    if action == "list":
        rows = conn.execute(
            "SELECT code, title, status, turns_count, parent_code, updated_at FROM chat_sessions_v3 WHERE bot_name=? AND chat_id=? ORDER BY code DESC LIMIT 20",
            (bot, int(chat_id))
        ).fetchall()
        conn.close()
        return {
            "ok": True,
            "bot": bot,
            "active_code": code,
            "sessions": [
                {"code": r[0], "title": r[1], "status": r[2], "turns": r[3], "branched_from": r[4], "updated_at": r[5], "url": f"https://0m.ykno.ir/exports/{bot}-{r[0]}.html"}
                for r in rows
            ],
        }

    if action == "inspect":
        tc = target_code.strip() or code
        if tc == code:
            msgs = live_msgs
            t_title = cur_title
        else:
            row = conn.execute("SELECT title, messages_json FROM chat_sessions_v3 WHERE bot_name=? AND chat_id=? AND code=?", (bot, int(chat_id), tc)).fetchone()
            if not row:
                conn.close()
                return {"ok": False, "error": f"نشست {tc} برای ربات {bot} پیدا نشد."}
            t_title, msgs = row[0], json.loads(row[1])
        conn.close()
        turns = _count_turns(msgs)
        md_lines = [f"---\ncode: {tc}\nbot: {bot}\ntitle: {t_title}\nturns: {turns}\n---\n# {t_title}\n"]
        for m in msgs:
            prefix = "**hamidr:**" if m.get("role") == "user" else f"**{bot.upper()}:**"
            md_lines.append(f"{prefix} {m.get('content', '')}\n")
        return {
            "ok": True,
            "bot": bot,
            "code": tc,
            "title": t_title,
            "turns": turns,
            "messages_count": len(msgs),
            "obsidian_markdown": "\n".join(md_lines)[:12000],
        }

    if action == "resume" and target_code.strip():
        tc = target_code.strip()
        row = conn.execute("SELECT title, messages_json FROM chat_sessions_v3 WHERE bot_name=? AND chat_id=? AND code=?", (bot, int(chat_id), tc)).fetchone()
        if not row:
            conn.close()
            return {"ok": False, "error": f"نشست {tc} پیدا نشد."}
        # ذخیره نشست فعلی قبل از جابه‌جایی
        conn.execute(
            "UPDATE chat_sessions_v3 SET updated_at=?, turns_count=?, messages_json=? WHERE bot_name=? AND chat_id=? AND code=?",
            (now_iso, _count_turns(live_msgs), json.dumps(live_msgs, ensure_ascii=False), bot, int(chat_id), code)
        )
        # باز کردن مجدد نشست هدف و بارگذاری پیام‌هایش در حافظه زنده
        resumed_msgs = json.loads(row[1])
        conn.execute("UPDATE chat_sessions_v3 SET status='open', updated_at=? WHERE bot_name=? AND chat_id=? AND code=?", (now_iso, bot, int(chat_id), tc))
        conn.execute("INSERT OR REPLACE INTO active_chat_ptr_v3 (bot_name, chat_id, session_code) VALUES (?, ?, ?)", (bot, int(chat_id), tc))
        conn.commit()
        conn.close()
        _save_live_msgs(chat_id, resumed_msgs)
        return {
            "ok": True,
            "action": "resumed",
            "bot": bot,
            "active_code": tc,
            "title": row[0],
            "turns": _count_turns(resumed_msgs),
            "note": f"نشست {tc} دوباره باز شد و ادامه پیام‌ها به انتهای همین گفتگو اضافه می‌شود.",
        }

    if action == "rename":
        new_title = title.strip() or cur_title
        turns = _count_turns(live_msgs)
        conn.execute(
            "UPDATE chat_sessions_v3 SET title=?, updated_at=?, turns_count=?, messages_json=? WHERE bot_name=? AND chat_id=? AND code=?",
            (new_title, now_iso, turns, json.dumps(live_msgs, ensure_ascii=False), bot, int(chat_id), code)
        )
        conn.commit()
        conn.close()
        url = _render_html_file(bot, code, new_title, live_msgs)
        return {"ok": True, "action": "renamed", "bot": bot, "session_code": code, "title": new_title, "turns": turns, "url": url}

    # همگام‌سازی نشست فعلی
    final_title = title.strip() or cur_title
    turns = _count_turns(live_msgs)
    conn.execute(
        "UPDATE chat_sessions_v3 SET title=?, updated_at=?, turns_count=?, messages_json=? WHERE bot_name=? AND chat_id=? AND code=?",
        (final_title, now_iso, turns, json.dumps(live_msgs, ensure_ascii=False), bot, int(chat_id), code)
    )
    url = _render_html_file(bot, code, final_title, live_msgs)

    deleted_tg = 0
    if wipe_tg:
        q = "SELECT message_id FROM tg_msg_log WHERE chat_id=?"
        params = [int(chat_id)]
        if wipe_since.strip():
            q += " AND ts >= ?"
            params.append(wipe_since.strip())
        for (mid,) in conn.execute(q, params).fetchall():
            r = tg_call("deleteMessage", {"chat_id": int(chat_id), "message_id": int(mid)})
            if r.get("ok"):
                deleted_tg += 1

    if action in ("new_chat", "branch"):
        conn.execute("UPDATE chat_sessions_v3 SET status='closed', updated_at=? WHERE bot_name=? AND chat_id=? AND code=?", (now_iso, bot, int(chat_id), code))
        new_code = _next_session_code(conn, bot, chat_id)
        is_branch = (action == "branch")
        new_title = title.strip() if (is_branch and title.strip()) else (f"انشعاب از {final_title}" if is_branch else f"گفتگوی {new_code}")
        b_sum = branch_summary.strip() if is_branch else ""
        seed_msgs = [{"role": "assistant", "content": f"🌿 [خلاصه منتقل‌شده از نشست {code}]:\n{b_sum}"}] if (is_branch and b_sum) else []

        conn.execute(
            "INSERT INTO chat_sessions_v3 (bot_name, code, chat_id, title, status, parent_code, branch_summary, turns_count, created_at, updated_at, messages_json) VALUES (?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?)",
            (bot, new_code, int(chat_id), new_title, code if is_branch else "", b_sum, _count_turns(seed_msgs), now_iso, now_iso, json.dumps(seed_msgs, ensure_ascii=False))
        )
        conn.execute("INSERT OR REPLACE INTO active_chat_ptr_v3 (bot_name, chat_id, session_code) VALUES (?, ?, ?)", (bot, int(chat_id), new_code))
        conn.commit()
        conn.close()
        _save_live_msgs(chat_id, seed_msgs)

        return {
            "ok": True,
            "action": "branched" if is_branch else "new_chat_started",
            "bot": bot,
            "closed_code": code,
            "closed_turns": turns,
            "closed_export_url": url,
            "new_active_code": new_code,
            "new_active_title": new_title,
            "carried_summary": b_sum,
            "telegram_messages_deleted": deleted_tg,
        }

    conn.commit()
    conn.close()
    return {"ok": True, "action": "exported", "bot": bot, "session_code": code, "title": final_title, "turns": turns, "url": url, "telegram_messages_deleted": deleted_tg}


def export_chat_page(chat_id: int, close_session: bool = False, **kwargs) -> dict:
    return manage_chat_session(chat_id, action='new_chat' if close_session else 'export', **kwargs)
