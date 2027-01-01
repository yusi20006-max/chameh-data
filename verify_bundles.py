#!/usr/bin/env python3
"""Strict integrity and structural verification for Chameh bundles.

Every check raises VerificationError with a clear message and none relies on
the ``assert`` statement, so ``python -O`` cannot disable verification.
Constants are intentionally duplicated from build_bundles.py so this checker
also catches drift in the builder's manifest values.
"""
import gzip
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

FORMAT = "chameh-ndjson-gz-1"
MANIFEST_SCHEMA_VERSION = 2
UPSTREAM = "https://github.com/ganjoor/ganjoor-data"
LICENSE = "CC BY-NC-SA 4.0"
ATTRIBUTION = "Ganjoor (گنجور), https://ganjoor.net; https://github.com/ganjoor/ganjoor-data"
COMMIT_SHA = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
SKIP_REASONS = {
    "unapproved-source",
    "no-verses",
    "duplicate",
    "unreachable-from-top-level-categories",
}
MANIFEST_KEYS = {
    "schemaVersion",
    "format",
    "upstream",
    "upstreamCommit",
    "license",
    "attribution",
    "poets",
    "skippedPoets",
}
ENTRY_KEYS = {
    "slug",
    "poet",
    "ganjoorId",
    "name",
    "file",
    "bytes",
    "uncompressedBytes",
    "sha256",
    "collections",
    "poems",
    "verses",
    "skippedPoems",
    "skippedByReason",
    "skippedRecords",
}
SKIPPED_POET_KEYS = {
    "slug",
    "poet",
    "ganjoorId",
    "name",
    "reason",
    "skippedPoems",
    "skippedByReason",
    "skippedRecords",
}
META_KEYS = {
    "type",
    "ganjoorId",
    "name",
    "slug",
    "description",
    "birthYear",
    "deathYear",
    "imageUrl",
    "sortOrder",
}
COLLECTION_KEYS = {"type", "catId", "title", "slug", "description", "sortOrder"}
POEM_KEYS = {"type", "catId", "poemId", "title", "slug", "excerpt", "verses"}


class VerificationError(Exception):
    pass


def fail(message):
    raise VerificationError(message)


def require(condition, message):
    if not condition:
        fail(message)


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def require_exact_keys(obj, keys, where):
    require(isinstance(obj, dict), f"{where}: must be a JSON object")
    require(
        set(obj) == keys,
        f"{where}: keys must be exactly {sorted(keys)}, got {sorted(obj)}",
    )


def require_nonempty_str(value, where):
    require(
        isinstance(value, str) and bool(value.strip()),
        f"{where}: must be a non-empty string",
    )


def require_positive_int(value, where):
    require(is_int(value) and value > 0, f"{where}: must be a positive integer")


def require_nonnegative_int(value, where):
    require(is_int(value) and value >= 0, f"{where}: must be a non-negative integer")


def check_skipped(owner, where):
    records = owner["skippedRecords"]
    require(isinstance(records, list), f"{where}: skippedRecords must be a list")
    require_nonnegative_int(owner["skippedPoems"], f"{where}.skippedPoems")
    require(
        owner["skippedPoems"] == len(records),
        f"{where}: skippedPoems {owner['skippedPoems']} does not match "
        f"{len(records)} skippedRecords",
    )
    for i, record in enumerate(records):
        at = f"{where}.skippedRecords[{i}]"
        require(isinstance(record, dict), f"{at}: must be a JSON object")
        require(
            set(record)
            in (
                {"poemId", "categorySlug", "reason", "sourceName"},
                {"poemId", "categorySlug", "reason", "sourceName", "path"},
            ),
            f"{at}: unexpected keys {sorted(record)}",
        )
        require_positive_int(record["poemId"], f"{at}.poemId")
        require(
            record["reason"] in SKIP_REASONS,
            f"{at}: unknown skip reason {record['reason']!r}",
        )
        require(
            record["sourceName"] is None or isinstance(record["sourceName"], str),
            f"{at}.sourceName: must be a string or null",
        )
        if record["reason"] == "unreachable-from-top-level-categories":
            require(
                record["categorySlug"] is None,
                f"{at}: unreachable record must have null categorySlug",
            )
            require_nonempty_str(record.get("path"), f"{at}.path")
        else:
            require_nonempty_str(record["categorySlug"], f"{at}.categorySlug")
            require("path" not in record, f"{at}: only unreachable records carry a path")
        if record["reason"] == "duplicate":
            require(
                record["sourceName"] is None,
                f"{at}: duplicate record must have null sourceName",
            )
    expected_by_reason = dict(Counter(r["reason"] for r in records))
    require(
        owner["skippedByReason"] == expected_by_reason,
        f"{where}: skippedByReason {owner['skippedByReason']} does not match "
        f"skippedRecords {expected_by_reason}",
    )


