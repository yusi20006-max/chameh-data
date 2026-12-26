#!/usr/bin/env python3
"""Strict integrity and structural verification for Chameh bundles."""
import gzip,hashlib,json,sys
from pathlib import Path
dist=Path(sys.argv[1]); manifest=json.loads((dist/"manifest.json").read_text(encoding="utf-8"))
assert manifest.get("schemaVersion")==1 and manifest.get("format")=="chameh-ndjson-gz-1"
assert manifest.get("license")=="CC BY-NC-SA 4.0" and manifest.get("poets")
seen_files=set()
for e in manifest["poets"]:
    name=e["file"]
    assert name not in seen_files and Path(name).name==name and name.endswith(".ndjson.gz")
    seen_files.add(name); p=dist/name; raw=p.read_bytes()
    assert len(raw)==e["bytes"] and hashlib.sha256(raw).hexdigest()==e["sha256"],f"{name}: sha256/bytes mismatch"
    decoded=gzip.decompress(raw).decode("utf-8")
    meta=None; cats={}; poems=set(); verses=0; count=0
    for line in decoded.splitlines():
        if not line.strip(): continue
        o=json.loads(line); typ=o.get("type")
        if typ=="meta":
            assert meta is None and o["ganjoorId"]==e["ganjoorId"] and o["name"] and o["slug"]; meta=o
        elif typ=="collection":
            assert o["catId"]>0 and o["title"] and o["slug"] and o["catId"] not in cats
            cats[o["catId"]]=set()
        elif typ=="poem":
            assert o["catId"] in cats and o["poemId"]>0 and o["poemId"] not in poems
            poems.add(o["poemId"]); assert o["title"] and o["slug"] and o["verses"]
            for i,v in enumerate(o["verses"]):
                assert v["p"]==i and v["t"].strip()
                assert ("h1" in v)==("h2" in v)
            assert o["excerpt"]==o["verses"][0]["t"]
            count+=1; verses+=len(o["verses"])
        else: raise AssertionError(f"unknown record type: {typ}")
    assert meta and (len(cats),count,verses)==(e["collections"],e["poems"],e["verses"]),name
    print(f"OK {e['slug']}: {len(cats)} collections, {count} poems, {verses} verses, SHA256 verified")
