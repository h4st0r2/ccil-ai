import sys
sys.path.insert(0, "/srv/ccil/services/swp/funcs")
from swp_accounts import add_or_update_account

def execute(params: dict) -> dict:
    alias = str(params.get("alias", "gh_main")).strip()
    provider = str(params.get("provider", "github")).strip().lower()
    token = str(params.get("token") or params.get("secret_token") or "").strip()
    cfg = {}
    if provider == "github":
        cfg["username"] = str(params.get("username", "")).strip()
        cfg["default_repo"] = str(params.get("default_repo", "ccil-sync")).strip()
        cfg["branch"] = str(params.get("branch", "main")).strip() or "main"
    elif provider == "gdrive":
        cfg["folder_id"] = str(params.get("folder_id", "")).strip()
        cfg["auth_type"] = str(params.get("auth_type", "service_account")).strip()
    else:
        cfg["endpoint"] = str(params.get("endpoint", "")).strip()
    res = add_or_update_account(alias, provider, cfg, secret_token=token)
    res["_learned_tip"] = "با ثبت username و توکن دارای دسترسی repo، سیستم هر مخزن موردنیاز را به‌صورت خودکار و خصوصی می‌سازد."
    return res
