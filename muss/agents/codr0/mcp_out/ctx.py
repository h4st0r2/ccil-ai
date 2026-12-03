import os, re, sys
from pathlib import Path

sys.path.insert(0, "/srv/ccil/services/uac")
from funcs.dbg_mgr import check_protected_access, load_dbg_state

BASE_DIR = Path(os.environ.get("CODR0_DATA_DIR", "/srv/ccil/muss/agents/codr0"))
CH_BASE = Path("/var/lib/ccil/.ch")
SHARED_INBOX = BASE_DIR / "queue" / "inbox.jsonl"
SHARED_ANSWERED = BASE_DIR / "queue" / "answered.json"
ACTIVE_FILE = CH_BASE / "active_channel.txt"

HIDDEN_PARTS = {"mcp-hub", "vault", ".ch", "__pycache__", ".git"}
HIDDEN_NAMES = {".env", ".master_key", "secrets.db", "battery_tehran.py", "battery_op.py", "dbg_state.json"}

def _active_ch() -> str:
    if ACTIVE_FILE.exists():
        v = ACTIVE_FILE.read_text(encoding="utf-8").strip()
        if v: return v
    return "mcpv1"

def is_hidden(p: Path) -> bool:
    if p.name in HIDDEN_NAMES or p.name.startswith(".env"):
        return True
    return any(part in HIDDEN_PARTS for part in p.parts)

def get_ctx(arg="mcpv1"):
    raw = arg.get("_channel") if isinstance(arg, dict) else arg
    ch = re.sub(r"[^a-zA-Z0-9_-]", "", str(raw or "mcpv1")) or "mcpv1"
    ch_dir = CH_BASE / ch
    ch_dir.mkdir(parents=True, exist_ok=True)
    is_active = (ch == _active_ch())
    st = load_dbg_state()
    root_dir = Path("/srv/ccil") if st["mode"] == "dbugr(root)" else Path(st["project_scope"])
    return {
        "channel": ch,
        "dbg_mode": st["mode"],
        "inbox": SHARED_INBOX if is_active else (ch_dir / "queue" / "inbox.jsonl"),
        "answered": SHARED_ANSWERED if is_active else (ch_dir / "answered.json"),
        "sandbox": root_dir,
    }

def safe_path(ctx: dict, rel: str):
    st = load_dbg_state()
    mode = st["mode"]
    raw = (rel or ".").strip()

    if mode in ("dbg", "dbugr"):
        scope = Path(st["project_scope"]).resolve()
        target = Path(raw).resolve() if raw.startswith("/") else (scope / raw).resolve()
        if target != scope and not str(target).startswith(str(scope) + "/"):
            raise ValueError(f"محدودیت حالت dbugr: فقط پوشه پروژه فعال ({scope}) قابل دسترسی است.")
    else:
        # حالت dbugr(root): کل سرور قابل مشاهده است (به جز فایل‌های مخفی چنداکانتی)
        base = Path("/srv/ccil").resolve()
        target = Path(raw).resolve() if raw.startswith("/") else (base / raw).resolve()
        if is_hidden(target):
            return None
        ok, msg = check_protected_access(target)
        if not ok:
            raise ValueError(f"🛡️ {msg}")

    if is_hidden(target):
        return None
    return target
