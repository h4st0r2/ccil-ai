import json, sqlite3

DB = "/srv/ccil/services/dav/compiled/dav.db"

def get_advice(risk: str, target: str, battery_ok: bool) -> dict:
    conn = sqlite3.connect(DB)
    row = conn.execute("SELECT questions_json, mitigation FROM profiles WHERE risk=?", (risk.upper(),)).fetchone()
    conn.close()
    if not row:
        return {"questions": ["Confirm scope?"], "mitigation": "Proceed with audit log."}
    qs = json.loads(row[0])
    mit = row[1]
    if not battery_ok:
        mit = "Battery budget exceeded; defer task or downgrade model. " + mit
    return {"questions": qs, "mitigation": mit}
