#!/usr/bin/env python3
"""Build deterministic Chameh NDJSON/GZIP bundles from a pinned ganjoor-data checkout.

Source approval is granular and fail-closed: a poem is included only when
source_policy.json contains an approvedSources entry matching its poet
(poets.json slug), its top-level category slug and its exact SourceName.
Unapproved, empty, duplicate and unreachable poems are excluded and reported
in manifest.json instead of aborting the whole build or vanishing silently.
Poet description, imageUrl and category descriptions are omitted unless a
matching metadataApprovals entry exists.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sys
from collections import Counter, deque
from pathlib import Path

FORMAT = "chameh-ndjson-gz-1"
MANIFEST_SCHEMA_VERSION = 2
POLICY_SCHEMA_VERSION = 2
UPSTREAM = "https://github.com/ganjoor/ganjoor-data"
LICENSE = "CC BY-NC-SA 4.0"
ATTRIBUTION = "Ganjoor (گنجور), https://ganjoor.net; https://github.com/ganjoor/ganjoor-data"
SAFE_SLUG = re.compile(r"^[A-Za-z0-9._-]+$")
COMMIT_SHA = re.compile(r"^[0-9a-f]{40}$")
METADATA_FIELDS = {"description", "imageUrl", "categoryDescription"}


def read_json(path):
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read JSON {path}: {exc}") from exc


def text_or_empty(value):
    return value if isinstance(value, str) else ""


def safe_data_path(root: Path, full_url: str, suffix: str) -> Path:
    if not isinstance(full_url, str) or not full_url.startswith("/") or full_url.startswith("//"):
        raise ValueError(f"invalid FullUrl: {full_url!r}")
    parts = full_url.strip("/").split("/")
    if not parts or any(p in ("", ".", "..") or not SAFE_SLUG.fullmatch(p) for p in parts):
        raise ValueError(f"unsafe FullUrl: {full_url!r}")
    base = (root / "poets").resolve()
    target = (
        base.joinpath(*parts[:-1], parts[-1] + suffix)
        if suffix == ".json"
        else base.joinpath(*parts, "_cat.json")
    ).resolve()
    if base not in target.parents:
        raise ValueError(f"path escapes poets directory: {full_url}")
    return target


def slug_from_url(url, fallback):
    if not isinstance(url, str) or not url.strip("/"):
        return fallback
    slug = url.strip("/").split("/")[-1]
    if not SAFE_SLUG.fullmatch(slug):
        raise ValueError(f"unsafe slug: {slug}")
    return slug


def positive_id(value, field):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"invalid {field}: {value!r}")
    return value


def map_verses(raw):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("Verses must be a list")
    rows = []
    for i, v in enumerate(raw):
        if not isinstance(v, dict):
            raise ValueError("verse record must be an object")
        text = v.get("Text")
        if not isinstance(text, str) or not text.strip():
            continue
        order = v.get("VOrder", i)
        if isinstance(order, bool) or not isinstance(order, int) or order < 0:
            raise ValueError("invalid VOrder")
        couplet = v.get("CoupletIndex")
        if couplet is not None and (isinstance(couplet, bool) or not isinstance(couplet, int)):
            raise ValueError("invalid CoupletIndex")
        rows.append((order, v.get("Position") or "Single", couplet, text.strip()))
    rows.sort(key=lambda x: x[0])
    out = []
    i = 0
    while i < len(rows):
        a = rows[i]
        b = rows[i + 1] if i + 1 < len(rows) else None
        same = (a[2] is None and b and b[2] is None) or (
            b and a[2] is not None and a[2] == b[2]
        )
        pair = (
            b is not None
            and same
            and (a[1], b[1]) in (("Right", "Left"), ("CenteredVerse1", "CenteredVerse2"))
        )
        if pair:
            out.append({"p": len(out), "t": a[3] + " / " + b[3], "h1": a[3], "h2": b[3]})
            i += 2
        else:
            out.append({"p": len(out), "t": a[3]})
            i += 1
    return out


def collect_poems(root: Path, category_url: str):
    q = deque([category_url])
    seen = set()
    ids = set()
    result = []
    while q:
        url = q.popleft()
        if url in seen:
            continue
        seen.add(url)
        cat = read_json(safe_data_path(root, url, "_cat"))
        if not isinstance(cat, dict):
            raise ValueError(f"category {url} is not a JSON object")
        for item in cat.get("Poems") or []:
            if not isinstance(item, dict):
                raise ValueError(f"poem summary in {url} is not a JSON object")
            pid = positive_id(item.get("Id"), "poem id")
            if pid not in ids:
                ids.add(pid)
                result.append(item)
        for child in cat.get("ChildCats") or []:
            if not isinstance(child, dict) or not child.get("FullUrl"):
                raise ValueError(f"child category in {url} has no FullUrl")
            q.append(child["FullUrl"])
    return result


def load_policy(path: Path, poets: list[str]):
    """Return (approved_sources, metadata_approvals) as sets of tuples.

    approved_sources: {(poet_slug, category_slug, source_name)}
    metadata_approvals: {(poet_slug, field)}
    Anything malformed is an error: the gate must fail closed, never guess.
    """
    policy = read_json(path)
    if not isinstance(policy, dict):
        raise ValueError("source policy must be a JSON object")
    if "approvedSourceNames" in policy:
        raise ValueError(
            "legacy global approvedSourceNames is no longer accepted; migrate to "
            "granular approvedSources entries of {poet, category, sourceName}"
        )
    unknown = set(policy) - {"schemaVersion", "approvedSources", "metadataApprovals", "note"}
    if unknown:
        raise ValueError(f"source policy has unknown keys: {sorted(unknown)}")
    if policy.get("schemaVersion") != POLICY_SCHEMA_VERSION:
        raise ValueError(f"source policy schemaVersion must be {POLICY_SCHEMA_VERSION}")

    approved_raw = policy.get("approvedSources")
    if not isinstance(approved_raw, list):
        raise ValueError("approvedSources must be a list")
    approved = set()
    for i, entry in enumerate(approved_raw):
        if not isinstance(entry, dict) or set(entry) != {"poet", "category", "sourceName"}:
            raise ValueError(
                f"approvedSources[{i}] must have exactly poet, category and sourceName"
            )
        poet = text_or_empty(entry["poet"]).strip()
        category = text_or_empty(entry["category"]).strip()
        source = text_or_empty(entry["sourceName"]).strip()
        if not poet or not category or not source:
            raise ValueError(f"approvedSources[{i}] has an empty poet, category or sourceName")
        if poet not in poets:
            raise ValueError(f"approvedSources[{i}]: poet {poet!r} is not in the poets allowlist")
        if not SAFE_SLUG.fullmatch(category):
            raise ValueError(f"approvedSources[{i}]: unsafe category slug {category!r}")
        key = (poet, category, source)
        if key in approved:
            raise ValueError(f"approvedSources[{i}] duplicates an earlier approval: {key}")
        approved.add(key)

    metadata_raw = policy.get("metadataApprovals", [])
    if not isinstance(metadata_raw, list):
        raise ValueError("metadataApprovals must be a list")
    metadata = set()
    for i, entry in enumerate(metadata_raw):
        if not isinstance(entry, dict) or set(entry) != {"poet", "field"}:
            raise ValueError(f"metadataApprovals[{i}] must have exactly poet and field")
        poet = text_or_empty(entry["poet"]).strip()
        field = text_or_empty(entry["field"]).strip()
        if poet not in poets:
            raise ValueError(
                f"metadataApprovals[{i}]: poet {poet!r} is not in the poets allowlist"
            )
        if field not in METADATA_FIELDS:
            raise ValueError(
                f"metadataApprovals[{i}]: field must be one of {sorted(METADATA_FIELDS)}"
            )
        key = (poet, field)
        if key in metadata:
            raise ValueError(f"metadataApprovals[{i}] duplicates an earlier approval: {key}")
        metadata.add(key)
    return approved, metadata


def skipped_record(poem_id, category_slug, reason, source_name, path=None):
    record = {
        "poemId": poem_id,
        "categorySlug": category_slug,
        "reason": reason,
        "sourceName": source_name,
    }
    if path is not None:
        record["path"] = path
    return record


def build_one(data: Path, poet_slug: str, out: Path, approved_sources, metadata_approvals):
    """Build one poet bundle.

    Returns (entry, None) on success or (None, skipped_poet) when the poet has
    no eligible approved poems, so one unapproved poet no longer blocks the
    poets/categories that have documented approval.
    """
    root = data.resolve()
    poet_dir = (root / "poets" / poet_slug).resolve()
    if root / "poets" not in poet_dir.parents:
        raise ValueError("poet path escaped data root")
    poet = read_json(poet_dir / "poet.json")
    if not isinstance(poet, dict):
        raise ValueError(f"{poet_slug}: poet.json is not a JSON object")
    pid = positive_id(poet.get("Id"), "poet id")
    root_url = poet.get("FullUrl")
    root_cat = read_json(safe_data_path(root, root_url, "_cat"))
    if not isinstance(root_cat, dict):
        raise ValueError(f"{poet_slug}: root category is not a JSON object")
    name = (text_or_empty(poet.get("Nickname")) or text_or_empty(poet.get("Name"))).strip()
    if not name:
        raise ValueError(f"{poet_slug}: poet name missing")

    description = (
        text_or_empty(poet.get("Description")).strip()
        if (poet_slug, "description") in metadata_approvals
        else ""
    )
    image_url = text_or_empty(poet.get("ImageUrl")).strip()
    if (poet_slug, "imageUrl") not in metadata_approvals or not image_url.startswith("https://"):
        image_url = ""
    lines = [
        {
            "type": "meta",
            "ganjoorId": pid,
            "name": name,
            "slug": slug_from_url(root_url, poet_slug),
            "description": description,
            "birthYear": poet.get("BirthYearInLHijri")
            if isinstance(poet.get("BirthYearInLHijri"), int)
            and not isinstance(poet.get("BirthYearInLHijri"), bool)
            else -1,
            "deathYear": poet.get("DeathYearInLHijri")
            if isinstance(poet.get("DeathYearInLHijri"), int)
            and not isinstance(poet.get("DeathYearInLHijri"), bool)
            else -1,
            "imageUrl": image_url,
            "sortOrder": poet.get("PinOrder")
            if isinstance(poet.get("PinOrder"), int)
            and not isinstance(poet.get("PinOrder"), bool)
            and poet["PinOrder"] > 0
            else 0,
        }
    ]
    counts = {"collections": 0, "poems": 0, "verses": 0}
    included = set()
    encountered = set()
    skipped = []

    def emit(cat_id, title, url, cat_description, items, sort):
        category_slug = slug_from_url(url, f"ganjoor-cat-{cat_id}")
        records = []
        for summary in items:
            poem_id = positive_id(summary.get("Id"), "poem id")
            encountered.add(poem_id)
            if poem_id in included:
                skipped.append(skipped_record(poem_id, category_slug, "duplicate", None))
                continue
            poem = read_json(safe_data_path(root, summary.get("FullUrl"), ".json"))
            if not isinstance(poem, dict):
                raise ValueError(f"poem {poem_id} is not a JSON object")
            if poem.get("Id") != poem_id:
                raise ValueError(f"poem id mismatch at {summary.get('FullUrl')}")
            source = text_or_empty(poem.get("SourceName")).strip()
            if (poet_slug, category_slug, source) not in approved_sources:
                skipped.append(
                    skipped_record(poem_id, category_slug, "unapproved-source", source)
                )
                continue
            verses = map_verses(poem.get("Verses"))
            if not verses:
                skipped.append(skipped_record(poem_id, category_slug, "no-verses", source))
                continue
            included.add(poem_id)
            records.append(
                {
                    "type": "poem",
                    "catId": cat_id,
                    "poemId": poem_id,
                    "title": (
                        text_or_empty(poem.get("Title"))
                        or text_or_empty(summary.get("Title"))
                    ).strip(),
                    "slug": slug_from_url(poem.get("FullUrl"), f"ganjoor-poem-{poem_id}"),
                    "excerpt": verses[0]["t"],
                    "verses": verses,
                }
            )
        if records:
            lines.append(
                {
                    "type": "collection",
                    "catId": cat_id,
                    "title": title,
                    "slug": category_slug,
                    "description": text_or_empty(cat_description).strip()
                    if (poet_slug, "categoryDescription") in metadata_approvals
                    else "",
                    "sortOrder": sort,
                }
            )
            lines.extend(records)
            counts["collections"] += 1
            counts["poems"] += len(records)
            counts["verses"] += sum(len(x["verses"]) for x in records)

    order = 0
    for child in root_cat.get("ChildCats") or []:
        if not isinstance(child, dict) or not child.get("FullUrl"):
            raise ValueError(f"{poet_slug}: top-level category has no FullUrl")
        cid = positive_id(child.get("Id"), "category id")
        cat = read_json(safe_data_path(root, child.get("FullUrl"), "_cat"))
        if not isinstance(cat, dict):
            raise ValueError(f"{poet_slug}: category {child.get('FullUrl')} is not a JSON object")
        emit(
            cid,
            text_or_empty(child.get("Title")).strip(),
            child.get("FullUrl"),
            cat.get("Description"),
            collect_poems(root, child["FullUrl"]),
            order,
        )
        order += 1
    direct = root_cat.get("Poems") or []
    if direct:
        emit(
            positive_id(root_cat.get("Id"), "root category id"),
            text_or_empty(root_cat.get("Title")).strip() or "مجموعهٔ اشعار",
            root_url,
            root_cat.get("Description"),
            direct,
            order,
        )

    # Poem files that no top-level category reaches must be reported, not
    # silently dropped.
    for path in sorted(poet_dir.rglob("*.json")):
        if path.name in ("poet.json", "_cat.json"):
            continue
        obj = read_json(path)
        if not isinstance(obj, dict) or "Verses" not in obj:
            continue
        file_poem_id = positive_id(obj.get("Id"), f"poem id in {path.name}")
        if file_poem_id not in encountered:
            skipped.append(
                skipped_record(
                    file_poem_id,
                    None,
                    "unreachable-from-top-level-categories",
                    text_or_empty(obj.get("SourceName")).strip(),
                    path.relative_to(poet_dir).as_posix(),
                )
            )

    skipped.sort(key=lambda r: (r["poemId"], r["reason"], r["categorySlug"] or "", r.get("path", "")))
    skipped_by_reason = dict(sorted(Counter(r["reason"] for r in skipped).items()))
    slug = slug_from_url(root_url, poet_slug)

    if not counts["poems"]:
        return None, {
            "slug": slug,
            "poet": poet_slug,
            "ganjoorId": pid,
            "name": name,
            "reason": "no-eligible-approved-poems",
            "skippedPoems": len(skipped),
            "skippedByReason": skipped_by_reason,
            "skippedRecords": skipped,
        }

    filename = slug + ".ndjson.gz"
    raw = (
        "\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in lines) + "\n"
    ).encode()
    path = out / filename
    with path.open("wb") as f:
        with gzip.GzipFile(fileobj=f, mode="wb", mtime=0, compresslevel=9) as gz:
            gz.write(raw)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    entry = {
        "slug": slug,
        "poet": poet_slug,
        "ganjoorId": pid,
        "name": name,
        "file": filename,
        "bytes": path.stat().st_size,
        "uncompressedBytes": len(raw),
        "sha256": digest,
        **counts,
        "skippedPoems": len(skipped),
        "skippedByReason": skipped_by_reason,
        "skippedRecords": skipped,
    }
    return entry, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--poets", default="poets.json")
    ap.add_argument("--policy", default="source_policy.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--upstream-commit", required=True)
    a = ap.parse_args()

    if not COMMIT_SHA.fullmatch(a.upstream_commit or ""):
        raise SystemExit(
            "error: --upstream-commit must be a full 40-character lowercase commit SHA"
        )
    data = Path(a.data)
    out = Path(a.out)
    try:
        poets_doc = read_json(Path(a.poets))
        poets = poets_doc.get("poets") if isinstance(poets_doc, dict) else None
        if (
            not isinstance(poets, list)
            or not poets
            or len(poets) != len(set(poets))
            or any(not isinstance(p, str) or not SAFE_SLUG.fullmatch(p) for p in poets)
        ):
            raise ValueError("poets allowlist is empty, contains duplicates or unsafe slugs")
        approved_sources, metadata_approvals = load_policy(Path(a.policy), poets)
        if not approved_sources:
            raise SystemExit(
                "error: source_policy.json has no approvedSources entries; refusing to "
                "publish (fail-closed). Approve a specific poet/category/sourceName "
                "only after documented rights review."
            )
        out.mkdir(parents=True, exist_ok=True)
        entries = []
        skipped_poets = []
        for poet_slug in poets:
            entry, skipped_poet = build_one(
                data, poet_slug, out, approved_sources, metadata_approvals
            )
            if entry is not None:
                entries.append(entry)
            else:
                skipped_poets.append(skipped_poet)
        if not entries:
            print(
                json.dumps({"skippedPoets": skipped_poets}, ensure_ascii=False, indent=2),
                file=sys.stderr,
            )
            raise SystemExit(
                "error: no poet produced an eligible bundle from the approved sources; "
                "refusing to publish. See skippedPoets report above."
            )
    except ValueError as exc:
        raise SystemExit(f"error: {exc}") from exc

    manifest = {
        "schemaVersion": MANIFEST_SCHEMA_VERSION,
        "format": FORMAT,
        "upstream": UPSTREAM,
        "upstreamCommit": a.upstream_commit,
        "license": LICENSE,
        "attribution": ATTRIBUTION,
        "poets": entries,
        "skippedPoets": skipped_poets,
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(entries, ensure_ascii=False, indent=2))
    if skipped_poets:
        print(
            "skipped poets (no eligible approved poems): "
            + ", ".join(p["poet"] for p in skipped_poets),
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
