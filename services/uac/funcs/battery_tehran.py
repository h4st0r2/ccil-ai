import json, secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .r9_quota import get_r9_quota_summary

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
DAYS_FA = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنج‌شنبه", "جمعه", "شنبه", "یک‌شنبه"]
CH_BASE = Path("/var/lib/ccil/.ch")
ACTIVE_FILE = CH_BASE / "active_channel.txt"
SHIFT_FILE = CH_BASE / "active_shift.json"
ALL_CHANNELS = [f"mcpv{i}" for i in range(1, 16)]

DEFAULTS = {
    "mcpv1": {"reset_wd": 1, "reset_h": 20, "reset_m": 24, "used_pct": 49.0, "configured": True, "connected": True},
    "mcpv2": {"reset_wd": 5, "reset_h": 7, "reset_m": 24, "used_pct": 100.0, "configured": True, "connected": True},
}
for i in range(3, 16):
    DEFAULTS[f"mcpv{i}"] = {"reset_wd": 4, "reset_h": 23, "reset_m": 59, "used_pct": 0.0, "configured": False}

def get_active_channel() -> str:
    if ACTIVE_FILE.exists():
        val = ACTIVE_FILE.read_text(encoding="utf-8").strip()
        if val in DEFAULTS:
            return val
    return "mcpv1"

def get_active_shift() -> list:
    if SHIFT_FILE.exists():
        try:
            d = json.loads(SHIFT_FILE.read_text(encoding="utf-8"))
            if isinstance(d.get("shift"), list) and d["shift"]:
                return d["shift"][:2]
        except Exception:
            pass
    return [get_active_channel()]

def set_active_shift(channels: list):
    valid = [c for c in channels if c in DEFAULTS][:2]
    if not valid:
        return
    CH_BASE.mkdir(parents=True, exist_ok=True)
    SHIFT_FILE.write_text(json.dumps({"shift": valid, "updated_at": datetime.now(TEHRAN_TZ).isoformat()}, ensure_ascii=False), encoding="utf-8")
    set_active_channel(valid[0])

def ensure_channel_token(ch: str) -> str:
    env_p = Path("/srv/ccil/services/mcp-hub/.env")
    num = ch.replace("mcpv", "")
    key_name = f"MCP_V{num}_TOKEN"
    lines = env_p.read_text(encoding="utf-8").splitlines() if env_p.exists() else []
    for l in lines:
        if l.startswith(f"{key_name}="):
            return l.split("=", 1)[1].strip()
    tok = f"ccil-{ch}-{secrets.token_hex(12)}"
    lines.append(f"{key_name}={tok}")
    env_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tok

def provision_channel(ch: str) -> dict:
    if ch not in DEFAULTS:
        return {"ok": False, "error": "invalid_channel"}
    tok = ensure_channel_token(ch)
    now = datetime.now(TEHRAN_TZ)
    m = save_channel_manifest(ch, {
        "configured": True, "connected": True,
        "used_pct": 0.0,
        "reset_wd": now.weekday(),
        "reset_h": now.hour,
        "reset_m": now.minute,
    })
    return {
        "ok": True,
        "channel": ch,
        "mcp_url": f"https://0m.ykno.ir/mcp/v{ch.replace('mcpv','')}?token={tok}",
        "manifest": m,
    }

def set_active_channel(ch: str):
    if ch not in DEFAULTS:
        return
    CH_BASE.mkdir(parents=True, exist_ok=True)
    ACTIVE_FILE.write_text(ch, encoding="utf-8")
    rp = Path("/srv/ccil/services/mcp-hub/mcp_routes.json")
    if rp.exists():
        d = json.loads(rp.read_text(encoding="utf-8"))
        if "gw" in d.get("backends", {}):
            d["backends"]["gw"]["url"] = f"http://127.0.77.1:7100/mcp/v1?channel={ch}"
            rp.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")

