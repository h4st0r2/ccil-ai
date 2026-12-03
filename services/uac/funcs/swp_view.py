import shutil, sqlite3
from pathlib import Path

UAC_DB = Path("/srv/ccil/services/uac/uac.db")

def render_swp_panel() -> tuple:
    du = shutil.disk_usage("/")
    disk_pct = round((du.used / du.total) * 100, 1)
    free_gb = round(du.free / (1024**3), 2)

    conn = sqlite3.connect(UAC_DB)
    conn.execute("""
    CREATE TABLE IF NOT EXISTS swp_backup_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        week_tag TEXT NOT NULL,
        bot_scope TEXT NOT NULL DEFAULT 'all',
        repo_history TEXT NOT NULL,
        repo_knowledge TEXT NOT NULL,
        sql_shard TEXT NOT NULL,
        md_count INTEGER DEFAULT 0,
        status TEXT NOT NULL
    )""")
    rows = conn.execute(
        "SELECT week_tag, repo_history, repo_knowledge, sql_shard, md_count, status, ts FROM swp_backup_ledger ORDER BY id DESC LIMIT 6"
    ).fetchall()
    conn.close()

    lines = [
        "📦 <b>[پنل جامع سِپ (SWP) — مدیریت بکاپ و فضای دیسک]</b>",
        f"💾 <b>وضعیت دیسک سرور:</b> {disk_pct}% پر ({free_gb} GB آزاد)",
        "⏱ <b>چرخه خودکار:</b> چک ساعتی دیسک (Drive) + بکاپ هفتگی GitHub",
        ""
    ]
    if rows:
        lines.append("🗂 <b>آخرین گزارش‌های آپلود هفتگی:</b>")
        for w, rh, rk, sq, mdc, st, ts in rows:
            lines.append(f"• هفته <code>{w}</code> | {mdc} چت MD | شارد: <code>{sq}</code>")
            lines.append(f"  🔗 تاریخچه: {rh}")
            lines.append(f"  🧠 دانش بهینه: {rk}")
    else:
        lines.append("ℹ️ هنوز رکورد بکاپ هفتگی در جدول ثبت نشده است (با دکمه زیر همین الان اجرا کن).")

    kb = {
        "inline_keyboard": [
            [{"text": "🚀 اجرای بکاپ هفتگی فوری (MD + SQL)", "callback_data": "uac:swp:run_weekly"}],
            [{"text": "🧹 چک اضطراری دیسک و انتقال به Drive", "callback_data": "uac:swp:run_hourly"}],
            [{"text": "🔄 بروزرسانی پنل", "callback_data": "uac:swp:home"}, {"text": "🏠 خانه", "callback_data": "uac:home"}]
        ]
    }
    return "\n".join(lines), kb
