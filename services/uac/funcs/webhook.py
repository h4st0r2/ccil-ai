import sys as _uac_sys
_uac_sys.path.insert(0, '/srv/ccil/services')
from session_hub import get_or_create_session, append_message, close_session_and_report, export_session_all_formats, pop_tg_msg_ids_for_cleanup, rename_session
from pathlib import Path

import json, re, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, "/srv/ccil/services")
from shared.brain import enqueue_to_muse, run_conscious_agent
from .chat_session_mgr import record_tg_message
from .vault_mgr import render_vault_home, render_vault_channel, rotate_r9_key, rotate_adapter_key, regenerate_mcp_channel
from .vault_manager import create_next_channel, rotate_channel_token, delete_channel, _load_vault, render_vault_home as render_vault_home_mcp
from .notif_center import render_notif_center, render_notif_detail
from .battery_tehran import TEHRAN_TZ, render_channels, set_active_channel, get_battery_report, get_active_shift, set_active_shift, provision_channel
from .db import get_db
from .dbg_mgr import add_protected_path, log_dbg_event, set_dbg_mode, set_project_scope
from .debugger import debug_kb, inspect_target, read_service_logs, render_dbg_history, run_selftest, sys_overview
from .logs_mgr import delete_log_page_range, export_logs_html, render_log_detail, render_logs
from .tg_client import ADMIN_ID, tg_call, tg_send_document
from .swp_runner import run_swp_cycle
from .tg_card import handle_callback as handle_decision_cb
from .ui_views import render_agent_detail, render_home, render_notification_detail, render_notifications, render_swp_panel, render_team

UI_STATE_FILE = Path("/srv/ccil/services/uac/compiled/ui_state.json")

def _set_ui_state(mode: str = ""):
    UI_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    UI_STATE_FILE.write_text(json.dumps({"awaiting": mode}), encoding="utf-8")

def _get_ui_state() -> str:
    if UI_STATE_FILE.exists():
        try:
            return json.loads(UI_STATE_FILE.read_text(encoding="utf-8")).get("awaiting", "")
        except Exception:
            pass
    return ""

