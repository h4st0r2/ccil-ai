import sys as _sys
_sys.path.insert(0, '/srv/ccil/services')
from cycle_tracker import get_current_cycle_info
from session_hub import get_or_create_session, append_message, close_session_and_report, export_session_all_formats, pop_tg_msg_ids_for_cleanup
#!/usr/bin/env python3
import html, json, os, re, sys, time, urllib.request
from pathlib import Path

sys.path.insert(0, "/srv/ccil/agents")
sys.path.insert(0, "/srv/ccil/services")
from loader import AGENTS_ROOT, run_agent_tool
from shared.brain import enqueue_to_muse

BOT_DIR = Path(os.environ["BOT_DIR"])
TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ.get("ADMIN_ID", "274004907"))
STATE_FILE = BOT_DIR / "state.json"

NAV_WORDS = ("پنل", "منو", "منوی", "بخش", "ابزار", "سوپر", "panel", "menu")

def tg(method: str, payload: dict = None):
    url = f"https://api.telegram.org/bot{TOKEN}/{method}"
    data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        return json.loads(urllib.request.urlopen(req, timeout=25).read().decode("utf-8"))
    except Exception as e:
        return {"ok": False, "error": str(e)}

def load_roster() -> dict:
    return json.loads((BOT_DIR / "roster.json").read_text(encoding="utf-8"))

def load_agent_ui(ag_ref: str) -> dict:
    uif = AGENTS_ROOT / ag_ref / "UI.json"
    if uif.exists():
        try:
            return json.loads(uif.read_text(encoding="utf-8"))
        except Exception:
            pass
    short = ag_ref.split("/")[-1]
    return {"title": short, "menu_cmd": f"menu_{short}", "keywords": [short], "buttons": [], "commands": {}}

def load_state() -> dict:
    roster = load_roster()
    default_ag = roster["agents"][0] if roster.get("agents") else "muss/codr"
    if STATE_FILE.exists():
        try:
            d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if d.get("active_agent") in roster.get("agents", []):
                return d
        except Exception:
            pass
    return {"active_agent": default_ag, "offset": 0}

def save_state(st: dict):
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

def exec_uac_action(action: str) -> str:
    from uac.funcs.dbg_mgr import set_dbg_mode
    from uac.funcs.debugger import render_dbg_history, run_selftest, sys_overview
    if action == "mode_dbg":
        set_dbg_mode("dbg")
        return sys_overview()
    if action == "mode_root":
        set_dbg_mode("root")
        return sys_overview()
    if action == "hist":
        return render_dbg_history()
    if action == "selftest":
        return run_selftest()
    return "عملیات انجام شد."

def render_department_plan(roster: dict) -> str:
    bot_name = roster.get("bot", BOT_DIR.name)
    agents = roster.get("agents", [])
    depts = sorted({a.split("/")[0] for a in agents if "/" in a})
    lines = [f"🗺️ <b>پلن اصلی و نقشه راه بخش [{bot_name}]</b>\n"]
    for d in depts:
        dir_md = AGENTS_ROOT / d / "DIRECTORY.md"
        if dir_md.exists():
            snippet = "\n".join(dir_md.read_text(encoding="utf-8").splitlines()[:14])
            lines.append(f"📂 <b>دپارتمان {d}:</b>\n<pre>{html.escape(snippet)}</pre>")
    lines.append(
        "🚀 <b>فازهای عملیاتی CCIL:</b>\n"
        "✅ <b>فاز ۱:</b> ۴ هسته اجرایی (forge, prism, intel, ops) + اتصال صف فعال\n"
        "✅ <b>فاز ۲:</b> روتر عمل‌گرای Action-First + سوپر پنل فعال\n"
        "⏳ <b>فاز ۳:</b> قوانین تخلیه خودکار دیسک در SWP Runner\n"
        "⏳ <b>فاز ۴:</b> لایه واسط چندکاربره (maus_adapter -> UAC 7010)\n"
        "⏳ <b>فاز ۵:</b> اتصال کلاینت MausBot Harness"
    )
    return "\n".join(lines)

