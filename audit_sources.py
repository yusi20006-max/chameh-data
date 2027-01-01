#!/usr/bin/env python3
"""Inventory poem sources and literary annotation licenses without publishing poem text.

Counts are reported globally and broken down per poet and per top-level
category directory, so a rights reviewer can see exactly where each
SourceName is used before approving it in source_policy.json.
"""
import collections
import json
import sys
from pathlib import Path


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"error: cannot read JSON {path}: {exc}") from exc


def main(argv):
    if len(argv) != 3:
        print("usage: audit_sources.py <ganjoor-data-root> <poets.json>", file=sys.stderr)
        return 2
    root = Path(argv[1])
    poets_doc = load_json(Path(argv[2]))
    poets = poets_doc.get("poets") if isinstance(poets_doc, dict) else None
    if not isinstance(poets, list) or not poets:
        print("error: poets file must contain a non-empty poets list", file=sys.stderr)
        return 1

    counts = collections.Counter()
    source_slugs = collections.Counter()
    literary_keys = collections.Counter()
    missing = 0
    per_poet = {}

    for slug in poets:
        base = root / "poets" / slug
        if not base.is_dir():
            print(f"error: poet directory missing: {base}", file=sys.stderr)
            return 1
        poet_counts = collections.Counter()
        poet_missing = 0
        poem_files = 0
        categories = {}
        for p in sorted(base.rglob("*.json")):
            if p.name in ("poet.json", "_cat.json"):
                continue
            obj = load_json(p)
            if not isinstance(obj, dict) or "Verses" not in obj:
                continue
            poem_files += 1
            relative = p.relative_to(base)
            category = relative.parts[0] if len(relative.parts) > 1 else "(root)"
            bucket = categories.setdefault(
                category, {"counts": collections.Counter(), "missing": 0, "poemFiles": 0}
            )
            bucket["poemFiles"] += 1
            source = (obj.get("SourceName") or "").strip() if isinstance(obj.get("SourceName"), str) else ""
            if not source:
                missing += 1
                poet_missing += 1
                bucket["missing"] += 1
            else:
                counts[source] += 1
                poet_counts[source] += 1
                bucket["counts"][source] += 1
            source_slug = obj.get("SourceUrlSlug")
            source_slug = source_slug.strip() if isinstance(source_slug, str) else ""
            if source_slug:
                source_slugs[source_slug] += 1
            for tag in obj.get("LiteraryTags") or []:
                if not isinstance(tag, dict):
                    continue
                key = tag.get("SourceKey")
                key = key.strip() if isinstance(key, str) else ""
                if key:
                    literary_keys[key] += 1
        per_poet[slug] = {
            "poemFiles": poem_files,
            "missingSourceName": poet_missing,
            "sourceNameCounts": dict(sorted(poet_counts.items())),
            "categories": {
                category: {
                    "poemFiles": bucket["poemFiles"],
                    "missingSourceName": bucket["missing"],
                    "sourceNameCounts": dict(sorted(bucket["counts"].items())),
                }
                for category, bucket in sorted(categories.items())
            },
        }

    literary_path = root / "literary-sources.json"
    literary_sources = load_json(literary_path) if literary_path.exists() else []
    if not isinstance(literary_sources, list):
        literary_sources = []
    literary_catalog = {
        str(x.get("Key", "")): {
            "name": x.get("Name"),
            "title": x.get("Title"),
            "license": x.get("License"),
            "url": x.get("Url"),
        }
        for x in literary_sources
        if isinstance(x, dict)
    }
    report = {
        "poets": poets,
        "poemSourceNameCounts": dict(sorted(counts.items())),
        "perPoet": per_poet,
        "poemSourceUrlSlugCounts": dict(sorted(source_slugs.items())),
        "literaryTagSourceKeyCounts": dict(sorted(literary_keys.items())),
        "literarySourcesCatalog": literary_catalog,
        "missingSourceName": missing,
        "reviewRequired": (
            "Human review required for each poem source and literary annotation license. "
            "SourceName and SourceUrlSlug are not proof of rights. Do not approve unknown "
            "or third-party restricted sources. Approvals in source_policy.json are "
            "granular per poet, top-level category and sourceName."
        ),
    }
    Path("source-audit-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
