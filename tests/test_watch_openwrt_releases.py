#!/usr/bin/env python3
"""Tests for automatic OpenWrt stable release admission."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import watch_openwrt_releases as watch

REGISTRY = {
    "schemaVersion": 1,
    "targets": [
        {
            "openwrtVersion": "24.10.8",
            "target": "x86",
            "subtarget": "64",
            "packageArch": "x86_64",
            "pkgtype": "ipk",
        },
        {
            "openwrtVersion": "25.12.6",
            "target": "x86",
            "subtarget": "64",
            "packageArch": "x86_64",
            "pkgtype": "apk",
        },
        {
            "openwrtVersion": "25.12.6",
            "target": "armsr",
            "subtarget": "armv8",
            "packageArch": "aarch64_generic",
            "pkgtype": "apk",
        },
    ],
}

METADATA = {
    "schemaVersion": 1,
    "upstream": {"version": "1.10.0", "commit": "e" * 40},
    "package": {"name": "rill-runtime", "version": "1.10.0", "release": 3},
}


class WatchOpenWrtReleasesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "metadata").mkdir()
        (self.root / "package/rill-runtime").mkdir(parents=True)
        (self.root / "package/rill-runtime-manager").mkdir(parents=True)
        (self.root / "docs/release-notes").mkdir(parents=True)
        (self.root / watch.REGISTRY).write_text(
            watch._format_registry(REGISTRY["targets"]), encoding="utf-8"
        )
        (self.root / watch.RUNTIME_METADATA).write_text(
            json.dumps(METADATA, indent=2) + "\n", encoding="utf-8"
        )
        (self.root / watch.RUNTIME_RECIPE).write_text(
            "PKG_NAME:=rill-runtime\nPKG_RELEASE:=3\n", encoding="utf-8"
        )
        (self.root / watch.MANAGER_RECIPE).write_text(
            "PKG_NAME:=rill-runtime-manager\nPKG_RELEASE:=7\n", encoding="utf-8"
        )
        (self.root / watch.MANAGER_VERSION_FILE).write_text("1.0.0\n", encoding="utf-8")
        (self.root / watch.VERSION_FILE).write_text("1.10.0\n", encoding="utf-8")
        (self.root / "README.md").write_text(
            "| 当前包版本 | <code>1.10.0-r3</code> |\n"
            "当前版本：[v1.10.0-r3](https://example.test/tag/v1.10.0-r3)\n"
            "生成的 IPK 文件名形如 `rill-runtime_1.10.0-3_x86_64.ipk`；",
            encoding="utf-8",
        )
        (self.root / "README.en.md").write_text(
            "Current version: [v1.10.0-r3](https://example.test/v1.10.0-r3)\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_point_release_inherits_series_targets(self):
        change = watch.plan(
            self.root,
            {"stable_version": "25.12.7", "oldstable_version": "24.10.8"},
        )
        self.assertTrue(change["changed"])
        self.assertEqual(change["manualReview"], [])
        self.assertEqual(len(change["add"]), 1)
        addition = change["add"][0]
        self.assertEqual(addition["version"], "25.12.7")
        self.assertEqual(addition["pkgtype"], "apk")
        self.assertEqual(addition["templateVersion"], "25.12.6")
        self.assertEqual(
            [(row["target"], row["packageArch"], row["pkgtype"]) for row in addition["targets"]],
            [("armsr", "aarch64_generic", "apk"), ("x86", "x86_64", "apk")],
        )

    def test_oldstable_point_release_is_inherited_as_ipk(self):
        change = watch.plan(
            self.root,
            {"stable_version": "25.12.6", "oldstable_version": "24.10.9"},
        )
        self.assertEqual([item["version"] for item in change["add"]], ["24.10.9"])
        self.assertEqual(change["add"][0]["pkgtype"], "ipk")
        self.assertEqual(change["add"][0]["targets"][0]["pkgtype"], "ipk")

    def test_new_release_series_requires_manual_review(self):
        change = watch.plan(
            self.root,
            {"stable_version": "26.12.0", "oldstable_version": "25.12.7"},
        )
        self.assertEqual([item["version"] for item in change["add"]], ["25.12.7"])
        self.assertEqual(
            [(item["version"], item["pkgtype"]) for item in change["manualReview"]],
            [("26.12.0", "apk")],
        )

    def test_release_candidates_ignore_prereleases_and_known_versions(self):
        change = watch.plan(
            self.root,
            {"stable_version": "25.12.6", "oldstable_version": "24.10.8"},
        )
        self.assertFalse(change["changed"])
        self.assertEqual(change["add"], [])
        self.assertEqual(change["manualReview"], [])

    def test_apply_updates_matrix_release_and_notes(self):
        change = watch.plan(
            self.root,
            {"stable_version": "25.12.7", "oldstable_version": "24.10.8"},
        )
        touched = watch.apply(self.root, change)
        self.assertIn("metadata/openwrt-targets.json", touched)
        self.assertIn("docs/release-notes/v1.10.0-r4.md", touched)
        self.assertIn("package/rill-runtime/Makefile", touched)

        registry = json.loads((self.root / watch.REGISTRY).read_text(encoding="utf-8"))
        versions = [row["openwrtVersion"] for row in registry["targets"]]
        self.assertEqual(versions.count("25.12.7"), 2)
        self.assertEqual(versions.count("25.12.6"), 2)

        metadata = json.loads((self.root / watch.RUNTIME_METADATA).read_text(encoding="utf-8"))
        self.assertEqual(metadata["package"]["release"], 4)
        self.assertIn(
            "PKG_RELEASE:=4", (self.root / watch.RUNTIME_RECIPE).read_text(encoding="utf-8")
        )
        notes = (self.root / "docs/release-notes/v1.10.0-r4.md").read_text(encoding="utf-8")
        self.assertIn("`rill-runtime-manager` 1.0.0-r7", notes)
        self.assertIn("repair", notes)
        self.assertIn("refresh", notes)
        self.assertIn("compatible", notes)
        self.assertIn("25.12.7", notes)
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("<code>1.10.0-r4</code>", readme)
        self.assertIn("rill-runtime_1.10.0-4_x86_64.ipk", readme)
        # Release marker links stay on the last published release until the
        # release workflow syncs them after publishing the new tag.
        self.assertIn("v1.10.0-r3", readme)

    def test_latest_registered_series_version_is_the_template(self):
        registry = json.loads(json.dumps(REGISTRY))
        for item in list(registry["targets"]):
            if item["openwrtVersion"] == "25.12.6":
                row = dict(item)
                row["openwrtVersion"] = "25.12.7"
                registry["targets"].append(row)
        (self.root / watch.REGISTRY).write_text(
            watch._format_registry(registry["targets"]), encoding="utf-8"
        )
        change = watch.plan(
            self.root,
            {"stable_version": "25.12.8", "oldstable_version": "24.10.8"},
        )
        self.assertEqual(change["add"][0]["templateVersion"], "25.12.7")
        self.assertEqual(len(change["add"][0]["targets"]), 2)

    def test_pkgtype_mapping_across_release_series(self):
        self.assertEqual(watch.pkgtype_for("24.10.9"), "ipk")
        self.assertEqual(watch.pkgtype_for("25.12.7"), "apk")
        self.assertEqual(watch.pkgtype_for("26.12.0"), "apk")

    def test_watch_workflow_gates_merge_on_full_checks(self):
        workflow = (
            watch.ROOT / ".github/workflows/watch-openwrt-releases.yml"
        ).read_text(encoding="utf-8")
        self.assertIn(
            "uses: hello-yunshu/openwrt-release-automation/.github/actions/watch-openwrt@v1.0.1",
            workflow,
        )
        config = json.loads(
            (watch.ROOT / ".github/openwrt-release-watch.json").read_text(encoding="utf-8")
        )
        self.assertEqual(config["adapter"], "scripts/watch_openwrt_releases.py")
        self.assertEqual(config["waitAttempts"], 330)


if __name__ == "__main__":
    unittest.main()