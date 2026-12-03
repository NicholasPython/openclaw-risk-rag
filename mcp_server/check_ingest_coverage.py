from pathlib import Path
import lancedb

kb = Path(r"C:\RiskRAG\knowledge_base")
telecom = Path(r"C:\RiskRAG\knowledge_base_telecom")
db = lancedb.connect(r"C:\RiskRAG\db_storage")

reg = db.open_table("regulations")
reg_sources = {r["source_file"] for r in reg.search().select(["source_file"]).limit(10000).to_list()}
expected_reg = {f"knowledge_base/{p.name}" for p in kb.glob("*.md") if not p.name.startswith("EV-")}
expected_reg |= {f"knowledge_base_telecom/{p.name}" for p in telecom.glob("*.md")}
print("regulations rows", reg.count_rows(), "expected files", len(expected_reg), "distinct sources", len(reg_sources))
print("MISSING_IN_REGULATIONS", sorted(expected_reg - reg_sources))
print("EXTRA_IN_REGULATIONS", sorted(reg_sources - expected_reg)[:20])

ev = db.open_table("evidence")
ev_sources = {r["source_file"] for r in ev.search().select(["source_file"]).limit(10000).to_list()}
expected_ev = {f"knowledge_base/{p.name}" for p in kb.glob("EV-*.md")}
print("evidence rows", ev.count_rows(), "expected EV files", len(expected_ev), "EV sources", len([s for s in ev_sources if s.startswith('knowledge_base/EV-')]))
print("MISSING_IN_EVIDENCE", sorted(expected_ev - ev_sources))

legacy = db.open_table("risk_standards")
print("legacy risk_standards rows", legacy.count_rows())
print("legacy sample sources", [r.get("source_file") for r in legacy.search().select(["source_file"]).limit(5).to_list()])
