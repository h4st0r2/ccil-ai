import json, re, sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
NTF_STORE = Path("/srv/ccil/state/notifications_history.json")
UAC_DB = Path("/srv/ccil/services/uac/uac.db")

CAT_META = {
    "all": ("📋 همه", None),
    "A": ("🚨 بحرانی (A)", "A"),
    "P": ("🔐 مجوزها (P)", "P"),
    "S": ("📊 گزارش‌ها (S)", "S"),
    "I": ("ℹ️ خبری (I)", "I"),
}

def _classify_prio(urgency: str, source: str, title: str) -> str:
    u = (urgency or "").upper()
    s = (source or "").upper()
    t = (title or "").upper()
    if u in ("RED", "CRITICAL", "HIGH", "URGENT") or "ALERT" in t or "خط قرمز" in title or "باگ" in title:
        return "A"
    if u in ("ASK", "PERM", "APPROVAL") or "JIT" in s or "مجوز" in title or "تایید" in title:
        return "P"
    if "DAILY" in s or "DAV" in s or "SWP" in s or "گزارش" in title:
        return "S"
    return "I"

def _sync_from_db_and_logs() -> list:
    NTF_STORE.parent.mkdir(parents=True, exist_ok=True)
    items = []
    if NTF_STORE.exists():
        try:
            items = json.loads(NTF_STORE.read_text(encoding="utf-8"))
        except Exception:
            items = []

    known_raw = {x.get("raw_key") for x in items if x.get("raw_key")}

    # 1. خواندن از uac_notifications_v2 با ستون‌های دقیق
    if UAC_DB.exists():
        try:
            conn = sqlite3.connect(UAC_DB)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM uac_notifications_v2 ORDER BY id ASC").fetchall()
            for r in rows:
                rk = f"uac_notifications_v2:{r['id']}"
                if rk in known_raw:
                    continue
                ts_str = str(r["ts"] or "")
                yymmdd = re.sub(r"[^0-9]", "", ts_str)[2:8]
                if len(yymmdd) != 6:
                    yymmdd = datetime.now(TEHRAN_TZ).strftime("%y%m%d")
                title = str(r["title"] or "رویداد سیستمی")
                src = str(r["source"] or "UAC")
                urg = str(r["urgency"] or "normal")
                prio = _classify_prio(urg, src, title)
                day_seq = sum(1 for x in items if x.get("yymmdd") == yymmdd) + 1
                nid = f"{yymmdd}{prio}{day_seq:03d}"
                body_parts = [f"📡 <b>منبع:</b> <code>{src}</code> | <b>وضعیت:</b> <code>{r['status'] or 'new'}</code>"]
                if r["body_text"]:
                    body_parts.append(str(r["body_text"]))
                if r["dav_note"]:
                    body_parts.append(f"🧠 <b>یادداشت DAV:</b> {r['dav_note']}")
                items.append({
                    "id": nid,
                    "yymmdd": yymmdd,
                    "prio": prio,
                    "title": title[:80],
                    "body": "\n\n".join(body_parts),
                    "time": ts_str[11:16] if len(ts_str) >= 16 else ts_str,
                    "raw_key": rk
                })
                known_raw.add(rk)
            conn.close()
        except Exception:
            pass

    # 2. بازیابی تاریخچه قدیمی از فایل‌های گزارش DAV / dbugr / بکاپ‌ها در /srv/ccil
    for log_dir in [Path("/srv/ccil/state"), Path("/srv/ccil/logs"), Path("/srv/ccil/services/dav")]:
        if not log_dir.exists():
            continue
        for f in sorted(log_dir.rglob("*.json")):
            if f.name in ("notifications_history.json", "mcp_vault.json", "swp_active_keys.json"):
                continue
            try:
                raw = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    for idx, entry in enumerate(raw):
                        if isinstance(entry, dict) and ("title" in entry or "summary" in entry):
                            rk = f"archive:{f.name}:{idx}"
                            if rk in known_raw:
                                continue
                            ts_s = str(entry.get("ts") or entry.get("date") or "")
                            yymmdd = re.sub(r"[^0-9]", "", ts_s)[2:8]
                            if len(yymmdd) != 6:
                                yymmdd = datetime.now(TEHRAN_TZ).strftime("%y%m%d")
                            ttl = str(entry.get("title") or entry.get("summary") or f.stem)
                            bdy = str(entry.get("body") or entry.get("body_text") or entry.get("details") or ttl)
                            prio = _classify_prio(str(entry.get("urgency", "")), f.stem, ttl)
                            day_seq = sum(1 for x in items if x.get("yymmdd") == yymmdd) + 1
                            items.append({
                                "id": f"{yymmdd}{prio}{day_seq:03d}",
                                "yymmdd": yymmdd,
                                "prio": prio,
                                "title": ttl[:80],
                                "body": bdy,
                                "time": ts_s[11:16] if len(ts_s) >= 16 else "آرشیو",
                                "raw_key": rk
                            })
                            known_raw.add(rk)
            except Exception:
                pass

    NTF_STORE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    return list(reversed(items))

