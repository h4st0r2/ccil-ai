import sys
sys.path.insert(0, "/srv/ccil/services/swp/funcs")
from swp_ledger import register_file

def execute(params: dict) -> dict:
    fpath = str(params.get("path") or params.get("file_path") or "").strip()
    agent = str(params.get("agent", "ops/swp")).strip()
    policy = str(params.get("policy", "keep")).strip()
    note = str(params.get("note", "")).strip()
    res = register_file(agent, fpath, policy=policy, note=note)
    res["_learned_tip"] = "ثبت بلافاصله فایل در swp_ledger از انباشت فایل‌های بی‌صاحب روی دیسک جلوگیری می‌کند."
    return res
