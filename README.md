# chameh-data

Versioned per-poet bundles for [Chameh](https://github.com/yusi20006-max/CHAMEH), derived only from [Ganjoor's ganjoor-data](https://github.com/ganjoor/ganjoor-data).

**License: CC BY-NC-SA 4.0, non-commercial.** See [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).

## Files

- `build_bundles.py`: builds deterministic `<poet>.ndjson.gz` files and a SHA-256 manifest.
- `verify_bundles.py`: verifies hashes, sizes, record ordering, IDs and manifest counts.
- `poets.json`: initial five-poet allowlist.
- `source_policy.json`: explicit human-reviewed `SourceName` allowlist. It is intentionally empty; publishing is blocked until each source is reviewed against `literary-sources.json` and third-party rights.

## Build

The GitHub Actions workflow accepts a full upstream commit SHA. It checks out that exact commit, builds and verifies bundles, then publishes a `data-*` release. It never follows a moving upstream branch.

The workflow cannot publish while `source_policy.json` is empty. Do not approve a source name solely because its poet is historical or because a poem appears in Ganjoor.

No automatic updates are performed.