def handle_webhook(body: dict):
    if "callback_query" in body:
        cb = body["callback_query"]
        cid = (cb.get("message") or {}).get("chat", {}).get("id")
        mid = (cb.get("message") or {}).get("message_id")
        p = (cb.get("data", "") + "::::::").split(":")
        tg_call("answerCallbackQuery", {"callback_query_id": cb.get("id")})
        if cid == ADMIN_ID and p[0] == "ses":
            act = p[1] if len(p) > 1 else ""
            sid = p[2] if len(p) > 2 else ""
            if act == "pdf":
                ex = export_session_all_formats(sid)
                fp = ex.get("pdf") or ex.get("md")
                if fp and Path(fp).exists():
                    tg_send_document(cid, fp, f"📄 آرشیو نشست UAC /s-{sid}")
            elif act == "raw":
                ex = export_session_all_formats(sid)
                for k_ext in ("md", "json"):
                    fp = ex.get(k_ext)
                    if fp and Path(fp).exists():
                        tg_send_document(cid, fp, f"📦 فایل {k_ext.upper()} نشست /s-{sid}")
            elif act == "clean":
                mids = pop_tg_msg_ids_for_cleanup(sid)
                for m_del in mids:
                    tg_call("deleteMessage", {"chat_id": cid, "message_id": m_del})
                tg_call("sendMessage", {"chat_id": cid, "text": f"🧹 صفحه چت UAC برای نشست <code>/s-{sid}</code> پاکسازی شد (تاریخچه سرور محفوظ است).", "parse_mode": "HTML"})
            elif act == "ren":
                _set_ui_state(f"ses_ren:{sid}")
                tg_call("sendMessage", {"chat_id": cid, "text": f"✏️ عنوان جدید نشست <code>/s-{sid}</code> را بفرستید:", "parse_mode": "HTML"})
            return
        elif cid == ADMIN_ID and p[0] == "uac":
            _set_ui_state("")
            if p[1] == "menu":
                t, kb = render_channels() if p[2] == "channels" else render_home()
            elif p[1] == "team" and p[2]:
                t, kb = render_team(p[2])
            elif p[1] == "ag" and p[2]:
                t, kb = render_agent_detail(p[2], p[3] or "indep")
            elif p[1] == "tog" and p[2] and p[3]:
                conn = get_db()
                cur = conn.execute("SELECT state FROM agent_perms WHERE agent=? AND perm=?", (p[2], p[3])).fetchone()
                conn.execute("UPDATE agent_perms SET state=? WHERE agent=? AND perm=?", (((cur["state"] if cur else 0) + 1) % 4, p[2], p[3]))
                conn.commit(); conn.close()
                t, kb = render_agent_detail(p[2], p[4] or "indep")
            elif p[1] == "set" and p[2] and p[3] and p[4].isdigit():
                conn = get_db()
                conn.execute("UPDATE agent_perms SET state=? WHERE agent=? AND perm=?", (int(p[4]), p[2], p[3]))
                conn.commit(); conn.close()
                t, kb = render_agent_detail(p[2], p[5] or "indep")
            elif p[1] == "noop":
                return
            elif p[1] == "ch" and p[2]:
                set_active_channel(p[2])
                t, kb = render_channels()
            elif p[1] == "probe":
                conn = get_db()
                conn.execute("UPDATE channel_battery SET last_probe=? WHERE connected=1", (datetime.now(TEHRAN_TZ).strftime("%H:%M"),))
                conn.commit(); conn.close()
                t, kb = render_channels()
            elif p[1] == "swp":
                t, kb = render_swp_panel(run_swp_cycle() if p[2] in ("run", "sync") else "")
            elif p[1] == "notif":
                cat = p[2] if p[2] in ("all", "A", "P", "S", "I") else "all"
                pg = int(p[3]) if len(p) > 3 and p[3].isdigit() else 1
                t, kb = render_notif_center(cat, pg)
            elif p[1] == "notifdet" and p[2]:
                cat = p[3] if p[3] in ("all", "approval", "info_report") else "all"
                pg = int(p[4]) if p[4].isdigit() else 1
                t, kb = render_notification_detail(p[2], cat, pg)
            elif p[1] == "logs":
                t, kb = render_logs(int(p[2]) if p[2].isdigit() else 1)
            elif p[1] == "logdet" and p[2].isdigit():
                t, kb = render_log_detail(int(p[2]), int(p[3]) if p[3].isdigit() else 1)
            elif p[1] == "logask":
                mode = p[2]
                _set_ui_state(mode)
                prompt = "🔢 <b>پرش به صفحه:</b>\nشماره صفحه مورد نظر را بفرستید (مثلاً <code>5</code>):" if mode == "jump" else "🗑️ <b>حذف بازه صفحات لاگ:</b>\nشماره صفحه شروع و پایان را بفرستید (مثلاً <code>2-5</code> یا فقط <code>3</code>):\n<i>(قبل از حذف، فایل بکاپ در صف بایگانی SWP ذخیره می‌شود)</i>"
                tg_call("sendMessage", {"chat_id": cid, "text": prompt, "parse_mode": "HTML"})
                return
            elif p[1] == "logexport":
                f_path, cnt = export_logs_html()
                tg_send_document(cid, f_path, f"📊 <b>گزارش جامع مجوزهای UAC</b>\nتعداد کل رکوردها: <b>{cnt}</b>\n📦 یک نسخه هم در پوشه تخلیه <code>SWP</code> ذخیره شد.")
                return
            elif p[1] == "dbgmode":
                set_dbg_mode(p[2])
                t, kb = sys_overview(), debug_kb()
            elif p[1] == "dbghist":
                t, kb = render_dbg_history(), debug_kb()
            elif p[1] == "dbgask":
                _set_ui_state(f"dbg_{p[2]}")
                msg_p = "📁 مسیر کامل پوشه پروژه را بفرستید (مثلاً <code>/srv/ccil/muss/spokesperson</code>):" if p[2] == "scope" else "🔒 مسیر کامل پوشه یا فایل حساس را بفرستید (مثلاً <code>/srv/ccil/services/uac</code>):"
                tg_call("sendMessage", {"chat_id": cid, "text": msg_p, "parse_mode": "HTML"})
                return
            elif p[1] == "debug":
                t, kb = sys_overview(), debug_kb()
            elif p[1] == "selftest":
                t, kb = run_selftest(), {"inline_keyboard": [[{"text": "🔄 اجرای مجدد تست", "callback_data": "uac:selftest"}, {"text": "🏠 خانه", "callback_data": "uac:menu:home"}]]}
            elif p[1] in ("approve", "reject") and p[2]:
                t = handle_decision_cb(cb.get("data", ""))
                kb = {"inline_keyboard": [[{"text": "🏠 خانه", "callback_data": "uac:menu:home"}]]}
            elif p[1] == "upg" and p[2] and p[3] and p[4].isdigit():
                st_val = int(p[4])
                conn = get_db()
                conn.execute("UPDATE agent_perms SET state=? WHERE agent=? AND perm=?", (st_val, p[2], p[3]))
                conn.commit(); conn.close()
                lbl_map = {1: "🟢 مجاز", 2: "🔵 پرسیدن", 3: "🟡 یادگیری"}
                t = f"✅ سطح دسترسی <code>{p[3]}</code> برای ایجنت <b>{p[2]}</b> به <b>{lbl_map.get(st_val, st_val)}</b> ارتقا یافت."
                kb = {"inline_keyboard": [[{"text": "🔧 مشاهده ماتریس ایجنت", "callback_data": f"uac:ag:{p[2]}:indep"}, {"text": "🏠 خانه", "callback_data": "uac:menu:home"}]]}
            elif p[1] == "jit" and p[5]:
                act, ag, prm, rqid = p[2], p[3], p[4], p[5]
                conn = get_db()
                used = conn.execute("SELECT 1 FROM gate_logs WHERE decision='ASK_USED' AND reason=?", (rqid,)).fetchone()
                if used:
                    conn.close()
                    t = "⚠️ این کارت قبلاً استفاده شده است."
                else:
                    row = conn.execute("SELECT target FROM gate_logs WHERE reason=?", (rqid,)).fetchone()
                    tgt = row["target"] if row else "*"
                    cur = conn.execute("UPDATE gate_logs SET decision='ASK_USED' WHERE decision='ASK' AND reason=?", (rqid,))
                    if cur.rowcount == 0:
                        conn.execute("INSERT INTO gate_logs (ts, actor, channel, perm, target, decision, reason) VALUES (?, ?, 'jit', ?, ?, 'ASK_USED', ?)", (datetime.now(timezone.utc).isoformat(), ag, prm, tgt, rqid))
                    if act == "always":
                        conn.execute("INSERT INTO learned_patterns (agent, perm, pattern, ts) VALUES (?, ?, ?, ?)", (ag, prm, tgt, datetime.now(timezone.utc).isoformat()))
                        if prm != "protected":
                            conn.execute("UPDATE agent_perms SET state=1 WHERE agent=? AND perm=?", (ag, prm))
                    elif act == "once":
                        conn.execute("INSERT INTO gate_logs (ts, actor, channel, perm, target, decision, reason) VALUES (?, ?, 'jit', ?, ?, 'JIT_GRANTED', ?)", (datetime.now(timezone.utc).isoformat(), ag, prm, tgt, rqid))
                    conn.commit(); conn.close()
                    t = f"✅ مجوز <code>{prm}</code> برای <b>{ag}</b> ({'همیشه' if act=='always' else ('همین بار' if act=='once' else 'رد شد')}) ثبت شد."
                kb = {"inline_keyboard": [[{"text": "🏠 خانه", "callback_data": "uac:menu:home"}]]}
            elif p[1] == "vault":
                if len(p) > 2 and p[2] == "home":
                    t, kb = render_vault_home_mcp()
                elif len(p) > 3 and p[2] == "ch" and p[3]:
                    t, kb = render_vault_channel(p[3])
                elif len(p) > 2 and p[2] == "ask_r9":
                    _set_ui_state("ask_r9")
                    tg_call("sendMessage", {"chat_id": cid, "text": "🔑 کلید جدید 9Router را بفرستید:", "parse_mode": "HTML"})
                    return
                elif len(p) > 2 and p[2] == "rot_adp":
                    t = rotate_adapter_key()
                    kb = {"inline_keyboard": [[{"text": "🏠 خانه", "callback_data": "uac:menu:home"}]]}
                elif len(p) > 3 and p[2] == "prov" and p[3]:
                    provision_channel(p[3])
                    t, kb = render_vault_channel(p[3])
                elif len(p) > 3 and p[2] == "regen" and p[3]:
                    regenerate_mcp_channel(p[3])
                    t, kb = render_vault_channel(p[3])
                else:
                    t, kb = render_vault_home_mcp()
            elif p[1] == "vlt":
                if len(p) > 2 and p[2] == "new":
                    ch_new = create_next_channel()
                    t, kb = render_vault_home_mcp()
                    t = f"✅ کانال جدید <b>{ch_new}</b> ساخته شد.\n\n" + t
                elif len(p) > 3 and p[2] == "del" and p[3]:
                    ok_del = delete_channel(p[3])
                    t, kb = render_vault_home_mcp()
                    t = (f"🗑️ کانال <b>{p[3]}</b> حذف شد.\n\n" if ok_del else "⚠️ کانال پایه قابل حذف نیست.\n\n") + t
                elif len(p) > 3 and p[2] == "rot" and p[3]:
                    rotate_channel_token(p[3])
                    t, kb = render_vault_home_mcp()
                    t = f"🔄 توکن کانال <b>{p[3]}</b> تجدید شد.\n\n" + t
                else:
                    t, kb = render_vault_home_mcp()
            elif p[1] == "bat":
                if len(p) > 3 and p[2] == "sel" and p[3]:
                    v_chs = _load_vault().get("channels", {})
                    if p[3] not in v_chs:
                        t, kb = render_channels()
                        t = f"⚠️ کانال <code>{p[3]}</code> در خزانه کلیدها وجود ندارد.\n\n" + t
                    elif not v_chs[p[3]].get("connected", False):
                        t, kb = render_channels()
                        t = f"🔒 کانال <code>{p[3]}</code> قفل است — هنوز به Muse متصل نشده است.\n\n" + t
                    else:
                        set_active_channel(p[3])
                        t, kb = render_channels()
                elif len(p) > 2 and p[2] == "next":
                    cur = get_active_shift()
                    nxt = "mcpv2" if "mcpv1" in cur else "mcpv1"
                    t, kb = render_channels()
                    t = f"⏭️ شیفت بعدی پیشنهادی: <code>{nxt}</code> (فعال: <code>{', '.join(cur) or 'هیچ‌کدام'}</code>)\n\n" + t
                elif len(p) > 2 and p[2] == "sleep":
                    set_active_shift([])
                    t, kb = render_channels()
                    t = "💤 تمام کانال‌ها در وضعیت خواب قرار گرفتند.\n\n" + t
                else:
                    t, kb = render_channels()
            elif p[1] == "home":
                t, kb = render_home()
            else:
                t, kb = render_home()
            tg_call("editMessageText", {"chat_id": cid, "message_id": mid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
        elif cid == ADMIN_ID and p[0] == "dav":
            from dav.funcs.tg_card import handle_callback as handle_dav_cb
            t, kb = handle_dav_cb(cb.get("data", ""))
            tg_call("editMessageText", {"chat_id": cid, "message_id": mid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
        return

    msg = body.get("message") or {}
    cid = (msg.get("chat") or {}).get("id")
    mtxt = (msg.get("text") or "").strip()
    if cid == ADMIN_ID and mtxt:
        awaiting = _get_ui_state()
        if awaiting.startswith("ses_ren:") and mtxt and not mtxt.startswith("/"):
            _set_ui_state("")
            rsid = awaiting.split(":", 1)[1]
            rename_session(rsid, mtxt)
            tg_call("sendMessage", {"chat_id": cid, "text": f"✅ عنوان نشست <code>/s-{rsid}</code> به <b>{mtxt}</b> تغییر یافت.", "parse_mode": "HTML"}); return
        if awaiting == "jump" and mtxt.isdigit():
            _set_ui_state("")
            t, kb = render_logs(int(mtxt))
            tg_call("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb}); return
        if awaiting == "del" and re.match(r"^\d+(?:\s*[-–—]\s*\d+)?$", mtxt):
            _set_ui_state("")
            nums = [int(x) for x in re.findall(r"\d+", mtxt)]
            note = delete_log_page_range(nums[0], nums[-1])
            t, kb = render_logs(1, notice=note)
            tg_call("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb}); return
        if awaiting == "dbg_scope" and mtxt.startswith("/"):
            _set_ui_state(""); set_project_scope(mtxt)
            tg_call("sendMessage", {"chat_id": cid, "text": sys_overview(), "parse_mode": "HTML", "reply_markup": debug_kb()}); return
        if awaiting == "dbg_protect" and mtxt.startswith("/"):
            _set_ui_state(""); add_protected_path(mtxt)
            tg_call("sendMessage", {"chat_id": cid, "text": sys_overview(), "parse_mode": "HTML", "reply_markup": debug_kb()}); return
        if awaiting == "ask_r9" and mtxt.startswith("sk-"):
            _set_ui_state("")
            note = rotate_r9_key(mtxt)
            t, kb = render_vault_home_mcp()
            tg_call("sendMessage", {"chat_id": cid, "text": note + "\n\n" + t, "parse_mode": "HTML", "reply_markup": kb})
            return
        _set_ui_state("")

        if mtxt in ("/close", "/end", "پایان نشست"):
            ses = get_or_create_session("uac", mtxt)
            rep_t, rep_kb = close_session_and_report(ses["session_id"])
            tg_call("sendMessage", {"chat_id": cid, "text": rep_t, "parse_mode": "HTML", "reply_markup": rep_kb}); return
        if mtxt in ("/start", "/panel", "پنل", "پنل مدیر", "خانه"):
            t, kb = render_home(); tg_call("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb}); return
        if mtxt.startswith("/notif"):
            t, kb = render_notifications("all", 1); tg_call("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb}); return
        if mtxt.startswith("/logs"):
            pg = int(mtxt.split()[1]) if len(mtxt.split()) > 1 and mtxt.split()[1].isdigit() else 1
            t, kb = render_logs(pg); tg_call("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb}); return
        if mtxt.startswith("/log") and not mtxt.startswith("/logs"):
            parts = mtxt.split()
            lid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
            t, kb = render_log_detail(lid); tg_call("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb}); return
        if mtxt in ("/dbugr", "/dbugrroot"):
            set_dbg_mode("root" if mtxt == "/dbugrroot" else "dbugr")
            tg_call("sendMessage", {"chat_id": cid, "text": sys_overview(), "parse_mode": "HTML", "reply_markup": debug_kb()}); return
        if mtxt.startswith("/scope "):
            set_project_scope(mtxt.split(" ", 1)[1])
            tg_call("sendMessage", {"chat_id": cid, "text": sys_overview(), "parse_mode": "HTML", "reply_markup": debug_kb()}); return
        if mtxt.startswith("/protect "):
            add_protected_path(mtxt.split(" ", 1)[1])
            tg_call("sendMessage", {"chat_id": cid, "text": sys_overview(), "parse_mode": "HTML", "reply_markup": debug_kb()}); return
        if mtxt == "/selftest":
            tg_call("sendMessage", {"chat_id": cid, "text": run_selftest(), "parse_mode": "HTML"}); return
        if mtxt in ("/debug", "/status"):
            tg_call("sendMessage", {"chat_id": cid, "text": sys_overview(), "parse_mode": "HTML", "reply_markup": debug_kb()}); return
        if mtxt.startswith("/inspect ") or mtxt.startswith("/cat "):
            arg = mtxt.split(" ", 1)[1]
            tg_call("sendMessage", {"chat_id": cid, "text": inspect_target(arg), "parse_mode": "HTML"}); return
        if mtxt.startswith("/fix "):
            raw = mtxt[5:].strip()
            path_part, note = (raw.split("|", 1) + [""])[:2]
            snap = inspect_target(path_part.strip())
            log_dbg_event("fix_req", path_part.strip(), note.strip())
            enqueue_to_muse("uac_debugger", cid, f"درخواست دیباگ برای مسیر {path_part.strip()}:\n{note.strip()}\n\n{snap}")
            tg_call("sendMessage", {"chat_id": cid, "text": "🛠️ گزارش مسیر گرفته شد و برای ایجنت فعال MCP ارسال شد.", "parse_mode": "HTML"}); return
        if mtxt == "/routes":
            t, kb = render_channels(); tg_call("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb}); return
        if any(k in mtxt for k in ("پنل", "ماتریس", "مجوزها", "مدیریت")):
            t, kb = render_home(); tg_call("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
        else:
            tg_call("sendChatAction", {"chat_id": cid, "action": "typing"})
            rep = msg.get("reply_to_message") or {}
            rep_txt = (rep.get("text") or rep.get("caption") or "").strip()
            ses = get_or_create_session("uac", mtxt)
            append_message(ses["session_id"], "User", mtxt, tg_msg_id=msg.get("message_id"))
            ans = run_conscious_agent("UAC-Guardian-Advisor", cid, mtxt, reply_context=rep_txt)
            sr = tg_call("sendMessage", {"chat_id": cid, "text": f"{ans}\n\n🗂 <i>نشست /s-{ses['session_id']}</i>", "parse_mode": "HTML"})
            sent_mid = ((sr or {}).get("result") or {}).get("message_id")
            append_message(ses["session_id"], "UAC", ans, tg_msg_id=sent_mid)
