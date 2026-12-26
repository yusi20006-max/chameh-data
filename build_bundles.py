#!/usr/bin/env python3
"""Build deterministic Chameh NDJSON/GZIP bundles from a pinned ganjoor-data checkout."""
from __future__ import annotations
import argparse, gzip, hashlib, json, os, re, sys
from collections import deque
from pathlib import Path

FORMAT="chameh-ndjson-gz-1"
SAFE_SLUG=re.compile(r"^[A-Za-z0-9._-]+$")

def read_json(path):
    with path.open(encoding="utf-8") as f: return json.load(f)

def safe_data_path(root: Path, full_url: str, suffix: str) -> Path:
    if not isinstance(full_url,str) or not full_url.startswith("/") or full_url.startswith("//"):
        raise ValueError(f"invalid FullUrl: {full_url!r}")
    parts=full_url.strip("/").split("/")
    if not parts or any(p in ("",".","..") or not SAFE_SLUG.fullmatch(p) for p in parts):
        raise ValueError(f"unsafe FullUrl: {full_url!r}")
    base=(root/"poets").resolve()
    target=(base.joinpath(*parts[:-1],parts[-1]+suffix) if suffix==".json"
            else base.joinpath(*parts,"_cat.json")).resolve()
    if base not in target.parents: raise ValueError(f"path escapes poets directory: {full_url}")
    return target

def slug_from_url(url, fallback):
    if not isinstance(url,str) or not url.strip("/"): return fallback
    slug=url.strip("/").split("/")[-1]
    if not SAFE_SLUG.fullmatch(slug): raise ValueError(f"unsafe slug: {slug}")
    return slug

def positive_id(value, field):
    if isinstance(value,bool) or not isinstance(value,int) or value<=0:
        raise ValueError(f"invalid {field}: {value!r}")
    return value

def map_verses(raw):
    rows=[]
    for i,v in enumerate(raw or []):
        text=v.get("Text")
        if not isinstance(text,str) or not text.strip(): continue
        order=v.get("VOrder",i)
        if not isinstance(order,int) or order<0: raise ValueError("invalid VOrder")
        rows.append((order,v.get("Position") or "Single",v.get("CoupletIndex"),text.strip()))
    rows.sort(key=lambda x:x[0])
    out=[]; i=0
    while i<len(rows):
        a=rows[i]; b=rows[i+1] if i+1<len(rows) else None
        same=(a[2] is None and b and b[2] is None) or (b and a[2] is not None and a[2]==b[2])
        pair=b is not None and same and ((a[1],b[1]) in (("Right","Left"),("CenteredVerse1","CenteredVerse2")))
        if pair:
            out.append({"p":len(out),"t":a[3]+" / "+b[3],"h1":a[3],"h2":b[3]}); i+=2
        else:
            out.append({"p":len(out),"t":a[3]}); i+=1
    return out

def collect_poems(root:Path, category_url:str):
    q=deque([category_url]); seen=set(); ids=set(); result=[]
    while q:
        url=q.popleft()
        if url in seen: continue
        seen.add(url); cat=read_json(safe_data_path(root,url,"_cat"))
        for item in cat.get("Poems") or []:
            pid=positive_id(item.get("Id"),"poem id")
            if pid not in ids: ids.add(pid); result.append(item)
        for child in cat.get("ChildCats") or []:
            if child.get("FullUrl"): q.append(child["FullUrl"])
    return result

