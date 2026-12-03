#!/usr/bin/env python3
import json, urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path("/srv/ccil/muss/agents/codr0")
SESSIONS_FILE = BASE_DIR / "wizard_sessions.json"
LEARNED_GATES_FILE = BASE_DIR / "learned_gates.json"

DEFAULT_GATES = [
    {
        "id": "gate_mvp",
        "title": "گلوگاه ۱: ساده‌سازی و فازبندی (MVP)",
        "questions": [
            "آیا نسخه اول فقط روی هسته اصلی تمرکز کند و فیچرهای جانبی به فاز ۲ بروند؟",
            "آیا رابط کاربری اولیه ربات تلگرام / API باشد تا سریع‌ترین زمان تحویل را بگیریم؟",
            "آیا دیتابیس سبک (SQLite) برای شروع کافی است یا از روز اول دیتابیس توزیع‌شده لازم است؟",
            "آیا احراز هویت چندکاربره در فاز ۱ نیاز است یا فقط تک‌کاربره (Admin) باشد؟",
            "آیا خروجی قابل تست ظرف ۲۴ تا ۴۸ ساعت اول اولویت اصلی است؟"
        ]
    },
    {
        "id": "gate_scout",
        "title": "گلوگاه ۲: تحقیق نمونه‌های مشابه (ارسال شناسنامه به Scout)",
        "questions": [
            "آیا Scout الان گیت‌هاب و وب را برای یافتن پروژه‌های مشابه بگردد؟",
            "آیا هدف اصلی پیدا کردن کد آماده برای توسعه دادن (Fork/Extend) است؟",
            "آیا مقایسه مزایا، معایب و درصد پوشش نیازهای تو روی گزینه‌ها انجام شود؟",
            "آیا دایرکتوری‌های MCP و ابزارهای آماده هم بررسی شوند؟"
        ]
    },
    {
        "id": "gate_stack",
        "title": "گلوگاه ۳: مقایسه زبان‌ها و زیرساخت اجرا",
        "questions": [
            "آیا اجرای سبک و بدون سرور (مثل TypeScript روی Cloudflare Workers) اولویت دارد؟",
            "یا پردازش سنگین/کرال و فایل‌سیستم (Python روی سرور VPS فعلی) مناسب‌تر است؟",
            "آیا نیاز به اتصال مستقیم به سرویس‌های داخلی CCIL (روی 127.0.77.1) دارد؟",
            "آیا هزینه صفر/حداقلی زیرساخت در اولویت است؟"
        ]
    },
    {
        "id": "gate_features",
        "title": "گلوگاه ۴: فیچرهای توسعه و نقشه ساخت",
        "questions": [
            "آیا سیستم لاگ و مانیتورینگ وضعیت در تلگرام اضافه شود؟",
            "آیا ساختار پلاگین/ماژولار برای افزودن فیچرهای بعدی ساخته شود؟",
            "آیا الان وارد فاز تولید کد و ساختار فایل‌های پروژه شویم؟"
        ]
    }
]

def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return default

def save_json(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def get_gates():
    learned = load_json(LEARNED_GATES_FILE, {})
    gates = json.loads(json.dumps(DEFAULT_GATES))
    for g in gates:
        extra = learned.get(g["id"], [])
        g["questions"].extend(extra)
    return gates

def teach_gate(gate_id: str, new_question: str):
    learned = load_json(LEARNED_GATES_FILE, {})
    learned.setdefault(gate_id, []).append(new_question.strip())
    save_json(LEARNED_GATES_FILE, learned)

def get_session(chat_id: int):
    sessions = load_json(SESSIONS_FILE, {})
    key = str(chat_id)
    if key not in sessions:
        sessions[key] = {
            "mode": "brainstorm",
            "notes": [],
            "summary": "",
            "gate_idx": 0,
            "q_idx": 0,
            "answers": {},
            "wizard_msg_id": None,
            "awaiting_text": False,
        }
        save_json(SESSIONS_FILE, sessions)
    return sessions[key]

def update_session(chat_id: int, sess: dict):
    sessions = load_json(SESSIONS_FILE, {})
    sessions[str(chat_id)] = sess
    save_json(SESSIONS_FILE, sessions)

def render_brainstorm_card(sess: dict):
    count = len(sess["notes"])
    last_items = "\n".join([f"• {n[:90]}" for n in sess["notes"][-5:]])
    text = (
        f"🧠 <b>[codr · اتاق فکر و کلنجار ایده]</b>\n"
        f"تا الان <b>{count}</b> پیام/نکته از ایده‌ات ثبت شده است:\n\n"
        f"{last_items}\n\n"
        f"هر چقدر می‌خواهی ادامه بده و جزئیات اضافه کن؛ هر وقت آماده بودی دکمه زیر را بزن:"
    )
    kb = {
        "inline_keyboard": [
            [{"text": "📋 جمع‌بندی ایده و شروع پرسشنامه", "callback_data": "wiz:summarize"}],
            [{"text": "🗑️ پاک کردن و شروع ایده جدید", "callback_data": "wiz:reset"}],
        ]
    }
    return text, kb

def render_wizard_card(sess: dict):
    gates = get_gates()
    g_idx = max(0, min(sess["gate_idx"], len(gates) - 1))
    gate = gates[g_idx]
    qs = gate["questions"]
    q_idx = max(0, min(sess["q_idx"], len(qs) - 1))
    current_q = qs[q_idx]
    ans_key = f"{gate['id']}:{q_idx}"
    prev_ans = sess["answers"].get(ans_key, "⏳ بی‌پاسخ")

    q_lines = []
    for i, q in enumerate(qs):
        st = sess["answers"].get(f"{gate['id']}:{i}", "▫️")
        marker = "👉" if i == q_idx else st
        q_lines.append(f"{marker} <b>{i+1}.</b> {q}")

    text = (
        f"🏗️ <b>[codr · معمار پروژه]</b> ({g_idx+1}/{len(gates)})\n"
        f"📌 <b>خلاصه ایده:</b> {sess['summary'][:220]}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🚧 <b>{gate['title']}</b>\n\n"
        + "\n".join(q_lines)
        + f"\n\n❓ <b>سوال فعلی ({q_idx+1}/{len(qs)}):</b>\n<i>{current_q}</i>\n"
        f"وضعیت فعلی: <b>{prev_ans}</b>"
    )

    row1 = [
        {"text": "✅ تایید", "callback_data": "wiz:ans:yes"},
        {"text": "❌ رد", "callback_data": "wiz:ans:no"},
        {"text": "✍️ متن دلخواه", "callback_data": "wiz:ans:text"},
    ]
    row2 = [
        {"text": "⬅️ قبلی", "callback_data": "wiz:prev"},
        {"text": "➡️ بعدی", "callback_data": "wiz:next"},
    ]
    row3 = []
    if gate["id"] == "gate_scout":
        row3.append({"text": "🔍 اعزام Scout برای جستجو و مقایسه", "callback_data": "wiz:run_scout"})
    row3.append({"text": "➕ برگشت به کلنجار ایده", "callback_data": "wiz:back_brainstorm"})

    return text, {"inline_keyboard": [row1, row2, row3]}

def dispatch_to_scout(sess: dict):
    payload = {
        "title": sess["summary"][:120],
        "keywords": sess["summary"][:100],
        "must_haves": sess["notes"][-5:],
    }
    req = urllib.request.Request(
        "http://127.0.77.1:7102/research",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        res = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
        return res.get("report", {})
    except Exception as e:
        return {"error": str(e)}