def verify_bundle(dist, entry):
    name = entry["file"]
    where = f"manifest poet {entry['slug']!r}"
    raw = (dist / name).read_bytes()
    require(
        len(raw) == entry["bytes"],
        f"{name}: bytes {len(raw)} does not match manifest {entry['bytes']}",
    )
    require(
        hashlib.sha256(raw).hexdigest() == entry["sha256"],
        f"{name}: sha256 mismatch with manifest",
    )
    require(
        len(raw) >= 10 and raw[:3] == b"\x1f\x8b\x08",
        f"{name}: not a gzip file",
    )
    require(
        raw[4:8] == b"\x00\x00\x00\x00",
        f"{name}: gzip header mtime must be 0 for deterministic bundles",
    )
    try:
        decoded_bytes = gzip.decompress(raw)
    except (OSError, EOFError) as exc:
        fail(f"{name}: gzip decompression failed: {exc}")
    require(
        len(decoded_bytes) == entry["uncompressedBytes"],
        f"{name}: uncompressedBytes {len(decoded_bytes)} does not match "
        f"manifest {entry['uncompressedBytes']}",
    )
    try:
        decoded = decoded_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        fail(f"{name}: bundle is not valid UTF-8: {exc}")
    require(decoded.endswith("\n"), f"{name}: NDJSON must end with a newline")
    require("\r" not in decoded, f"{name}: NDJSON must use LF line endings")
    lines = decoded.split("\n")[:-1]
    require(bool(lines), f"{name}: bundle is empty")
    require(all(line.strip() for line in lines), f"{name}: blank line in NDJSON")

    meta = None
    cats = {}
    cat_slugs = set()
    last_sort_order = -1
    poem_ids = set()
    poem_slugs = set()
    poem_count = 0
    verse_count = 0
    for index, line in enumerate(lines):
        at = f"{name} line {index + 1}"
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            fail(f"{at}: invalid JSON: {exc}")
        require(isinstance(obj, dict), f"{at}: record must be a JSON object")
        typ = obj.get("type")
        if typ == "meta":
            require(index == 0 and meta is None, f"{at}: meta must be the first record")
            require_exact_keys(obj, META_KEYS, at)
            require(
                obj["ganjoorId"] == entry["ganjoorId"],
                f"{at}: meta ganjoorId does not match manifest",
            )
            require(
                obj["name"] == entry["name"] and obj["slug"] == entry["slug"],
                f"{at}: meta name/slug does not match manifest",
            )
            require(isinstance(obj["description"], str), f"{at}.description must be a string")
            require(is_int(obj["birthYear"]), f"{at}.birthYear must be an integer")
            require(is_int(obj["deathYear"]), f"{at}.deathYear must be an integer")
            require(
                isinstance(obj["imageUrl"], str)
                and (obj["imageUrl"] == "" or obj["imageUrl"].startswith("https://")),
                f"{at}.imageUrl must be empty or an https URL",
            )
            require_nonnegative_int(obj["sortOrder"], f"{at}.sortOrder")
            meta = obj
        elif typ == "collection":
            require(meta is not None, f"{at}: collection before meta")
            require_exact_keys(obj, COLLECTION_KEYS, at)
            require_positive_int(obj["catId"], f"{at}.catId")
            require(obj["catId"] not in cats, f"{at}: duplicate catId {obj['catId']}")
            require_nonempty_str(obj["title"], f"{at}.title")
            require_nonempty_str(obj["slug"], f"{at}.slug")
            require(obj["slug"] not in cat_slugs, f"{at}: duplicate category slug {obj['slug']!r}")
            require(isinstance(obj["description"], str), f"{at}.description must be a string")
            require_nonnegative_int(obj["sortOrder"], f"{at}.sortOrder")
            require(
                obj["sortOrder"] > last_sort_order,
                f"{at}: collection sortOrder must strictly increase",
            )
            last_sort_order = obj["sortOrder"]
            cats[obj["catId"]] = obj["slug"]
            cat_slugs.add(obj["slug"])
        elif typ == "poem":
            require(meta is not None, f"{at}: poem before meta")
            require_exact_keys(obj, POEM_KEYS, at)
            require(
                obj["catId"] in cats,
                f"{at}: poem references unknown catId {obj['catId']!r}",
            )
            require_positive_int(obj["poemId"], f"{at}.poemId")
            require(obj["poemId"] not in poem_ids, f"{at}: duplicate poemId {obj['poemId']}")
            poem_ids.add(obj["poemId"])
            require_nonempty_str(obj["title"], f"{at}.title")
            require_nonempty_str(obj["slug"], f"{at}.slug")
            require(obj["slug"] not in poem_slugs, f"{at}: duplicate poem slug {obj['slug']!r}")
            poem_slugs.add(obj["slug"])
            verses = obj["verses"]
            require(
                isinstance(verses, list) and bool(verses),
                f"{at}.verses must be a non-empty list",
            )
            for i, verse in enumerate(verses):
                vat = f"{at} verse {i}"
                require(isinstance(verse, dict), f"{vat}: must be a JSON object")
                require(
                    set(verse) in ({"p", "t"}, {"p", "t", "h1", "h2"}),
                    f"{vat}: keys must be p/t or p/t/h1/h2, got {sorted(verse)}",
                )
                require(verse["p"] == i, f"{vat}: p must be {i}, got {verse['p']!r}")
                require_nonempty_str(verse["t"], f"{vat}.t")
                require(verse["t"] == verse["t"].strip(), f"{vat}.t must be trimmed")
                if "h1" in verse:
                    require_nonempty_str(verse["h1"], f"{vat}.h1")
                    require_nonempty_str(verse["h2"], f"{vat}.h2")
                    require(
                        verse["t"] == verse["h1"] + " / " + verse["h2"],
                        f"{vat}: verse t must equal 'h1 / h2'",
                    )
            require(
                obj["excerpt"] == verses[0]["t"],
                f"{at}: excerpt must equal the first verse t",
            )
            poem_count += 1
            verse_count += len(verses)
        else:
            fail(f"{at}: unknown record type {typ!r}")

    require(meta is not None, f"{name}: missing meta record")
    require(
        (len(cats), poem_count, verse_count)
        == (entry["collections"], entry["poems"], entry["verses"]),
        f"{where}: counts in bundle (collections={len(cats)}, poems={poem_count}, "
        f"verses={verse_count}) do not match manifest (collections={entry['collections']}, "
        f"poems={entry['poems']}, verses={entry['verses']})",
    )
    print(
        f"OK {entry['slug']}: {len(cats)} collections, {poem_count} poems, "
        f"{verse_count} verses, {entry['skippedPoems']} skipped reported, SHA256 verified"
    )


