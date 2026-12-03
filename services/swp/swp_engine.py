#!/usr/bin/env python3
import hashlib, json, os, re, shutil, sqlite3, subprocess, sys, time, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

SWP_DIR = Path("/srv/ccil/services/swp")
CFG_FILE = SWP_DIR / "swp_config.json"
STATE_FILE = SWP_DIR / "swp_state.json"
OFFLOAD_INBOX = SWP_DIR / "offload" / "inbox"
TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))
import base64, mimetypes, uuid
RLM = "\u200f"
UAC_ENV = Path("/srv/ccil/services/uac/.env")
UAC_ENV = Path("/srv/ccil/services/uac/.env")
sys.path.insert(0, "/srv/ccil/services/swp")
from vault import vault_manager
def _ensure_yearly_history_repo(cfg: dict) -> dict:
    import sqlite3
    from datetime import datetime, timezone
    from pathlib import Path
    from funcs.swp_accounts import get_account_with_secret, ensure_github_repo
    yr = datetime.now(timezone.utc).year
    yh = cfg.get("repos", {}).get("yearly_history")
    if yh and "repo_template" in yh:
        expected_repo = yh["repo_template"].format(year=yr)
        if expected_repo not in yh.get("remote_url", ""):
            alias = yh.get("account_alias", "gh-hrs3")
            acc, tok = get_account_with_secret(alias)
            user = (acc or {}).get("config", {}).get("username", "h4st0r3").strip()
            if tok:
                ensure_github_repo(user, expected_repo, tok, private=True)
            yh["label"] = f"GitHub #3 Private ({expected_repo}: Dynamic Yearly Archive)"
            yh["local_dir"] = f"/srv/ccil/services/swp/staging/repo-history-{yr}"
            yh["remote_url"] = f"https://github.com/{user}/{expected_repo}.git"
            Path("/srv/ccil/services/swp/swp_config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            swp_db = Path("/srv/ccil/services/swp/compiled/swp.db")
            if swp_db.exists():
                conn = sqlite3.connect(swp_db)
                conn.execute("UPDATE routes SET config_json=? WHERE route_id='yearly_history' AND kind='repo'", (json.dumps(yh, ensure_ascii=False),))
                conn.commit()
                conn.close()
    return cfg


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "dashboard_msg_id": None,
        "last_run": "هنوز اجرا نشده",
        "status": "آماده",
        "repos": {},
        "sent_items": [],
        "pending_items": [],
        "errors": [],
    }

def save_state(st: dict):
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

def copy_tree_clean(src: Path, dst: Path, pattern=None, exclude=None):
    exclude = set(exclude or [])
    if not src.exists():
        return
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name in exclude or item.name.startswith(".") or item.name == "__pycache__":
            continue
        if pattern and not item.match(pattern):
            continue
        t = dst / item.name
        if item.is_dir():
            copy_tree_clean(item, t, exclude=exclude)
        else:
            shutil.copy2(item, t)

def _inject_git_token(remote_url: str, token: str) -> str:
    if not token or not remote_url.startswith("https://"):
        return remote_url
    clean = remote_url.replace("https://", "", 1)
    if "@" in clean:
        clean = clean.split("@", 1)[1]
    return f"https://x-access-token:{token}@{clean}"

def sync_repo(name: str, r_cfg: dict, state: dict):
    repo_dir = Path(r_cfg["local_dir"])
    repo_dir.mkdir(parents=True, exist_ok=True)
    for c in repo_dir.iterdir():
        if c.name == ".git":
            continue
        shutil.rmtree(c) if c.is_dir() else c.unlink()

    for entry in r_cfg.get("sources", []):
        copy_tree_clean(Path(entry["src"]), repo_dir / entry["dst"], entry.get("pattern"), entry.get("exclude"))

    if not (repo_dir / ".git").exists():
        subprocess.run(["git", "init", "-b", r_cfg.get("branch", "main")], cwd=repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "SWP Weaver"], cwd=repo_dir, check=True)
        subprocess.run(["git", "config", "user.email", "swp@ccil.local"], cwd=repo_dir, check=True)

    subprocess.run(["git", "add", "-A"], cwd=repo_dir, check=True)
    changed = bool(subprocess.run(["git", "status", "--porcelain"], cwd=repo_dir, capture_output=True, text=True).stdout.strip())
    if changed:
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        subprocess.run(["git", "commit", "-m", f"swp({name}): snapshot {ts}"], cwd=repo_dir, check=True, capture_output=True)

    remote = r_cfg.get("remote_url", "").strip()
    if not remote:
        state["repos"][name] = "📦 اسنپ‌شات محلی آماده (لینک ریپو تنظیم نشده)"
        return

    tok = vault_manager.get_secret(r_cfg.get("vault_token_key", ""))
    auth_url = _inject_git_token(remote, tok)
    remotes = subprocess.run(["git", "remote"], cwd=repo_dir, capture_output=True, text=True).stdout.split()
    if "origin" not in remotes:
        subprocess.run(["git", "remote", "add", "origin", auth_url], cwd=repo_dir, check=True)
    else:
        subprocess.run(["git", "remote", "set-url", "origin", auth_url], cwd=repo_dir, check=True)

    push = subprocess.run(["git", "push", "-u", "origin", r_cfg.get("branch", "main")], cwd=repo_dir, capture_output=True, text=True)
    if push.returncode == 0:
        state["repos"][name] = "✅ سینک کامل با GitHub"
        if changed:
            state["sent_items"].insert(0, f"GitHub/{name} ({datetime.now(timezone.utc).strftime('%H:%M')})")
    else:
        err_msg = (push.stderr or "Push failed").strip().splitlines()[-1]
        state["repos"][name] = "⚠️ خطا در پوش گیت‌هاب"
        state["errors"].insert(0, f"Git/{name}: {err_msg[:120]}")

