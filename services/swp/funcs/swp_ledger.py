import json, sqlite3
from datetime import datetime, timezone
from pathlib import Path

SWP_DB = Path("/srv/ccil/services/swp/compiled/swp.db")
STORAGE_ROOT = Path("/srv/ccil/storage")

def get_swp_db():
    SWP_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(SWP_DB))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS file_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            agent TEXT NOT NULL,
            file_path TEXT NOT NULL UNIQUE,
            size_bytes INTEGER NOT NULL,
            file_type TEXT NOT NULL,
            policy TEXT NOT NULL DEFAULT 'keep',
            status TEXT NOT NULL DEFAULT 'registered',
            note TEXT DEFAULT ''
        )
    """)
    conn.commit()
    return conn

def register_file(agent: str, file_path: str, policy: str = "keep", note: str = "") -> dict:
    p = Path(file_path).resolve()
    if not p.exists() or not p.is_file():
        return {"ok": False, "error": f"فایل یافت نشد: {file_path}"}
    size_b = p.stat().st_size
    ftype = p.suffix.lower().lstrip(".") or "bin"
    now = datetime.now(timezone.utc).isoformat()
    conn = get_swp_db()
    conn.execute("""
        INSERT INTO file_ledger (ts, agent, file_path, size_bytes, file_type, policy, status, note)
        VALUES (?, ?, ?, ?, ?, ?, 'registered', ?)
        ON CONFLICT(file_path) DO UPDATE SET
            ts=excluded.ts, agent=excluded.agent, size_bytes=excluded.size_bytes,
            file_type=excluded.file_type, policy=excluded.policy, note=excluded.note
    """, (now, agent, str(p), size_b, ftype, policy, note))
    conn.commit()
    row = conn.execute("SELECT * FROM file_ledger WHERE file_path=?", (str(p),)).fetchone()
    conn.close()
    return {"ok": True, "record": dict(row)}

def list_ledger(limit: int = 20, agent: str = "") -> list:
    conn = get_swp_db()
    if agent:
        rows = conn.execute("SELECT * FROM file_ledger WHERE agent=? ORDER BY id DESC LIMIT ?", (agent, limit)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM file_ledger ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]