def verify(dist: Path):
    require(dist.is_dir(), f"{dist}: bundle directory does not exist")
    manifest_path = dist / "manifest.json"
    require(manifest_path.is_file(), f"{dist}: manifest.json is missing")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"manifest.json: cannot parse: {exc}")
    require_exact_keys(manifest, MANIFEST_KEYS, "manifest.json")
    require(
        manifest["schemaVersion"] == MANIFEST_SCHEMA_VERSION,
        f"manifest.json: schemaVersion must be {MANIFEST_SCHEMA_VERSION}",
    )
    require(manifest["format"] == FORMAT, f"manifest.json: format must be {FORMAT!r}")
    require(
        manifest["upstream"] == UPSTREAM,
        f"manifest.json: upstream must be {UPSTREAM!r}",
    )
    require(
        isinstance(manifest["upstreamCommit"], str)
        and bool(COMMIT_SHA.fullmatch(manifest["upstreamCommit"])),
        "manifest.json: upstreamCommit must be a full 40-character lowercase commit SHA",
    )
    require(manifest["license"] == LICENSE, f"manifest.json: license must be {LICENSE!r}")
    require(
        manifest["attribution"] == ATTRIBUTION,
        "manifest.json: attribution is missing or does not match the required Ganjoor credit",
    )
    poets = manifest["poets"]
    require(
        isinstance(poets, list) and bool(poets),
        "manifest.json: poets must be a non-empty list",
    )
    skipped_poets = manifest["skippedPoets"]
    require(
        isinstance(skipped_poets, list),
        "manifest.json: skippedPoets must be a list",
    )

    seen_slugs = set()
    seen_poets = set()
    seen_ids = set()
    seen_files = set()
    for i, entry in enumerate(poets):
        where = f"manifest.json poets[{i}]"
        require_exact_keys(entry, ENTRY_KEYS, where)
        require_nonempty_str(entry["slug"], f"{where}.slug")
        require_nonempty_str(entry["poet"], f"{where}.poet")
        require_positive_int(entry["ganjoorId"], f"{where}.ganjoorId")
        require_nonempty_str(entry["name"], f"{where}.name")
        require_nonempty_str(entry["file"], f"{where}.file")
        require(
            Path(entry["file"]).name == entry["file"]
            and entry["file"].endswith(".ndjson.gz"),
            f"{where}.file must be a plain .ndjson.gz filename",
        )
        require_positive_int(entry["bytes"], f"{where}.bytes")
        require_positive_int(entry["uncompressedBytes"], f"{where}.uncompressedBytes")
        require(
            isinstance(entry["sha256"], str) and bool(SHA256.fullmatch(entry["sha256"])),
            f"{where}.sha256 must be 64 lowercase hex characters",
        )
        for field in ("collections", "poems", "verses"):
            require_positive_int(entry[field], f"{where}.{field}")
        check_skipped(entry, where)
        for value, seen, label in (
            (entry["slug"], seen_slugs, "slug"),
            (entry["poet"], seen_poets, "poet"),
            (entry["ganjoorId"], seen_ids, "ganjoorId"),
            (entry["file"], seen_files, "file"),
        ):
            require(value not in seen, f"{where}: duplicate {label} {value!r}")
            seen.add(value)

    for i, skipped_poet in enumerate(skipped_poets):
        where = f"manifest.json skippedPoets[{i}]"
        require_exact_keys(skipped_poet, SKIPPED_POET_KEYS, where)
        require_nonempty_str(skipped_poet["slug"], f"{where}.slug")
        require_nonempty_str(skipped_poet["poet"], f"{where}.poet")
        require_positive_int(skipped_poet["ganjoorId"], f"{where}.ganjoorId")
        require_nonempty_str(skipped_poet["name"], f"{where}.name")
        require(
            skipped_poet["reason"] == "no-eligible-approved-poems",
            f"{where}.reason must be 'no-eligible-approved-poems'",
        )
        check_skipped(skipped_poet, where)
        require(
            skipped_poet["slug"] not in seen_slugs
            and skipped_poet["poet"] not in seen_poets
            and skipped_poet["ganjoorId"] not in seen_ids,
            f"{where}: skipped poet also appears in poets",
        )
        seen_slugs.add(skipped_poet["slug"])
        seen_poets.add(skipped_poet["poet"])
        seen_ids.add(skipped_poet["ganjoorId"])

    actual = set()
    for child in dist.iterdir():
        require(child.is_file(), f"{dist}: unexpected subdirectory {child.name!r}")
        actual.add(child.name)
    expected = {"manifest.json"} | seen_files
    require(
        actual == expected,
        f"{dist}: file set does not match manifest; "
        f"extra={sorted(actual - expected)}, missing={sorted(expected - actual)}",
    )

    for entry in poets:
        verify_bundle(dist, entry)
    if skipped_poets:
        print(
            "skipped poets reported in manifest: "
            + ", ".join(p["poet"] for p in skipped_poets)
        )


def main(argv):
    if len(argv) != 2:
        print("usage: verify_bundles.py <bundle-directory>", file=sys.stderr)
        return 2
    try:
        verify(Path(argv[1]))
    except VerificationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
