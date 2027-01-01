# chameh-data

Versioned per-poet bundles for [Chameh](https://github.com/yusi20006-max/CHAMEH), derived only from [Ganjoor's ganjoor-data](https://github.com/ganjoor/ganjoor-data).

**License: CC BY-NC-SA 4.0, non-commercial.** See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).

## Files

- `build_bundles.py`: builds deterministic `<poet>.ndjson.gz` files and a SHA-256 manifest (`manifest.json`, schema version 2). Poems excluded by the source gate — unapproved source, no verses, duplicates, or unreachable from the top-level categories — are reported per poet in the manifest (`skippedRecords` / `skippedByReason`), and poets with no eligible approved poems are listed in `skippedPoets` instead of aborting or vanishing.
- `verify_bundles.py`: strictly verifies manifest schema, upstream commit format, attribution, exact file set (no extra or missing files), hashes, sizes, record structure, verse `t == "h1 / h2"`, IDs and manifest counts, including the skipped-record report. Checks raise clear errors; they are not `assert` statements, so `python -O` cannot disable them.
- `audit_sources.py`: inventories `SourceName` usage globally and per poet / top-level category for human rights review, without publishing poem text.
- `poets.json`: initial five-poet allowlist.
- `source_policy.json`: granular, fail-closed source approvals. Each `approvedSources` entry approves one exact `sourceName` for one poet and one top-level category only; poet `description`, `imageUrl` and category descriptions are omitted from bundles unless a matching `metadataApprovals` entry exists. Both lists are intentionally empty; publishing is blocked until each source is reviewed against `literary-sources.json` and third-party rights (see `docs/SOURCE_AUDIT.md`). The legacy global `approvedSourceNames` list is rejected.
- `upstream.json`: the single source of truth for the pinned upstream repository and commit. Every workflow reads the pin from this file; changing it requires a new source audit.
- `tests/`: a small synthetic fixture (invented data, no real poem text) plus pipeline tests that CI runs on every pull request and push to `main`, exercising build, verify and the source gate while real approvals remain empty.

## Build

The manually dispatched GitHub Actions workflow builds only from the commit pinned in `upstream.json` — it accepts no arbitrary upstream SHA. It inventories source names and uploads the audit report, then fails clearly if `source_policy.json` contains no approvals. Only with documented approvals does it build, verify and publish a `data-*` release. It never follows a moving upstream branch.

Do not approve a source name solely because its poet is historical or because a poem appears in Ganjoor.

No automatic updates are performed.