def get_gdrive_token(sa_json_str: str) -> str:
    sa = json.loads(sa_json_str)
    now = int(time.time())
    header = base64.urlsafe_b64encode(json.dumps({"alg": "RS256", "typ": "JWT"}).encode()).rstrip(b"=")
    claim = base64.urlsafe_b64encode(json.dumps({
        "iss": sa["client_email"],
        "scope": "https://www.googleapis.com/auth/drive.file",
        "aud": "https://oauth2.googleapis.com/token",
        "iat": now,
        "exp": now + 3600,
    }).encode()).rstrip(b"=")
    unsigned = header + b"." + claim
    key_tmp = Path("/tmp/.swp_sa_tmp.pem")
    key_tmp.write_text(sa["private_key"], encoding="utf-8")
    key_tmp.chmod(0o600)
    try:
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key_tmp)], input=unsigned, capture_output=True, check=True).stdout
    finally:
        if key_tmp.exists():
            key_tmp.unlink()
    jwt_tok = unsigned + b"." + base64.urlsafe_b64encode(sig).rstrip(b"=")
    data = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt_tok.decode()}).encode()
    resp = json.loads(urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/token", data=data, method="POST"), timeout=15).read().decode())
    return resp["access_token"]

def upload_gdrive_file(file_path: Path, folder_id: str, token: str) -> bool:
    meta = {"name": file_path.name}
    if folder_id:
        meta["parents"] = [folder_id]
    boundary = "swp_b_" + uuid.uuid4().hex
    mime = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    body = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
        f"--{boundary}\r\nContent-Type: {mime}\r\n\r\n"
    ).encode("utf-8") + file_path.read_bytes() + f"\r\n--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart",
        data=body,
        headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/related; boundary={boundary}"},
        method="POST",
    )
    resp = json.loads(urllib.request.urlopen(req, timeout=60).read().decode())
    return bool(resp.get("id"))

def process_drives(d_cfg: dict, state: dict):
    hot = d_cfg.get("hot_offload", {})
    now = time.time()
    min_age = hot.get("min_age_minutes", 30) * 60
    sa_raw = vault_manager.get_secret(hot.get("vault_sa_key", ""))
    folder_id = hot.get("folder_id", "").strip()
    token = None

    if sa_raw and folder_id:
        try:
            token = get_gdrive_token(sa_raw)
        except Exception as e:
            state["errors"].insert(0, f"GDrive Auth: {str(e)[:100]}")

    pending = []
    for w_dir in hot.get("watch_dirs", []):
        p = Path(w_dir)
        if not p.exists():
            continue
        for f in p.rglob("*"):
            if not f.is_file() or f.name.startswith(".") or f.name.endswith(".meta.json"):
                continue
            if (now - f.stat().st_mtime) < min_age:
                pending.append(f"{f.name} (در انتظار رسیدن به ۳۰ دقیقه)")
                continue
            if not token:
                pending.append(f"{f.name} (منتظر تنظیم folder_id درایو)")
                continue
            try:
                if upload_gdrive_file(f, folder_id, token):
                    state["sent_items"].insert(0, f"GDrive/{f.name}")
                    if hot.get("delete_after_upload", True):
                        f.unlink()
            except Exception as e:
                state["errors"].insert(0, f"Upload {f.name}: {str(e)[:100]}")
                pending.append(f"{f.name} (خطا در آپلود)")
    state["pending_items"] = pending[:15]

