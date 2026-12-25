"""Build-script helpers: recipe rendering, artifact selection and row checks.

These cover the parts of OW-D/OW-E that can be verified without an SDK: the
rendered recipe must stay in the probe's own namespace, the package selector
must refuse ambiguity or a Stable-looking name, and the aggregate row check
must refuse missing, duplicated or same-named-APK rows.
"""
import json
import tempfile
import unittest
from pathlib import Path

from scripts import check_zig_probe_rows
from scripts.zig_probe_apk_sdk import apk_sdk
from scripts.zig_probe_matrix import probe_matrix
from scripts.zig_probe_profile import (
    expected_artifact,
    find_artifact,
    identity,
    render_recipe,
    row_directory,
)

try:
    from tests import zig_fixture as fixture
except ImportError:
    import zig_fixture as fixture

ROOT = fixture.ROOT
FULL = len(fixture.registry_identities())


class RecipeRenderingTests(unittest.TestCase):
    def render(self):
        return render_recipe("/tmp/zig", "x86_64-linux-musl",
                             ROOT / "docs/zig-feasibility/probe")

    def test_recipe_is_fully_rendered(self):
        text = self.render()
        self.assertNotIn("@", text)
        item = identity(ROOT)
        self.assertIn(f"PKG_NAME:={item['name']}", text)
        self.assertIn(f"PKG_VERSION:={item['version']}", text)
        self.assertIn(item["binary"], text)
        self.assertIn("ZIG_OPTIMIZE:=ReleaseSmall", text)
        self.assertIn("DEPENDS:=+libc\n", text)

    def test_engine_probe_declares_libgcc_runtime_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            engine_lib = Path(directory) / "libengine.a"
            engine_lib.write_bytes(b"engine")
            text = render_recipe("/tmp/zig", "x86_64-linux-musl",
                                 ROOT / "docs/zig-feasibility/probe",
                                 engine_lib=engine_lib)
        self.assertIn("DEPENDS:=+libc +libgcc\n", text)

    def test_recipe_does_not_touch_the_stable_recipe_or_binary(self):
        text = self.render()
        self.assertNotIn("PKG_SOURCE_URL", text)
        self.assertNotIn("/usr/bin/rill-runtime", text)
        self.assertNotIn("runtime-channel", text)
        self.assertNotIn("PROVIDES", text)

    def test_recipe_copies_only_the_import_closure(self):
        text = self.render()
        self.assertIn("runtime_probe.zig", text)
        self.assertNotIn("wasmtime_probe.zig", text)
        self.assertNotIn("wasmtime_c.zig", text)

    def test_unknown_placeholder_or_target_is_fatal(self):
        with self.assertRaises(ValueError):
            render_recipe("/tmp/zig", "", ROOT / "docs/zig-feasibility/probe")


class ArtifactSelectionTests(unittest.TestCase):
    def test_selects_the_single_expected_package(self):
        item = identity(ROOT)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "packages" / "x86_64" / "base"
            target.mkdir(parents=True)
            expected = f"{item['name']}_{item['version']}-r{item['release']}_x86_64.ipk"
            (target / expected).write_bytes(b"package")
            self.assertEqual(find_artifact(root, "x86_64", "ipk").name, expected)

    def test_ambiguity_and_stable_names_are_refused(self):
        item = identity(ROOT)
        expected = f"{item['name']}_{item['version']}-r{item['release']}_x86_64.ipk"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a").mkdir()
            (root / "b").mkdir()
            (root / "a" / expected).write_bytes(b"1")
            (root / "b" / expected).write_bytes(b"2")
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                find_artifact(root, "x86_64", "ipk")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "rill-runtime_1.5.6-r12_x86_64.ipk").write_bytes(b"stable")
            with self.assertRaisesRegex(ValueError, "no ipk probe package"):
                find_artifact(root, "x86_64", "ipk")

    def test_apk_pattern_allows_one_name_per_target_directory(self):
        pattern = expected_artifact("aarch64_generic", "apk")
        item = identity(ROOT)
        self.assertTrue(pattern.match(f"{item['name']}-{item['version']}-r{item['release']}.apk"))
        self.assertFalse(pattern.match("rill-runtime-1.5.6-r12.apk"))


class RowSetTests(unittest.TestCase):
    def evidence_tree(self, records, packages=None):
        directory = Path(tempfile.mkdtemp(prefix="rill-rows-"))
        for record in records:
            target = directory / row_directory(record)
            target.mkdir(parents=True, exist_ok=True)
            artifact = record["artifact"]
            (target / artifact).write_bytes(b"package")
            (target / "target-qualification-zig.json").write_text(json.dumps(record))
        return directory

    def test_full_registry_tree_passes(self):
        records = fixture.build_records(FULL)
        directory = self.evidence_tree(records)
        result = check_zig_probe_rows.check(directory, fixture.COMMIT)
        self.assertEqual(result["targets"], FULL)

    def test_missing_row_is_rejected(self):
        records = fixture.build_records(FULL)
        directory = self.evidence_tree(records[:-1])
        with self.assertRaisesRegex(ValueError, "row set mismatch"):
            check_zig_probe_rows.check(directory, fixture.COMMIT)

    def test_record_from_another_commit_is_rejected(self):
        records = fixture.build_records(FULL)
        records[0]["packageCommit"] = "0" * 40
        directory = self.evidence_tree(records)
        with self.assertRaisesRegex(ValueError, "another commit"):
            check_zig_probe_rows.check(directory, fixture.COMMIT)

    def test_same_named_apk_does_not_overwrite_another_target(self):
        records = fixture.build_records(FULL)
        apks = [record for record in records if record["pkgtype"] == "apk"]
        self.assertEqual(len({record["artifact"] for record in apks}), 1)
        self.assertEqual(len({row_directory(record) for record in apks}), len(apks))
        directory = self.evidence_tree(records)
        payloads = sorted(path.read_bytes() for path in directory.rglob("*.apk"))
        self.assertEqual(len(payloads), len(apks))

    def test_record_identity_mismatch_is_rejected(self):
        records = fixture.build_records(FULL)
        records[3]["openwrtVersion"] = "99.99"
        directory = self.evidence_tree(records)
        with self.assertRaises(ValueError):
            check_zig_probe_rows.check(directory, fixture.COMMIT)

    def test_apk_sdk_coordinates_are_shell_safe(self):
        values = apk_sdk()
        self.assertEqual(set(values), {"release", "target", "subtarget", "prefix"})
        self.assertRegex(values["release"], r"^[0-9]+\.[0-9]+\.[0-9]+$")
        for key, value in values.items():
            self.assertNotRegex(value, r"[^A-Za-z0-9._-]", key)

    def test_matrix_covers_the_registry(self):
        matrix = probe_matrix()
        self.assertEqual(len(matrix["include"]), FULL)
        for row in matrix["include"]:
            self.assertTrue(row["zig_target"].endswith("-linux-musl") or
                            row["zig_target"].endswith("-musleabihf"))


if __name__ == "__main__":
    unittest.main()
