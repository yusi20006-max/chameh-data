#!/usr/bin/env python3
"""Inventory poem SourceName values without publishing poem content."""
import collections,json,sys
from pathlib import Path
root=Path(sys.argv[1]); poets=json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))["poets"]
counts=collections.Counter(); missing=0
for slug in poets:
    base=root/"poets"/slug
    for p in base.rglob("*.json"):
        if p.name in ("poet.json","_cat.json"): continue
        obj=json.loads(p.read_text(encoding="utf-8"))
        if "Verses" not in obj: continue
        source=(obj.get("SourceName") or "").strip()
        if not source: missing+=1
        else: counts[source]+=1
report={"poets":poets,"sourceNameCounts":dict(sorted(counts.items())),"missingSourceName":missing,
 "reviewRequired":"Compare every source against literary-sources.json and confirm underlying text rights before adding any source to source_policy.json."}
Path("source-audit-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(json.dumps(report,ensure_ascii=False,indent=2))
