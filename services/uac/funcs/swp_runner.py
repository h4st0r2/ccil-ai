from .swp_gate import ask_uac_sync

def run_swp_cycle() -> str:
    gate = ask_uac_sync("swp:github_gdrive_sync")
    if not gate.get("allowed"):
        return f"⛔ متوقف شد: {gate.get('reason', 'نیازمند تایید در UAC')}"
    from swp.funcs.tg_card import execute_sync
    txt, _ = execute_sync()
    return txt
