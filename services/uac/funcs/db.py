import sqlite3
from pathlib import Path

DB_PATH = Path("/srv/ccil/services/uac/compiled/uac.db")
TEAMS = {
    "indep": {"title": "🏛️ مستقل", "agents": ["uac", "dav", "swp"]},
    "muss": {"title": "🧠 موسز (Muss)", "agents": ["codr", "img_studio", "file_ops", "crawler", "dbugr", "planner", "scout", "ment"]},
    "nuls": {"title": "⚡ نالز (Nuls)", "agents": ["forge", "gate", "intel", "ops", "prism"]},
}
ALL_AGENTS = [a for t in TEAMS.values() for a in t["agents"]]
PERMS = [("web", "🌐 اینترنت"), ("read", "📂 خواندن"), ("write", "✍️ نوشتن"), ("exec", "⚙️ اجرا"), ("telegram", "💬 تلگرام")]
STATE_META = {0: "🔴 رد", 1: "🟢 مجاز", 2: "🔵 پرسیدن", 3: "🟡 یادگرفتن"}

def get_db():
    conn = sqlite3.connect(DB_PATH); conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS agent_perms (agent TEXT, perm TEXT, state INTEGER DEFAULT 0, last_used TEXT DEFAULT '-', PRIMARY KEY (agent, perm))")
    conn.execute("CREATE TABLE IF NOT EXISTS learned_patterns (id INTEGER PRIMARY KEY AUTOINCREMENT, agent TEXT, perm TEXT, pattern TEXT, ts TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS channel_battery (channel TEXT PRIMARY KEY, connected INTEGER DEFAULT 0, last_probe TEXT DEFAULT '-')")
    conn.execute("CREATE TABLE IF NOT EXISTS decisions (id TEXT PRIMARY KEY, agent TEXT, target TEXT, risk TEXT, battery_cost REAL, title TEXT, detail TEXT, dav_note TEXT, status TEXT, created_at TEXT, updated_at TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS gate_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, channel TEXT, perm TEXT, target TEXT, decision TEXT, reason TEXT)")
    conn.execute("""CREATE TABLE IF NOT EXISTS notifications (
        id TEXT PRIMARY KEY,
        category TEXT NOT NULL,
        agent TEXT NOT NULL,
        target TEXT DEFAULT '-',
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        dav_insight TEXT DEFAULT '',
        status TEXT DEFAULT 'info',
        ref_id TEXT DEFAULT '',
        ts TEXT NOT NULL
    )""")
    for ag in ALL_AGENTS:
        for p, _ in PERMS:
            if ag == "uac":
                st = 1
            elif ag in ("dav", "swp"):
                st = 1 if p in ("read", "web") else 3
            elif ag in TEAMS["muss"]["agents"]:
                st = 1 if p in ("read", "web") else 3
            else:
                st = 1 if p in ("read", "web") else 2
            conn.execute("INSERT OR IGNORE INTO agent_perms (agent, perm, state) VALUES (?, ?, ?)", (ag, p, st))
    conn.commit(); return conn

AGENTS = ALL_AGENTS
