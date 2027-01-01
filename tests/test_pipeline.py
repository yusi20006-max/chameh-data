#!/usr/bin/env python3
"""Synthetic-fixture tests for the bundle pipeline.

The fixture under tests/fixture is entirely invented data (no real poem
text). It exercises the granular source gate, skipped-record reporting,
metadata omission, build/verify round-trip and the verifier's failure modes
in CI, where the real source policy intentionally approves nothing.
"""
import gzip
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixture"
APPROVED_SOURCE = "منبع مصنوعی تأییدشده"
FAKE_COMMIT = "a" * 40


def run(*args, cwd=None):
    return subprocess.run(
        [sys.executable, *args],
        capture_output=True,
        text=True,
        cwd=cwd,
    )


class PipelineFixtureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.dist = self.work / "dist"

    def build(self, policy=None, commit=FAKE_COMMIT, out=None):
        return run(
            str(ROOT / "build_bundles.py"),
            "--data", str(FIXTURE / "data"),
            "--poets", str(FIXTURE / "poets.json"),
            "--policy", str(policy or FIXTURE / "source_policy.json"),
            "--out", str(out or self.dist),
            "--upstream-commit", commit,
        )

    def verify(self, dist=None, optimized=False):
        args = []
        if optimized:
            args.append("-O")
        args += [str(ROOT / "verify_bundles.py"), str(dist or self.dist)]
        return run(*args)

    def build_ok(self):
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads((self.dist / "manifest.json").read_text(encoding="utf-8"))

    def bundle_records(self, manifest):
        entry = manifest["poets"][0]
        raw = gzip.decompress((self.dist / entry["file"]).read_bytes()).decode("utf-8")
        return [json.loads(line) for line in raw.splitlines()]

    def write_policy(self, policy):
        path = self.work / "policy.json"
        path.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")
        return path

    def test_build_verify_round_trip_with_granular_gate(self):
        manifest = self.build_ok()
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OK testpoet", result.stdout)

        self.assertEqual(manifest["schemaVersion"], 2)
        self.assertEqual(manifest["upstreamCommit"], FAKE_COMMIT)
        self.assertEqual(len(manifest["poets"]), 1)
        entry = manifest["poets"][0]
        self.assertEqual(entry["poet"], "testpoet")
        self.assertEqual((entry["collections"], entry["poems"], entry["verses"]), (1, 1, 2))

        # Every excluded poem is reported with its reason: unapproved source
        # in an approved category, approved source name in an unapproved
        # category, an empty poem, and a poem no top-level category reaches.
        self.assertEqual(
            entry["skippedByReason"],
            {
                "no-verses": 1,
                "unapproved-source": 2,
                "unreachable-from-top-level-categories": 1,
            },
        )
        skipped = {r["poemId"]: r for r in entry["skippedRecords"]}
        self.assertEqual(skipped[102]["categorySlug"], "alpha")
        self.assertEqual(skipped[104]["categorySlug"], "beta")
        self.assertEqual(skipped[104]["sourceName"], APPROVED_SOURCE)
        self.assertEqual(skipped[103]["reason"], "no-verses")
        self.assertIsNone(skipped[105]["categorySlug"])
        self.assertEqual(skipped[105]["path"], "orphan.json")

        # A poet with no approved poems is reported, not fatal and not silent.
        self.assertEqual(len(manifest["skippedPoets"]), 1)
        self.assertEqual(manifest["skippedPoets"][0]["poet"], "otherpoet")
        self.assertEqual(
            manifest["skippedPoets"][0]["skippedByReason"], {"unapproved-source": 1}
        )

        records = self.bundle_records(manifest)
        meta, collection, poem = records
        # Unreviewed metadata is omitted by default.
        self.assertEqual(meta["description"], "")
        self.assertEqual(meta["imageUrl"], "")
        self.assertEqual(collection["description"], "")
        self.assertEqual(collection["slug"], "alpha")
        self.assertEqual(poem["poemId"], 101)
        self.assertEqual(poem["verses"][0]["t"], "مصرع مصنوعی نخست / مصرع مصنوعی دوم")
        self.assertEqual(poem["verses"][0]["h1"], "مصرع مصنوعی نخست")
        self.assertEqual(poem["verses"][0]["h2"], "مصرع مصنوعی دوم")
        self.assertEqual(poem["excerpt"], poem["verses"][0]["t"])

    def test_metadata_approvals_include_reviewed_fields(self):
        policy = self.write_policy(
            {
                "schemaVersion": 2,
                "approvedSources": [
                    {"poet": "testpoet", "category": "alpha", "sourceName": APPROVED_SOURCE}
                ],
                "metadataApprovals": [
                    {"poet": "testpoet", "field": "description"},
                    {"poet": "testpoet", "field": "imageUrl"},
                    {"poet": "testpoet", "field": "categoryDescription"},
                ],
            }
        )
        result = self.build(policy=policy)
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads((self.dist / "manifest.json").read_text(encoding="utf-8"))
        meta, collection, _poem = self.bundle_records(manifest)
        self.assertIn("توضیح مصنوعی شاعر", meta["description"])
        self.assertEqual(meta["imageUrl"], "https://example.invalid/testpoet.jpg")
        self.assertIn("توضیح مصنوعی دسته", collection["description"])
        self.assertEqual(self.verify().returncode, 0)

    def test_empty_approvals_fail_closed(self):
        policy = self.write_policy(
            {"schemaVersion": 2, "approvedSources": [], "metadataApprovals": []}
        )
        result = self.build(policy=policy)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to publish", result.stderr)
        self.assertFalse((self.dist / "manifest.json").exists())

    def test_legacy_global_approval_is_rejected(self):
        policy = self.write_policy({"approvedSourceNames": [APPROVED_SOURCE]})
        result = self.build(policy=policy)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("legacy global approvedSourceNames", result.stderr)

    def test_approval_for_unknown_poet_is_rejected(self):
        policy = self.write_policy(
            {
                "schemaVersion": 2,
                "approvedSources": [
                    {"poet": "nosuchpoet", "category": "alpha", "sourceName": APPROVED_SOURCE}
                ],
                "metadataApprovals": [],
            }
        )
        result = self.build(policy=policy)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not in the poets allowlist", result.stderr)

    def test_build_rejects_malformed_upstream_commit(self):
        result = self.build(commit="not-a-sha")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--upstream-commit", result.stderr)

    def test_verify_rejects_extra_file_even_under_optimized_python(self):
        self.build_ok()
        (self.dist / "unexpected.txt").write_text("extra", encoding="utf-8")
        result = self.verify(optimized=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("extra=['unexpected.txt']", result.stderr)

    def test_verify_rejects_bad_upstream_commit_and_attribution(self):
        manifest = self.build_ok()
        manifest["upstreamCommit"] = "xyz"
        (self.dist / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
        )
        result = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("upstreamCommit", result.stderr)

        manifest = self.build_ok()
        manifest["attribution"] = ""
        (self.dist / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
        )
        result = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("attribution", result.stderr)

    def test_verify_rejects_verse_text_mismatching_halves(self):
        manifest = self.build_ok()
        entry = manifest["poets"][0]
        records = self.bundle_records(manifest)
        records[2]["verses"][0]["t"] = "متن دست‌کاری‌شده"
        records[2]["excerpt"] = "متن دست‌کاری‌شده"
        raw = (
            "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in records)
            + "\n"
        ).encode("utf-8")
        bundle_path = self.dist / entry["file"]
        with bundle_path.open("wb") as f:
            with gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as gz:
                gz.write(raw)
        # Refresh manifest integrity fields so only the t/h1/h2 check can fail.
        entry["bytes"] = bundle_path.stat().st_size
        entry["uncompressedBytes"] = len(raw)
        entry["sha256"] = hashlib.sha256(bundle_path.read_bytes()).hexdigest()
        (self.dist / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
        )
        result = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("verse t must equal 'h1 / h2'", result.stderr)

    def test_audit_reports_per_poet_category_breakdown(self):
        result = run(
            str(ROOT / "audit_sources.py"),
            str(FIXTURE / "data"),
            str(FIXTURE / "poets.json"),
            cwd=self.work,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(
            (self.work / "source-audit-report.json").read_text(encoding="utf-8")
        )
        alpha = report["perPoet"]["testpoet"]["categories"]["alpha"]
        self.assertEqual(alpha["poemFiles"], 3)
        self.assertEqual(alpha["sourceNameCounts"][APPROVED_SOURCE], 2)
        beta = report["perPoet"]["testpoet"]["categories"]["beta"]
        self.assertEqual(beta["sourceNameCounts"][APPROVED_SOURCE], 1)
        root_bucket = report["perPoet"]["testpoet"]["categories"]["(root)"]
        self.assertEqual(root_bucket["poemFiles"], 1)
        self.assertEqual(report["perPoet"]["otherpoet"]["poemFiles"], 1)


if __name__ == "__main__":
    unittest.main()
