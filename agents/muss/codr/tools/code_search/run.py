from pathlib import Path

def execute(params: dict) -> dict:
    root = Path(params.get("path", "/srv/ccil/agents"))
    q = str(params.get("query", "")).strip()
    hits = []
    if q and root.exists():
        for f in root.rglob("*.py"):
            if "__pycache__" in f.parts: continue
            txt = f.read_text(encoding="utf-8", errors="ignore")
            if q in txt:
                hits.append(str(f))
    return {"query": q, "matches": hits[:20], "_learned_tip": "فیلتر روی پسوند .py سرعت جستجوی کد را چند برابر می‌کند."}
