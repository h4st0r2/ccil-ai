import json, secrets, subprocess
from pathlib import Path

VAULT_FILE = Path("/srv/ccil/state/mcp_vault.json")
SWP_KEYS_FILE = Path("/srv/ccil/state/swp_active_keys.json")

def _load_vault() -> dict:
    VAULT_FILE.parent.mkdir(parents=True, exist_ok=True)
    if VAULT_FILE.exists():
        try:
            d = json.loads(VAULT_FILE.read_text(encoding="utf-8"))
            if "channels" in d:
                return d
        except Exception:
            pass
    # مقداردهی اولیه با mcpv1 و mcpv2 که متصل هستند
    data = {
        "channels": {
            "mcpv1": {"version": "v1", "token": secrets.token_urlsafe(24), "url": "https://0m.ykno.ir/mcp/v1", "connected": True, "active": True},
            "mcpv2": {"version": "v2", "token": secrets.token_urlsafe(24), "url": "https://0m.ykno.ir/mcp/v2", "connected": True, "active": True},
        }
    }
    _save_vault(data)
    return data

def _save_vault(data: dict):
    VAULT_FILE.parent.mkdir(parents=True, exist_ok=True)
    VAULT_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    # همگام‌سازی فایل مستقل کلیدهای فعال برای SWP و MCP Hub (جدا از .env)
    swp_export = {
        k: {"token": v["token"], "url": v["url"], "connected": v.get("connected", False)}
        for k, v in data["channels"].items() if v.get("active", True)
    }
    SWP_KEYS_FILE.write_text(json.dumps(swp_export, ensure_ascii=False, indent=2), encoding="utf-8")

def create_next_channel() -> str:
    data = _load_vault()
    nums = [int(k[4:]) for k in data["channels"] if k.startswith("mcpv") and k[4:].isdigit()]
    nxt = max(nums, default=0) + 1
    ch = f"mcpv{nxt}"
    data["channels"][ch] = {
        "version": f"v{nxt}",
        "token": secrets.token_urlsafe(24),
        "url": f"https://0m.ykno.ir/mcp/v{nxt}",
        "connected": False,
        "active": True
    }
    _save_vault(data)
    subprocess.run(["systemctl", "restart", "ccil-mcp-hub"], check=False)
    return ch

def rotate_channel_token(ch: str) -> str:
    data = _load_vault()
    if ch not in data["channels"]:
        num = ch[4:] if ch.startswith("mcpv") else "1"
        data["channels"][ch] = {"version": f"v{num}", "url": f"https://0m.ykno.ir/mcp/v{num}", "connected": False, "active": True}
    new_tok = secrets.token_urlsafe(24)
    data["channels"][ch]["token"] = new_tok
    _save_vault(data)
    subprocess.run(["systemctl", "restart", "ccil-mcp-hub"], check=False)
    return new_tok

def delete_channel(ch: str) -> bool:
    if ch == "mcpv1":
        return False  # کانال پایه غیرقابل حذف است
    data = _load_vault()
    if ch in data["channels"]:
        del data["channels"][ch]
        _save_vault(data)
        subprocess.run(["systemctl", "restart", "ccil-mcp-hub"], check=False)
        return True
    return False

def set_channel_connected(ch: str, state: bool = True):
    data = _load_vault()
    if ch in data["channels"]:
        data["channels"][ch]["connected"] = state
        _save_vault(data)

def render_vault_home() -> tuple:
    data = _load_vault()
    chs = sorted(data["channels"].keys(), key=lambda x: int(x[4:]) if x.startswith("mcpv") and x[4:].isdigit() else 99)
    lines = [
        "🔑 <b>[خزانه یکپارچه توکن‌ها و کانال‌های MCP]</b>",
        "📂 <i>فایل مستقل: state/mcp_vault.json (همگام با SWP و باتری)</i>",
        ""
    ]
    btn_rows = []
    for ch in chs:
        info = data["channels"][ch]
        st_icon = "🟢" if info.get("connected") else "⚫"
        full_url = f"{info['url']}?token={info['token']}"
        lines.append(f"{st_icon} <b>{ch}</b> (<code>{info['version']}</code>):")
        lines.append(f"  <code>{full_url}</code>")
        row = [{"text": f"🔄 Rotate {ch}", "callback_data": f"uac:vlt:rot:{ch}"}]
        if ch != "mcpv1":
            row.append({"text": f"🗑️ حذف {ch}", "callback_data": f"uac:vlt:del:{ch}"})
        btn_rows.append(row)

    btn_rows.append([{"text": "➕ ساخت کانال جدید (mcpv+)", "callback_data": "uac:vlt:new"}])
    btn_rows.append([
        {"text": "🔄 همگام‌سازی و بروزرسانی", "callback_data": "uac:vlt:home"},
        {"text": "🏠 خانه", "callback_data": "uac:menu:home"}
    ])
    return "\n".join(lines), {"inline_keyboard": btn_rows}