def render_super_panel(st: dict) -> tuple[str, dict]:
    roster = load_roster()
    bot_name = roster.get("bot", BOT_DIR.name)
    active = st["active_agent"]
    rows = []
    summary_lines = [
        f"🌐 <b>سوپر پنل جامع [{bot_name}]</b>",
        f"📌 <b>ایجنت پیش‌فرض فعلی:</b> <code>{active}</code>\n",
    ]
    for ag in roster.get("agents", []):
        ui = load_agent_ui(ag)
        short = ag.split("/")[-1]
        mark = "✅ " if ag == active else "🔹 "
        rows.append([{"text": f"{mark}باز کردن پنل {ui.get('title', short)}", "callback_data": f"bot:panel:{ag}"}])
        q_btns = []
        for cname, cspec in list(ui.get("commands", {}).items())[:3]:
            label = cspec.get("label") or cname.replace("cmd_", "")
            q_btns.append({"text": f"⚡ {label}", "callback_data": f"bot:cmd:{ag}:{cname}"})
        if q_btns:
            rows.append(q_btns)
        cmds_txt = " | ".join(f"/{c}" for c in ui.get("commands", {}).keys()) or "-"
        summary_lines.append(f"• <b>{ui.get('title', short)}</b>: {cmds_txt}")

    rows.append([{"text": "🗺️ پلن اصلی و نقشه راه بخش", "callback_data": "bot:plan"}])
    summary_lines.append("\n<i>💡 برای اجرای کارها نیازی به زدن منو نیست؛ دستور یا توضیح خود را بنویسید تا مستقیماً اجرا شود.</i>")
    return "\n".join(summary_lines), {"inline_keyboard": rows}

def render_panel(st: dict) -> tuple[str, dict]:
    roster = load_roster()
    bot_name = roster.get("bot", BOT_DIR.name)
    active = st["active_agent"]
    ui = load_agent_ui(active)

    ag_btns = []
    for ag in roster.get("agents", []):
        short = ag.split("/")[-1]
        mark = "✅ " if ag == active else "🤖 "
        ag_btns.append({"text": f"{mark}{short}", "callback_data": f"bot:sel:{ag}"})
    rows = [ag_btns[i:i+3] for i in range(0, len(ag_btns), 3)]

    for brow in ui.get("buttons", []):
        r_btns = []
        for b in brow:
            if "cmd" in b:
                r_btns.append({"text": b["text"], "callback_data": f"bot:cmd:{active}:{b['cmd']}"})
            elif "tool" in b:
                r_btns.append({"text": b["text"], "callback_data": f"bot:tool:{active}:{b['tool']}"})
        if r_btns:
            rows.append(r_btns)

    rows.append([
        {"text": "🌐 سوپر پنل", "callback_data": "bot:super"},
        {"text": "🗺️ نقشه راه بخش", "callback_data": "bot:plan"},
    ])
    cmds_hint = " | ".join(f"/{c}" for c in ui.get("commands", {}).keys()) or "-"
    txt = (
        f"🎛️ <b>[ربات {bot_name}]</b>\n"
        f"📌 <b>پنل فعال:</b> {ui.get('title', active)} (<code>{active}</code>)\n"
        f"⚡ <b>دستورهای سریع:</b> {cmds_hint}"
    )
    return txt, {"inline_keyboard": rows}

def run_command_spec(ag_ref: str, spec: dict, arg_raw: str = "") -> str:
    if "uac_action" in spec:
        return exec_uac_action(spec["uac_action"])
    if "tool" in spec:
        app_id = ""
        tokens = arg_raw.split()
        if tokens and tokens[-1].startswith("jit_"):
            app_id = tokens.pop()
            arg_raw = " ".join(tokens).strip()
        params = {}
        if arg_raw.startswith("{"):
            params = json.loads(arg_raw)
        elif arg_raw.startswith("http"):
            params = {"url": arg_raw}
        elif arg_raw.startswith("/"):
            params = {"path": arg_raw}
        elif arg_raw:
            params = {"query": arg_raw, "goal": arg_raw}
        dept, ag = ag_ref.split("/", 1)
        res = run_agent_tool(dept, ag, spec["tool"], params, approval_id=app_id)
        out = json.dumps(res, ensure_ascii=False, indent=2)[:3300]
        return f"🧰 <b>نتیجه {ag_ref} / {spec['tool']}:</b>\n<pre>{html.escape(out)}</pre>"
    return "اجرا شد."

def classify_nav_intent(text: str, roster_agents: list) -> tuple[str, list[str]]:
    """
    تشخیص سه‌حالته فقط برای درخواست‌های کوتاه ناوبری پنل.
    خروجی: ('none' | 'single' | 'dual' | 'ambiguous', [matched_agents])
    """
    q = text.strip().lower()
    words = q.split()
    has_nav_word = any(nw in q for nw in NAV_WORDS)

    # متن‌های توضیحی و عملیاتی (بالای ۶ کلمه یا بدون کلمه ناوبری) مستقیماً به ایجنت اجرایی می‌روند
    if len(words) > 6 and not has_nav_word:
        return "none", []
    if not has_nav_word and len(words) > 2:
        return "none", []

    matched = []
    for ag in roster_agents:
        ui = load_agent_ui(ag)
        short = ag.split("/")[-1].lower()
        kws = [short] + [k.lower() for k in ui.get("keywords", [])]
        if any(k in q for k in kws):
            matched.append(ag)

    if len(matched) == 1:
        return "single", matched
    if len(matched) == 2:
        return "dual", matched
    if has_nav_word and len(words) <= 4:
        return "ambiguous", roster_agents
    return "none", []