def render_notif_center(cat: str = "all", page: int = 1) -> tuple:
    all_items = _sync_from_db_and_logs()
    if cat in ("A", "P", "S", "I"):
        filtered = [x for x in all_items if x.get("prio") == cat]
    else:
        cat = "all"
        filtered = all_items

    per_page = 6
    total = len(filtered)
    max_pg = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, max_pg))
    chunk = filtered[(page - 1) * per_page : page * per_page]

    cat_label = CAT_META.get(cat, ("📋 همه", None))[0]
    lines = [
        f"🔔 <b>[مرکز نوتیفیکیشن‌ها • {cat_label}]</b> (کل: {total} | صفحه {page}/{max_pg})",
        "💡 <i>روی دستور آبی هر مورد بزنید تا جزئیات کامل باز شود:</i>",
        ""
    ]
    if not chunk:
        lines.append("<i>موردی در این دسته ثبت نشده است.</i>")
    else:
        for it in chunk:
            icon = {"A": "🔴", "P": "🟡", "S": "🔵", "I": "⚪"}.get(it.get("prio"), "⚪")
            lines.append(f"{icon} /n-{it['id']} | <b>{it['title']}</b> ({it.get('time', '')})")

    kb = [
        [
            {"text": ("✅ " if cat == "all" else "") + "📋 همه", "callback_data": "uac:notif:all:1"},
            {"text": ("✅ " if cat == "A" else "") + "🚨 بحرانی (A)", "callback_data": "uac:notif:A:1"},
            {"text": ("✅ " if cat == "P" else "") + "🔐 مجوزها (P)", "callback_data": "uac:notif:P:1"},
        ],
        [
            {"text": ("✅ " if cat == "S" else "") + "📊 گزارش‌ها (S)", "callback_data": "uac:notif:S:1"},
            {"text": ("✅ " if cat == "I" else "") + "ℹ️ خبری (I)", "callback_data": "uac:notif:I:1"},
        ]
    ]
    nav_row = []
    if page > 1:
        nav_row.append({"text": "⬅️ صفحه قبل", "callback_data": f"uac:notif:{cat}:{page-1}"})
    if page < max_pg:
        nav_row.append({"text": "صفحه بعد ➡️", "callback_data": f"uac:notif:{cat}:{page+1}"})
    if nav_row:
        kb.append(nav_row)

    kb.append([
        {"text": "🔄 بروزرسانی", "callback_data": f"uac:notif:{cat}:{page}"},
        {"text": "🏠 خانه", "callback_data": "uac:menu:home"}
    ])
    return "\n".join(lines), {"inline_keyboard": kb}

def render_notif_detail(nid: str) -> tuple:
    all_items = _sync_from_db_and_logs()
    target = next((x for x in all_items if x["id"].lower() == nid.lower()), None)
    if not target:
        txt = f"⚠️ نوتیفیکیشن با شناسه <code>/n-{nid}</code> یافت نشد."
    else:
        icon = {"A": "🔴 بحرانی (A)", "P": "🟡 مجوز (P)", "S": "🔵 گزارش سیستمی (S)", "I": "⚪ خبری (I)"}.get(target.get("prio"), "⚪")
        txt = (
            f"📌 <b>جزئیات رویداد <code>/n-{target['id']}</code></b>\n"
            f"🏷 دسته: {icon} | 🕒 زمان: <code>{target.get('time', '')}</code>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>{target['title']}</b>\n\n"
            f"{target['body']}"
        )
    kb = {"inline_keyboard": [[
        {"text": "🔙 بازگشت به لیست", "callback_data": "uac:notif:all:1"},
        {"text": "🏠 خانه", "callback_data": "uac:menu:home"}
    ]]}
    return txt, kb