def load_channel_manifest(ch: str) -> dict:
    p = CH_BASE / ch / "manifest.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    base = dict(DEFAULTS.get(ch, DEFAULTS["mcpv1"]), channel=ch)
    if p.exists():
        try:
            base.update(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            pass
    else:
        p.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
    return base

def save_channel_manifest(ch: str, updates: dict) -> dict:
    m = load_channel_manifest(ch)
    m.update(updates)
    (CH_BASE / ch / "manifest.json").write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    return m


def _format_channel_status_line(ch: str, active_ch: str, rep: dict) -> str:
    conn = bool(rep.get("connected", ch in ("mcpv1", "mcpv2")))
    if not conn:
        return f"⚫ <code>{ch}</code>: <i>در انتظار اتصال به Muse (قفل)</i>"
    dot = "🟢" if ch == active_ch else "⚪"
    ex_tot = int(rep.get("extra_total", 0) or 0)
    ex_used = int(rep.get("extra_used", 0) or 0)
    ex_str = f" | ➕اضافه: {ex_used}/{ex_tot}" if ex_tot > 0 else " | ➕اضافه: در انتظار استعلام"
    return f"{dot} <code>{ch}</code>: {rep['used_pct']:.1f}% / {rep['fair_pct']:.1f}% | روز {rep['personal_day']}/7{ex_str}"

def get_battery_report(ch: str) -> dict:
    from funcs.vault_manager import _load_vault
    v_chs = _load_vault().get("channels", {})
    v_info = v_chs.get(ch, {})
    m = load_channel_manifest(ch)
    used_pct = float(m.get("used_pct", 49.0 if ch == "mcpv1" else (100.0 if ch == "mcpv2" else 0.0)) or 0.0)
    now_teh = datetime.now(timezone(timedelta(hours=3, minutes=30)))
    days_back = (now_teh.weekday() - 4) % 7
    last_reset = (now_teh - timedelta(days=days_back)).replace(hour=23, minute=59, second=0, microsecond=0)
    if last_reset > now_teh:
        last_reset -= timedelta(days=7)
    elapsed_sec = max(0.0, (now_teh - last_reset).total_seconds())
    personal_day = min(7, int(elapsed_sec // 86400) + 1)
    win_idx = min(56, int(elapsed_sec // 10800) + 1)
    fair_pct = round((win_idx / 56.0) * 100.0, 1)
    conn = bool(v_info.get("connected", ch in ("mcpv1", "mcpv2")))
    ex_tot = float(m.get("extra_total", 1000 if ch == "mcpv2" else 0) or 0)
    ex_used = float(m.get("extra_used", 150 if ch == "mcpv2" else 0) or 0)
    return {
        "channel": ch,
        "used_pct": used_pct,
        "fair_pct": fair_pct,
        "personal_day": personal_day,
        "connected": conn,
        "extra_total": ex_tot,
        "extra_used": ex_used,
        "window": f"{win_idx}/56",
        "configured": ch in v_chs,
    }

def render_channels():
    from funcs.vault_manager import _load_vault
    v_chs = _load_vault().get("channels", {})
    channels = sorted(v_chs.keys(), key=lambda x: int(x[4:]) if x.startswith("mcpv") and x[4:].isdigit() else 99)
    if not channels:
        channels = ["mcpv1", "mcpv2"]
    active_ch = get_active_channel()
    if active_ch not in channels:
        active_ch = channels[0]
    lines = [
        "🔋 <b>[مدیریت باتری و کانال‌های متصل MCP]</b>",
        f"⚡ شیفت بیدار فعلی: <code>{active_ch}</code> | کلیدهای ثبت‌شده: {len(channels)} کانال",
        ""
    ]
    btn_rows, cur_row = [], []
    for ch in channels:
        rep = get_battery_report(ch)
        lines.append(_format_channel_status_line(ch, active_ch, rep))
        lbl = f"✅ {ch}" if ch == active_ch else (f"⚪ {ch}" if rep["connected"] else f"🔒 {ch}")
        cur_row.append({"text": lbl, "callback_data": f"uac:bat:sel:{ch}"})
        if len(cur_row) == 3:
            btn_rows.append(cur_row)
            cur_row = []
    if cur_row:
        btn_rows.append(cur_row)
    btn_rows.append([
        {"text": "⏭ پیشنهاد شیفت بعدی", "callback_data": "uac:bat:next"},
        {"text": "💤 خواب همه (توقف)", "callback_data": "uac:bat:sleep"},
    ])
    btn_rows.append([
        {"text": "🔄 رفرش از خزانه", "callback_data": "uac:bat:view"},
        {"text": "🏠 خانه", "callback_data": "uac:menu:home"},
    ])
    return chr(10).join(lines), {"inline_keyboard": btn_rows}
