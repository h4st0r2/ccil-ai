from cycle_tracker import get_current_cycle_info, record_response_latency
from session_hub import get_or_create_session, append_message, build_cross_bot_handoff_card
#!/usr/bin/env python3
import json, os, re, sys, time, urllib.request
from pathlib import Path

sys.path.insert(0, "/srv/ccil/agents")
sys.path.insert(0, "/srv/ccil/services")
from loader import AGENTS_ROOT, run_agent_tool

INBOX_FILE = Path("/srv/ccil/muss/agents/codr0/queue/inbox.jsonl")
OFFSET_FILE = Path("/srv/ccil/muss/agents/codr0/queue/worker_offset.json")
INST_DIR = Path("/srv/ccil/nuls/instances")
BOTS_DIR = Path("/srv/ccil/bots")

ROUTE_MAP = {
    "codr-bot": ("forge", "codr-bot"),
    "blendr-bot": ("prism", "blendr-bot"),
    "Blendr": ("prism", "blendr-bot"),
    "crawlr-bot": ("intel", "crawlr-bot"),
    "uac-bot": ("ops", "uac-bot"),
}

def load_offset() -> int:
    if OFFSET_FILE.exists():
        try:
            return int(json.loads(OFFSET_FILE.read_text()).get("offset", 0))
        except Exception:
            pass
    return INBOX_FILE.stat().st_size if INBOX_FILE.exists() else 0

def save_offset(pos: int):
    OFFSET_FILE.parent.mkdir(parents=True, exist_ok=True)
    OFFSET_FILE.write_text(json.dumps({"offset": pos}))

def get_bot_token(bot_name: str) -> str:
    env_p = BOTS_DIR / bot_name / ".env"
    if env_p.exists():
        for line in env_p.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("BOT_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    svc_p = Path(f"/etc/systemd/system/ccil-{bot_name}.service")
    if svc_p.exists():
        for line in svc_p.read_text(encoding="utf-8").splitlines():
            if "BOT_TOKEN=" in line:
                return line.split("BOT_TOKEN=", 1)[1].strip().strip('"').strip("'")
    return ""

def tg_send(bot_name: str, chat_id: int, text: str):
    token = get_bot_token(bot_name)
    if not token or not chat_id:
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for chunk in [text[i:i+3900] for i in range(0, len(text), 3900)] or ["(خروجی خالی)"]:
        payload = json.dumps({"chat_id": chat_id, "text": chunk}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(req, timeout=20).read()
        except Exception as e:
            print(f"[TG ERR] {bot_name}: {e}", flush=True)

def uac_audit(actor: str, target: str):
    try:
        payload = json.dumps({"actor": actor, "channel": "queue_worker", "perm": "read", "target": target}).encode("utf-8")
        req = urllib.request.Request("http://127.0.77.1:7010/uac/check", data=payload, headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:
        pass

def list_available_tools() -> str:
    items = []
    if AGENTS_ROOT.exists():
        for ui_file in AGENTS_ROOT.glob("*/*/UI.json"):
            ag = f"{ui_file.parent.parent.name}/{ui_file.parent.name}"
            try:
                data = json.loads(ui_file.read_text(encoding="utf-8"))
                for cmd, spec in data.get("commands", {}).items():
                    items.append(f"- {ag} :: {cmd} ({spec.get('desc', '')})")
            except Exception:
                pass
    return "\n".join(items[:40])

def call_instance(inst_name: str, source_tag: str, user_text: str) -> str:
    cfg_path = INST_DIR / inst_name / "config.json"
    id_path = INST_DIR / inst_name / "workspace" / "IDENTITY.md"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    identity = id_path.read_text(encoding="utf-8") if id_path.exists() else inst_name

    prov = cfg["models"]["providers"]["9R"]
    raw_m = cfg["agents"]["defaults"]["model"]["primary"]
    model = raw_m.split("/", 1)[1] if "/" in raw_m else raw_m
    model = "gemini-2.5-flash"
    tools_desc = list_available_tools()

    sys_prompt = (
        f"{identity}\n"
        f"مسیر درخواست فعلی: {source_tag}\n"
        "تو یک هسته اجرایی CCIL روی سرور mere-cat هستی. پاسخ را کوتاه، دقیق، عملیاتی و به زبان فارسی بده.\n"
        "اگر کاربر درخواست اجرای ابزار مشخصی از لیست زیر را دارد، در خط اول پاسخ دقیقاً بنویس:\n"
        "CALL_TOOL: <dept/agent> | <cmd_name> | <arg>\n"
        "در غیر این صورت مستقیماً تحلیل یا پاسخ اجرایی را بنویس.\n\n"
        f"ابزارهای ثبت‌شده:\n{tools_desc}"
    )

    body = {
        "model": model,
        "stream": False,
        "temperature": 0.4,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_text},
        ],
    }
    req = urllib.request.Request(
        f"{prov['base_url']}/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {prov['api_key']}"},
        method="POST",
    )
    res = _post_llm(req)
    if "error" in res:
        raise RuntimeError(str(res["error"]))
    choice = (res.get("choices") or [{}])[0]
    msg_obj = choice.get("message") or choice.get("delta") or {}
    reply = (msg_obj.get("content") or res.get("_assembled_text") or "").strip()
    if not reply:
        raise RuntimeError(f"پاسخ خالی از مدل: {str(res)[:160]}")

    if reply.startswith("CALL_TOOL:"):
        parts = [p.strip() for p in reply.split("\n", 1)[0].replace("CALL_TOOL:", "").split("|")]
        if len(parts) >= 2:
            ag, cmd = parts[0], parts[1]
            arg = parts[2] if len(parts) > 2 else ""
            ui_file = AGENTS_ROOT / ag / "UI.json"
            if ui_file.exists():
                ui = json.loads(ui_file.read_text(encoding="utf-8"))
                if cmd in ui.get("commands", {}):
                    cmd_spec = ui["commands"][cmd]
                    raw_tool = cmd_spec.get("tool", cmd) if isinstance(cmd_spec, dict) else str(cmd_spec)
                    tool_name = raw_tool.removeprefix("cmd_")
                    clean_arg = "" if str(arg).startswith("/") else str(arg or "")
                    tool_out = run_agent_tool(ag, tool_name, clean_arg)
                    return f"⚙️ [{inst_name} -> {ag}/{cmd}]\n{tool_out}"
    return f"🤖 [{inst_name}]\n{reply}"


