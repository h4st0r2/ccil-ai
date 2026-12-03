from .notif_center import _sync_from_db_and_logs
from funcs.battery_tehran import _format_channel_status_line
from .db import PERMS, STATE_META, TEAMS, get_db
from .swp_view import render_swp_panel

ORACLE = {
    "home": "اوراکل (DAV): مجوزها را بر اساس تیم کنترل کنید، تاریخچه نوتیف‌ها و مشاوره‌های DAV را ببینید یا وارد پنل سِپ شوید.",
    "indep": "تیم مستقل: امنیت (UAC)، پیش‌بینی ریسک (DAV) و بکاپ (سِپ).",
    "muss": "تیم موسز: طراحی و پژوهش (codr، scout، ment). حالت 🟡 باعث یادگیری الگوهای مجاز می‌شود.",
    "nuls": "تیم نالز: اجرایی و زیرساخت (forge، gate، intel، ops، prism). توصیه برای اجرا: 🔵 پرسیدن.",
}

def render_home():
    conn = get_db()
    pend_cnt = conn.execute("SELECT COUNT(*) FROM notifications WHERE category='approval' AND status='pending'").fetchone()[0]
    tot_cnt = conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0]
    conn.close()
    notif_lbl = f"🔔 تاریخچه نوتیف‌ها ({len(_sync_from_db_and_logs())})" + (f" · ⏳{pend_cnt}" if pend_cnt else "")
    txt = "🛡️ <b>[UAC · مرکز حاکمیت]</b>\n\n🔮 <i>مدیریت مجوزهای تیم‌ها، تاریخچه نوتیفیکیشن‌ها (مجوزها / مشاوره DAV و گزارش‌ها) و پنل سِپ.</i>"
    kb = {"inline_keyboard": [
        [{"text": "🏛️ مستقل", "callback_data": "uac:team:indep"}, {"text": "🧠 موسز", "callback_data": "uac:team:muss"}, {"text": "⚡ نالز", "callback_data": "uac:team:nuls"}],
        [{"text": notif_lbl, "callback_data": "uac:notif:all:1"}],
        [{"text": "🔋 باتری و کانال‌ها", "callback_data": "uac:menu:channels"}, {"text": "🔑 خزانه توکن‌ها", "callback_data": "uac:vault:home"}],
        [{"text": "📦 پنل سِپ", "callback_data": "uac:swp:home"}],
        [{"text": "🛠️ دیباگر و بازرس سرور", "callback_data": "uac:debug:home"}, {"text": "📜 لاگ‌های گیت", "callback_data": "uac:logs:1"}],
    ]}
    return txt, kb

def render_notifications(cat: str = "all", page: int = 1):
    from funcs.notif_ledger import render_notif_list_view
    return render_notif_list_view('all', 1)
def render_notification_detail(nid: str, cat: str = "all", page: int = 1):
    from funcs.notif_ledger import render_notif_list_view
    return render_notif_list_view('all', 1)
def render_team(tk: str):
    ti = TEAMS.get(tk, TEAMS["indep"]); conn = get_db()
    lines = [f"<b>[{ti['title']}]</b>\n🔮 <i>{ORACLE.get(tk,'')}</i>\n"]
    btns, row = [], []
    for ag in ti["agents"]:
        g = conn.execute("SELECT COUNT(*) FROM agent_perms WHERE agent=? AND state=1", (ag,)).fetchone()[0]
        b = conn.execute("SELECT COUNT(*) FROM agent_perms WHERE agent=? AND state IN (2,3)", (ag,)).fetchone()[0]
        lbl = "📦 سِپ" if ag == "swp" else ag
        lines.append(f"• <b>{lbl}</b>: 🟢 {g} | 🔵🟡 {b}")
        row.append({"text": lbl, "callback_data": f"uac:ag:{ag}:{tk}"})
        if len(row) == 2: btns.append(row); row = []
    if row: btns.append(row)
    conn.close(); btns.append([{"text": "🏠 خانه", "callback_data": "uac:menu:home"}])
    return "\n".join(lines), {"inline_keyboard": btns}

def render_agent_detail(ag: str, tk: str = "indep"):
    conn = get_db()
    st_map = {r["perm"]: (r["state"], r["last_used"]) for r in conn.execute("SELECT perm, state, last_used FROM agent_perms WHERE agent=?", (ag,)).fetchall()}
    logs = conn.execute("SELECT ts, perm, decision FROM gate_logs WHERE actor=? ORDER BY id DESC LIMIT 3", (ag,)).fetchall(); conn.close()
    lines = [f"🔧 <b>[مجوزهای {ag.upper()}]</b>\n(انتخاب مستقیم: 🔴 رد | 🟢 مجاز | 🔵 پرسیدن | 🟡 یادگرفتن)\n"]
    btns = []
    icons = ["🔴", "🟢", "🔵", "🟡"]
    for pk, pl in PERMS:
        st, lu = st_map.get(pk, (0, "-")); s_lbl = STATE_META[st]
        lines.append(f"• {pl}: <b>{s_lbl}</b> <i>({lu})</i>")
        row = [{"text": pl.split()[-1], "callback_data": "uac:noop"}]
        for idx, ic in enumerate(icons):
            row.append({"text": f"{ic}✓" if st == idx else ic, "callback_data": f"uac:set:{ag}:{pk}:{idx}:{tk}"})
        btns.append(row)
    for lg in logs: lines.append(f"  ▫️ <code>{lg['ts'][11:19]}</code> | {lg['perm']} ⬅️ {lg['decision']}")
    if ag == "swp": btns.append([{"text": "📦 پنل اختصاصی سِپ", "callback_data": "uac:swp:home"}])
    btns.append([{"text": "⬅️ تیم", "callback_data": f"uac:team:{tk}"}, {"text": "🏠 خانه", "callback_data": "uac:menu:home"}])
    return "\n".join(lines), {"inline_keyboard": btns}

def render_logs(page: int = 1):
    page = max(1, page); conn = get_db()
    rows = conn.execute("SELECT ts, actor, perm, decision FROM gate_logs ORDER BY id DESC LIMIT 8 OFFSET ?", ((page-1)*8,)).fetchall(); conn.close()
    lines = [f"📜 <b>[گزارش مجوزهای گذشته — صفحه {page}]</b>\n"] + ([f"• <code>{r['ts'][11:19]}</code> | <b>{r['actor']}</b> [{r['perm']}] ⬅️ {r['decision']}" for r in rows] or ["<i>خالی</i>"])
    nav = ([{"text": "⬅️", "callback_data": f"uac:logs:{page-1}"}] if page > 1 else []) + [{"text": "➡️", "callback_data": f"uac:logs:{page+1}"}]
    return "\n".join(lines), {"inline_keyboard": [nav, [{"text": "🏠 خانه", "callback_data": "uac:menu:home"}]]}