def handle_update(upd: dict, st: dict):
    roster = load_roster()
    roster_agents = roster.get("agents", [])
    if "callback_query" in upd:
        cb = upd["callback_query"]
        cid = (cb.get("message") or {}).get("chat", {}).get("id")
        mid = (cb.get("message") or {}).get("message_id")
        p = (cb.get("data", "") + ":::::").split(":")
        tg("answerCallbackQuery", {"callback_query_id": cb.get("id")})
        if cid != ADMIN_ID:
            return
        if p[1] == "super":
            t, kb = render_super_panel(st)
            tg("editMessageText", {"chat_id": cid, "message_id": mid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
            return
        if p[1] == "plan":
            t = render_department_plan(roster)
            kb = {"inline_keyboard": [[{"text": "🌐 بازگشت به سوپر پنل", "callback_data": "bot:super"}]]}
            tg("editMessageText", {"chat_id": cid, "message_id": mid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
            return
        if p[1] == "dual" and p[2] and p[3]:
            for ag in (p[2], p[3]):
                if ag in roster_agents:
                    st["active_agent"] = ag
                    t, kb = render_panel(st)
                    tg("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
            save_state(st)
            return
        if p[1] in ("sel", "panel") and p[2] in roster_agents:
            st["active_agent"] = p[2]; save_state(st)
        elif p[1] == "cmd" and p[2] and p[3]:
            ui = load_agent_ui(p[2])
            spec = ui.get("commands", {}).get(p[3], {})
            out = run_command_spec(p[2], spec)
            tg("sendMessage", {"chat_id": cid, "text": out, "parse_mode": "HTML"})
            return
        elif p[1] == "tool" and p[2] and p[3]:
            out = run_command_spec(p[2], {"tool": p[3]})
            tg("sendMessage", {"chat_id": cid, "text": out, "parse_mode": "HTML"})
            return
        t, kb = render_panel(st)
        tg("editMessageText", {"chat_id": cid, "message_id": mid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
        return

    msg = upd.get("message") or {}
    cid = (msg.get("chat") or {}).get("id")
    txt = (msg.get("text") or "").strip()
    if cid != ADMIN_ID or not txt:
        return

    # سوپر پنل جامع
    if txt in ("/panel", "/super", "سوپر پنل", "پنل", "پنل مدیر"):
        t, kb = render_super_panel(st)
        tg("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
        return

    if txt == "/start":
        t, kb = render_panel(st)
        tg("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
        return

    # 1. دستورهای مستقیم /menu_... و /cmd_...
    if txt.startswith("/"):
        parts = txt[1:].split(" ", 1)
        cmd_name = parts[0].strip()
        arg_raw = parts[1].strip() if len(parts) > 1 else ""
        for ag in roster_agents:
            ui = load_agent_ui(ag)
            if cmd_name == ui.get("menu_cmd"):
                st["active_agent"] = ag; save_state(st)
                t, kb = render_panel(st)
                tg("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
                return
            if cmd_name in ui.get("commands", {}):
                st["active_agent"] = ag; save_state(st)
                out = run_command_spec(ag, ui["commands"][cmd_name], arg_raw)
                tg("sendMessage", {"chat_id": cid, "text": out, "parse_mode": "HTML"})
                return

    # 2. روتر سه‌حالته برای ناوبری پنل‌ها
    mode, targets = classify_nav_intent(txt, roster_agents)
    if mode == "single":
        st["active_agent"] = targets[0]; save_state(st)
        t, kb = render_panel(st)
        tg("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
        return
    if mode == "dual":
        ag1, ag2 = targets[0], targets[1]
        t1 = load_agent_ui(ag1).get("title", ag1.split("/")[-1])
        t2 = load_agent_ui(ag2).get("title", ag2.split("/")[-1])
        kb = {"inline_keyboard": [
            [{"text": f"✅ بله، جفت پنل‌های {t1} و {t2} را باز کن", "callback_data": f"bot:dual:{ag1}:{ag2}"}],
            [
                {"text": f"فقط {t1}", "callback_data": f"bot:panel:{ag1}"},
                {"text": f"فقط {t2}", "callback_data": f"bot:panel:{ag2}"},
            ],
        ]}
        tg("sendMessage", {"chat_id": cid, "text": f"🎛️ می‌خوای جفت پنل‌های <b>{t1}</b> و <b>{t2}</b> رو برات باز کنم؟", "parse_mode": "HTML", "reply_markup": kb})
        return
    if mode == "ambiguous":
        btns = [[{"text": f"🎛️ {load_agent_ui(a).get('title', a.split('/')[-1])}", "callback_data": f"bot:panel:{a}"}] for a in targets]
        btns.append([{"text": "🌐 سوپر پنل (همه بخش‌ها + نقشه راه)", "callback_data": "bot:super"}])
        tg("sendMessage", {"chat_id": cid, "text": "🤔 دقیقاً کدوم پنل رو باز کنم؟", "parse_mode": "HTML", "reply_markup": {"inline_keyboard": btns}})
        return

    if txt.strip() in ("/close", "/end", "پایان نشست"):
        bot_tag = roster.get("bot", BOT_DIR.name)
        ses = get_or_create_session(bot_tag, txt)
        rep_t, rep_kb = close_session_and_report(ses["session_id"])
        tg("sendMessage", {"chat_id": cid, "text": rep_t, "parse_mode": "HTML", "reply_markup": rep_kb})
        return

    if st.get("awaiting_rename_sid") and txt and not txt.startswith("/"):
        rsid = st.pop("awaiting_rename_sid")
        save_state(st)
        from session_hub import rename_session
        rename_session(rsid, txt)
        tg("sendMessage", {"chat_id": cid, "text": f"✅ عنوان نشست <code>/s-{rsid}</code> به <b>{txt}</b> تغییر یافت.", "parse_mode": "HTML"})
        return

    # گارد Intent Router: پیام‌های طولانی (>10 کلمه) مستقیم به صف پردازش می‌روند تا کلمات تصادفی پنل باز نکنند
    if len(txt.split()) > 10 and not txt.startswith("/"):
        bot_tag = roster.get("bot", BOT_DIR.name)
        cyc = get_current_cycle_info()
        ses = get_or_create_session(bot_tag, txt)
        append_message(ses["session_id"], "User", txt)
        enqueue_to_muse(f"{bot_tag}:{st['active_agent']}", cid, f"[{bot_tag} -> {st['active_agent']}] {txt}")
        tg("sendMessage", {
            "chat_id": cid,
            "text": (
                f"⚡ <b>مسیر سریع (Forge • 9Router) فعال شد</b> | نشست <code>/s-{ses['session_id']}</code>\n"
                f"👁️ <i>رونوشت جلسه در صف نظارت <b>codr0 (موسز)</b> ثبت شد.</i>\n"
                f"🔄 <b>سیکل فعلی:</b> <code>#{cyc['cycle']}/56</code> ({cyc['window']} • {cyc['rem_min']}m مانده) | پاسخ آنی: <code>~{cyc['eta_str']}</code>"
            ),
            "parse_mode": "HTML"
        })
        return

    # 3. حالت Action-First: ارسال مستقیم متن/توضیحات به هسته اجرایی بدون مزاحمت منو
    bot_tag = roster.get("bot", BOT_DIR.name)
    cyc = get_current_cycle_info()
    ses = get_or_create_session(bot_tag, txt)
    append_message(ses["session_id"], "User", txt)
    enqueue_to_muse(f"{bot_tag}:{st['active_agent']}", cid, f"[{bot_tag} -> {st['active_agent']}] {txt}")
    tg("sendMessage", {
        "chat_id": cid,
        "text": (
            f"⚡ <b>مسیر سریع (Forge • 9Router) فعال شد</b> | نشست <code>/s-{ses['session_id']}</code>\n"
            f"👁️ <i>رونوشت جلسه در صف نظارت <b>codr0 (موسز)</b> ثبت شد؛ هر زمان بیدار باشد گفتگو را بررسی و نظر تکمیلی می‌دهد.</i>\n"
            f"🔄 <b>سیکل فعلی:</b> <code>#{cyc['cycle']}/56</code> ({cyc['window']} • {cyc['rem_min']}m مانده) | پاسخ آنی: <code>~{cyc['eta_str']}</code>"
        ),
        "parse_mode": "HTML"
    })

def main():
    tg("deleteWebhook", {"drop_pending_updates": False})
    st = load_state()
    while True:
        res = tg("getUpdates", {"offset": st.get("offset", 0), "timeout": 20})
        for upd in res.get("result", []):
            st["offset"] = upd["update_id"] + 1
            save_state(st)
            try:
                handle_update(upd, st)
            except Exception as e:
                print("ERR:", e, flush=True)
        time.sleep(0.5)

if __name__ == "__main__":
    main()