def build_one(data:Path, poet_slug:str, out:Path, approved_sources:set[str]):
    root=data.resolve(); poet_dir=(root/"poets"/poet_slug).resolve()
    if root/"poets" not in poet_dir.parents: raise ValueError("poet path escaped data root")
    poet=read_json(poet_dir/"poet.json"); pid=positive_id(poet.get("Id"),"poet id")
    root_url=poet.get("FullUrl"); root_cat=read_json(safe_data_path(root,root_url,"_cat"))
    name=(poet.get("Nickname") or poet.get("Name") or "").strip()
    if not name: raise ValueError(f"{poet_slug}: poet name missing")
    lines=[{"type":"meta","ganjoorId":pid,"name":name,"slug":slug_from_url(root_url,poet_slug),
      "description":(poet.get("Description") or "").strip(),
      "birthYear":poet.get("BirthYearInLHijri") if isinstance(poet.get("BirthYearInLHijri"),int) else -1,
      "deathYear":poet.get("DeathYearInLHijri") if isinstance(poet.get("DeathYearInLHijri"),int) else -1,
      "imageUrl":poet.get("ImageUrl","") if str(poet.get("ImageUrl","")).startswith("https://") else "",
      "sortOrder":poet.get("PinOrder") if isinstance(poet.get("PinOrder"),int) and poet["PinOrder"]>0 else 0}]
    counts={"collections":0,"poems":0,"verses":0,"skippedPoems":0}; used=set()
    def emit(cat_id,title,url,description,items,sort):
        records=[]
        for summary in items:
            poem_id=positive_id(summary.get("Id"),"poem id")
            if poem_id in used: continue
            poem=read_json(safe_data_path(root,summary.get("FullUrl"),".json"))
            source=(poem.get("SourceName") or "").strip()
            if source not in approved_sources:
                raise ValueError(f"{poet_slug}: unapproved SourceName {source!r} in poem {poem_id}; review source rights and update source_policy.json")
            if poem.get("Id")!=poem_id: raise ValueError(f"poem id mismatch at {summary.get('FullUrl')}")
            verses=map_verses(poem.get("Verses"))
            if not verses: counts["skippedPoems"]+=1; continue
            used.add(poem_id)
            records.append({"type":"poem","catId":cat_id,"poemId":poem_id,
              "title":(poem.get("Title") or summary.get("Title") or "").strip(),
              "slug":slug_from_url(poem.get("FullUrl"),f"ganjoor-poem-{poem_id}"),
              "excerpt":verses[0]["t"],"verses":verses})
        if records:
            lines.append({"type":"collection","catId":cat_id,"title":title,"slug":slug_from_url(url,f"ganjoor-cat-{cat_id}"),
              "description":(description or "").strip(),"sortOrder":sort})
            lines.extend(records); counts["collections"]+=1; counts["poems"]+=len(records)
            counts["verses"]+=sum(len(x["verses"]) for x in records)
    order=0
    for child in root_cat.get("ChildCats") or []:
        cid=positive_id(child.get("Id"),"category id")
        cat=read_json(safe_data_path(root,child.get("FullUrl"),"_cat"))
        emit(cid,(child.get("Title") or "").strip(),child.get("FullUrl"),cat.get("Description"),
          collect_poems(root,child["FullUrl"]),order); order+=1
    direct=root_cat.get("Poems") or []
    if direct: emit(positive_id(root_cat.get("Id"),"root category id"),root_cat.get("Title") or "مجموعهٔ اشعار",
                    root_url,root_cat.get("Description"),direct,order)
    if not counts["poems"]: raise ValueError(f"{poet_slug}: no eligible poems")
    filename=slug_from_url(root_url,poet_slug)+".ndjson.gz"
    raw=("\n".join(json.dumps(x,ensure_ascii=False,separators=(",",":")) for x in lines)+"\n").encode()
    path=out/filename
    with path.open("wb") as f:
        with gzip.GzipFile(fileobj=f,mode="wb",mtime=0,compresslevel=9) as gz: gz.write(raw)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    return {"slug":slug_from_url(root_url,poet_slug),"ganjoorId":pid,"name":name,"file":filename,
      "bytes":path.stat().st_size,"uncompressedBytes":len(raw),"sha256":digest,**counts}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--data",required=True); ap.add_argument("--poets",default="poets.json")
    ap.add_argument("--policy",default="source_policy.json"); ap.add_argument("--out",required=True)
    ap.add_argument("--upstream-commit",required=True)
    a=ap.parse_args(); data=Path(a.data); out=Path(a.out); out.mkdir(parents=True,exist_ok=True)
    policy=read_json(Path(a.policy)); approved=set(policy.get("approvedSourceNames",[]))
    if not approved: raise SystemExit("source_policy.json has no reviewed approvedSourceNames; refusing to publish")
    poets=read_json(Path(a.poets))["poets"]
    if not poets or len(poets)!=len(set(poets)): raise SystemExit("poets allowlist is empty or contains duplicates")
    entries=[build_one(data,s,out,approved) for s in poets]
    manifest={"schemaVersion":1,"format":FORMAT,"upstream":"https://github.com/ganjoor/ganjoor-data",
      "upstreamCommit":a.upstream_commit,"license":"CC BY-NC-SA 4.0",
      "attribution":"Ganjoor (گنجور), https://ganjoor.net; https://github.com/ganjoor/ganjoor-data",
      "poets":entries}
    (out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(entries,ensure_ascii=False,indent=2))
if __name__=="__main__": main()
