#!/usr/bin/env python3
"""Inventory poem sources and literary annotation licenses without publishing poem text."""
import collections,json,sys
from pathlib import Path
root=Path(sys.argv[1]); poets=json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))["poets"]
counts=collections.Counter(); source_slugs=collections.Counter(); literary_keys=collections.Counter(); missing=0
for slug in poets:
    base=root/"poets"/slug
    for p in base.rglob("*.json"):
        if p.name in ("poet.json","_cat.json"): continue
        obj=json.loads(p.read_text(encoding="utf-8"))
        if "Verses" not in obj: continue
        source=(obj.get("SourceName") or "").strip()
        if not source: missing+=1
        else: counts[source]+=1
        source_slug=(obj.get("SourceUrlSlug") or "").strip()
        if source_slug: source_slugs[source_slug]+=1
        for tag in obj.get("LiteraryTags") or []:
            key=(tag.get("SourceKey") or "").strip()
            if key: literary_keys[key]+=1
literary_path=root/"literary-sources.json"
literary_sources=json.loads(literary_path.read_text(encoding="utf-8")) if literary_path.exists() else []
literary_catalog={str(x.get("Key","")):{"name":x.get("Name"),"title":x.get("Title"),"license":x.get("License"),"url":x.get("Url")} for x in literary_sources}
report={"poets":poets,"poemSourceNameCounts":dict(sorted(counts.items())),
 "poemSourceUrlSlugCounts":dict(sorted(source_slugs.items())),
 "literaryTagSourceKeyCounts":dict(sorted(literary_keys.items())),
 "literarySourcesCatalog":literary_catalog,"missingSourceName":missing,
 "reviewRequired":"Human review required for each poem source and literary annotation license. SourceName and SourceUrlSlug are not proof of rights. Do not approve unknown or third-party restricted sources."}
Path("source-audit-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(json.dumps(report,ensure_ascii=False,indent=2))