def render_card(view: str = "main", state: dict = None) -> tuple[str, dict]:
    st = state or load_state()
    header = f"{RLM}🕸️ <b>[SWP · انتقال و خزانه]</b>"
    kb = {
        "inline_keyboard": [
            [
                {"text": "📊 وضعیت کلی", "callback_data": "swp:view:main"},
                {"text": "▶️ اجرای الان", "callback_data": "swp:run_now"},
            ],
            [
                {"text": f"⚠️ خطاها ({len(st.get('errors', []))})", "callback_data": "swp:view:errors"},
                {"text": "🔐 خزانه (Vault)", "callback_data": "swp:view:vault"},
                {"text": "🗺️ مسیرها", "callback_data": "swp:view:routes"},
            ],
        ]
    }

    if view == "errors":
        errs = st.get("errors", [])[:8]
        body = "\n".join(f"• <code>{e}</code>" for e in errs) if errs else "✅ هیچ خطایی ثبت نشده است."
        text = f"{header}\n\n<b>لیست خطاهای اخیر SWP:</b>\n{body}"
    elif view == "vault":
        items = vault_manager.list_metadata()
        lines = [f"• 🔐 <code>{i['name']}</code> [{i['category']}]" for i in items]
        body = "\n".join(lines) if lines else "خزانه خالی است."
        text = f"{header}\n\n<b>کلیدهای قفل‌شده در Vault (AES-256):</b>\n{body}\n\n<i>مقادیر واقعی هرگز در پیام یا گیت نمایش داده نمی‌شوند.</i>"
    elif view == "routes":
        cfg = json.loads(CFG_FILE.read_text(encoding="utf-8"))
        r1 = "✅ متصل" if cfg["repos"]["infra"]["remote_url"] else "⏳ بدون URL"
        r2 = "✅ متصل" if cfg["repos"]["assets"]["remote_url"] else "⏳ بدون URL"
        d1 = "✅ متصل" if cfg["drives"]["hot_offload"]["folder_id"] else "⏳ بدون Folder ID"
        d2 = "✅ متصل" if cfg["drives"]["cold_archive"]["folder_id"] else "⏳ بدون Folder ID"
        text = (
            f"{header}\n\n<b>وضعیت ۴ کانال خروجی SWP:</b>\n"
            f"• GitHub #1 (زیرساخت): {r1}\n"
            f"• GitHub #2 (دارایی‌ها): {r2}\n"
            f"• GDrive #1 (تخلیه روزمره): {d1}\n"
            f"• GDrive #2 (آرشیو سرد): {d2}"
        )
    else:
        repos_txt = "\n".join(f"• <b>{k}:</b> {v}" for k, v in st.get("repos", {}).items()) or "• در انتظار اولین اجرا"
        sent_txt = ", ".join(st.get("sent_items", [])[:4]) or "موردی ارسال نشده"
        pend_cnt = len(st.get("pending_items", []))
        err_cnt = len(st.get("errors", []))
        text = (
            f"{header}\n"
            f"🕒 <b>آخرین اجرا:</b> <code>{st.get('last_run')}</code>\n\n"
            f"<b>وضعیت ریپازیتوری‌ها:</b>\n{repos_txt}\n\n"
            f"📤 <b>آخرین ارسال‌ها:</b> {sent_txt}\n"
            f"⏳ <b>در صف تخلیه:</b> <code>{pend_cnt}</code> فایل | ⚠️ <b>خطاها:</b> <code>{err_cnt}</code>"
        )
    return text, kb

def update_telegram_dashboard(view: str = "main", force_new: bool = False):
    if not UAC_ENV.exists():
        return
    env = dict(l.strip().split("=", 1) for l in UAC_ENV.read_text().splitlines() if "=" in l)
    bot_tok = env.get("UAC_BOT_TOKEN", "")
    chat_id = env.get("ADMIN_TELEGRAM_ID", "")
    if not bot_tok or not chat_id:
        return

    st = load_state()
    text, kb = render_card(view, st)
    msg_id = None if force_new else st.get("dashboard_msg_id")

    def call_tg(method, payload):
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{bot_tok}/{method}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as r:
            return json.loads(r.read().decode("utf-8"))

    if msg_id:
        try:
            call_tg("editMessageText", {"chat_id": chat_id, "message_id": msg_id, "text": text, "parse_mode": "HTML", "reply_markup": kb})
            return
        except Exception:
            pass

    res = call_tg("sendMessage", {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "reply_markup": kb})
    new_id = (res.get("result") or {}).get("message_id")
    if new_id:
        st["dashboard_msg_id"] = new_id
        save_state(st)

def run_cycle(notify_tg: bool = True):
    cfg = json.loads(CFG_FILE.read_text(encoding="utf-8"))
    st = load_state()
    st["status"] = "در حال اجرا..."
    for r_name, r_cfg in cfg.get("repos", {}).items():
        sync_repo(r_name, r_cfg, st)
    process_drives(cfg.get("drives", {}), st)
    st["sent_items"] = st["sent_items"][:20]
    st["errors"] = st["errors"][:20]
    st["last_run"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    st["status"] = "تکمیل شد"
    save_state(st)
    if notify_tg:
        update_telegram_dashboard("main", force_new=False)
    print(json.dumps(st, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "card":
        update_telegram_dashboard("main", force_new=True)
    else:
        run_cycle(notify_tg=True)
