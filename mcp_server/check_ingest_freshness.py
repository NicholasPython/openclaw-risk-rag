from pathlib import Path
import hashlib
import lancedb

kb = Path(r"C:\RiskRAG\knowledge_base")
telecom = Path(r"C:\RiskRAG\knowledge_base_telecom")
db = lancedb.connect(r"C:\RiskRAG\db_storage")

def h(p):
    raw = p.read_text(encoding="utf-8-sig")
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

reg = db.open_table("regulations")
reg_hashes = {r["source_file"]: r["content_hash"] for r in reg.search().select(["source_file", "content_hash"]).limit(10000).to_list()}
reg_files = [(p, f"knowledge_base/{p.name}") for p in kb.glob("*.md") if not p.name.startswith("EV-")]
reg_files += [(p, f"knowledge_base_telecom/{p.name}") for p in telecom.glob("*.md")]
reg_stale = [rel for p, rel in reg_files if reg_hashes.get(rel) != h(p)]
print("REGULATIONS_STALE", reg_stale)

ev = db.open_table("evidence")
ev_hashes = {r["source_file"]: r["content_hash"] for r in ev.search().select(["source_file", "content_hash"]).limit(10000).to_list()}
ev_files = [(p, f"knowledge_base/{p.name}") for p in kb.glob("EV-*.md")]
ev_stale = [rel for p, rel in ev_files if ev_hashes.get(rel) != h(p)]
print("EVIDENCE_STALE", ev_stale)
print("SUMMARY", {"regulations_files": len(reg_files), "regulations_stale": len(reg_stale), "evidence_ev_files": len(ev_files), "evidence_stale": len(ev_stale)})
