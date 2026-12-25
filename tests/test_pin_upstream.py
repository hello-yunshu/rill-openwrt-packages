#!/usr/bin/env python3
"""Tests for the automatic upstream pin rewrite."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import pin_upstream

RECIPE = """include $(TOPDIR)/rules.mk

PKG_NAME:=rill-runtime
include $(PKG_MAKEFILE_DIR)package-version.mk
PKG_RELEASE:=9
PKG_SOURCE_VERSION:=1e962a82443088229714877eee98617f1596eee8
PKG_MIRROR_HASH:=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""

METADATA = {
    "schemaVersion": 1,
    "upstream": {
        "repository": "https://github.com/hello-yunshu/rill-ml",
        "tag": "stable-main-1e962a8",
        "version": "1.5.6",
        "commit": "1e962a82443088229714877eee98617f1596eee8",
        "sourceType": "immutable-git-commit",
        "releaseUrl": "https://github.com/hello-yunshu/rill-ml/commit/1e962a8",
        "archiveUrl": "https://github.com/hello-yunshu/rill-ml/archive/1e962a8.tar.gz",
        "sourcePatches": [],
    },
    "package": {"name": "rill-runtime", "version": "1.5.6", "release": 9},
}


class ApplyPinTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "metadata").mkdir()
        (self.root / "package/rill-runtime").mkdir(parents=True)
        (self.root / "package/rill-runtime-manager").mkdir(parents=True)
        (self.root / "package/rill-runtime-manager/Makefile").write_text(
            "PKG_NAME:=rill-runtime-manager\nPKG_RELEASE:=7\n", encoding="utf-8"
        )
        (self.root / pin_upstream.RECIPE).write_text(RECIPE, encoding="utf-8")
        (self.root / pin_upstream.VERSION_FILE).write_text("1.5.6\n", encoding="utf-8")
        (self.root / pin_upstream.METADATA).write_text(
            json.dumps(METADATA, indent=2) + "\n", encoding="utf-8"
        )
        (self.root / "README.md").write_text(
            "| 当前来源版本 | <code>1.5.6</code> |\n| 当前包版本 | <code>1.5.6-r9</code> |\n"
            "<!-- release-version:start -->\n"
            "当前版本：[v1.5.6-r9](https://github.com/hello-yunshu/rill-openwrt-packages/releases/tag/v1.5.6-r9)\n"
            "<!-- release-version:end -->\n"
            "<!-- release-download:start -->\n"
            "- [Release 页面](https://github.com/hello-yunshu/rill-openwrt-packages/releases/tag/v1.5.6-r9)\n"
            "<!-- release-download:end -->\n",
            encoding="utf-8",
        )
        (self.root / "README.en.md").write_text(
            "| Upstream Runtime version | `1.5.6` |\n| OpenWrt package version | `1.5.6-r9` |\n",
            encoding="utf-8",
        )
        self.change = {
            "changed": True,
            "commit": "a" * 40,
            "mirrorHash": "c" * 64,
            "version": "1.5.6",
            "release": 10,
            "previousVersion": "1.5.6",
            "previousRelease": 9,
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_same_version_bumps_release_only(self):
        pin_upstream.apply(self.root, self.change)
        recipe = (self.root / pin_upstream.RECIPE).read_text(encoding="utf-8")
        self.assertIn("PKG_RELEASE:=10", recipe)
        self.assertIn(f"PKG_SOURCE_VERSION:={'a' * 40}", recipe)
        self.assertIn(f"PKG_MIRROR_HASH:={'c' * 64}", recipe)
        self.assertIn('include $(PKG_MAKEFILE_DIR)package-version.mk', recipe)
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"| 当前包版本 | <code>1.5.6-r10</code> |", readme)
        self.assertIn("| 当前来源版本 | <code>1.5.6</code> |", readme)

    def test_runtime_recipe_supports_sdk_staged_version_file(self):
        recipe = (pin_upstream.ROOT / pin_upstream.RECIPE).read_text(encoding="utf-8")
        self.assertIn('include $(PKG_MAKEFILE_DIR)package-version.mk', recipe)
        self.assertTrue((pin_upstream.ROOT / "package/rill-runtime/VERSION").is_symlink())
        self.assertTrue((pin_upstream.ROOT / "package/rill-runtime/package-version.mk").is_symlink())

    def test_new_version_rewrites_metadata(self):
        change = {**self.change, "version": "1.5.7", "release": 1}
        pin_upstream.apply(self.root, change)
        self.assertEqual((self.root / pin_upstream.VERSION_FILE).read_text(), "1.5.7\n")
        metadata = json.loads((self.root / pin_upstream.METADATA).read_text())
        self.assertEqual(metadata["upstream"]["tag"], "stable-main-aaaaaaa")
        self.assertEqual(metadata["upstream"]["version"], "1.5.7")
        self.assertEqual(metadata["upstream"]["commit"], "a" * 40)
        self.assertEqual(metadata["upstream"]["mirrorSha256"], "c" * 64)
        self.assertEqual(metadata["package"], {
            "name": "rill-runtime", "version": "1.5.7", "release": 1,
        })
        readme = (self.root / "README.en.md").read_text(encoding="utf-8")
        self.assertIn("1.5.7-r1", readme)

    def test_readme_pin_commit_tracks_metadata(self):
        stale = "1e962a82443088229714877eee98617f1596eee8"
        (self.root / "README.md").write_text(
            f"| 当前上游 commit | <code>{stale}</code> |\n", encoding="utf-8"
        )
        pin_upstream.apply(self.root, self.change)
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("a" * 40, readme)
        self.assertNotIn(stale, readme)

    def test_release_marker_blocks_keep_published_release(self):
        pin_upstream.apply(self.root, self.change)
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        version_start = readme.index("<!-- release-version:start -->")
        version_end = readme.index("<!-- release-version:end -->")
        self.assertIn("v1.5.6-r9", readme[version_start:version_end])
        download_start = readme.index("<!-- release-download:start -->")
        download_end = readme.index("<!-- release-download:end -->")
        self.assertIn("v1.5.6-r9", readme[download_start:download_end])

    def test_release_notes_are_generated_for_new_release(self):
        touched = pin_upstream.apply(self.root, self.change)
        notes_path = self.root / "docs/release-notes/v1.5.6-r10.md"
        self.assertIn(str(notes_path.relative_to(self.root)), touched)
        notes = notes_path.read_text(encoding="utf-8")
        self.assertIn("`rill-runtime-manager` 1.0.0-r7", notes)
        self.assertIn("repair", notes)
        self.assertIn("refresh", notes)
        self.assertIn("compatible", notes)
        self.assertIn("1.5.6-r10", notes)

    def test_existing_release_notes_are_not_overwritten(self):
        notes_path = self.root / "docs/release-notes/v1.5.6-r10.md"
        notes_path.parent.mkdir(parents=True)
        notes_path.write_text("handwritten notes\n", encoding="utf-8")
        touched = pin_upstream.apply(self.root, self.change)
        self.assertEqual(notes_path.read_text(encoding="utf-8"), "handwritten notes\n")
        self.assertNotIn(str(notes_path.relative_to(self.root)), touched)


if __name__ == "__main__":
    unittest.main()