def _post_llm(req):
    for attempt in range(3):
        try:
            raw_body = urllib.request.urlopen(req, timeout=60).read().decode("utf-8").strip()
            if raw_body.startswith("{"):
                return json.loads(raw_body)
            chunks = []
            last_obj = {}
            for l in raw_body.splitlines():
                l = l.strip()
                if not l or l == "data: [DONE]":
                    continue
                if l.startswith("data: "):
                    l = l[6:].strip()
                try:
                    obj = json.loads(l)
                    last_obj = obj
                    ch0 = (obj.get("choices") or [{}])[0]
                    part = (ch0.get("delta") or {}).get("content") or (ch0.get("message") or {}).get("content") or ""
                    if part:
                        chunks.append(part)
                except Exception:
                    pass
            last_obj["_assembled_text"] = "".join(chunks)
            return last_obj
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(1.5)

def main():
    print("🚀 ccil-queue-worker started.", flush=True)
    pos = load_offset()
    while True:
        try:
            if not INBOX_FILE.exists():
                time.sleep(1)
                continue
            size = INBOX_FILE.stat().st_size
            if size < pos:
                pos = 0
            if size > pos:
                with INBOX_FILE.open("rb") as f:
                    f.seek(pos)
                    chunk = f.read()
                    pos = f.tell()
                save_offset(pos)
                for raw_line in chunk.decode("utf-8", errors="ignore").splitlines():
                    raw_line = raw_line.strip()
                    if not raw_line:
                        continue
                    rec = json.loads(raw_line)
                    src = rec.get("source", "")
                    bot_name = src.split(":", 1)[0] if ":" in src else ""
                    if bot_name not in ROUTE_MAP:
                        continue
                    inst, dir_name = ROUTE_MAP[bot_name]
                    msg = rec.get("update", {}).get("message", {})
                    chat_id = msg.get("chat", {}).get("id")
                    txt = msg.get("text", "")
                    txt = re.sub(r"^\[[^\]]+\]\s*(\[[^\]]+\]\s*)?", "", txt).strip()
                    if not txt or not chat_id:
                        continue
                    uac_audit(inst, src)
                    t0 = time.time()
                    try:
                        ans = call_instance(inst, src, txt)
                    except Exception as e:
                        ans = f"⚠️ خطا در پردازش توسط {inst}: {e}"
                    dt = round(time.time() - t0, 1)
                    record_response_latency(dt)
                    cyc = get_current_cycle_info()
                    ses = get_or_create_session(bot_name, txt, teams=[inst])
                    append_message(ses["session_id"], inst, ans, extra_team=inst)
                    ans_with_cycle = f"{ans}\n\n⏱ <i>سیکل #{cyc['cycle']}/56 | ساعت {cyc['now_str']} ({dt}s) | نشست <code>/s-{ses['session_id']}</code></i>"
                    tg_send(dir_name, chat_id, ans_with_cycle)

                    # ارسال یک‌باره کارت اطلاع‌رسانی بین‌باتی به تیم مقابل در نشست‌های مشترک
                    handoff_flag = Path(f"/srv/ccil/workplace/tmp/handoff_{ses['session_id']}.done")
                    teams_now = set(ses.get("teams") or [])
                    if ("muss" in teams_now or bot_name == "codr-bot") and inst in ("forge", "prism", "intel") and not handoff_flag.exists():
                        peer_bot = "crawlr-bot" if dir_name == "codr-bot" else "codr-bot"
                        peer_team = "nuls" if peer_bot == "crawlr-bot" else "muss"
                        card_txt = build_cross_bot_handoff_card(ses["session_id"], peer_team)
                        if card_txt:
                            tg_send(peer_bot, chat_id, card_txt)
                            handoff_flag.write_text("1", encoding="utf-8")
        except Exception as e:
            print(f"[WORKER LOOP ERR] {e}", flush=True)
        time.sleep(1)

if __name__ == "__main__":
    main()
