"""Pipeline tests for the Zig profile: record assembly and scope rules."""
import copy
import unittest

from scripts.build_qualification import assemble_zig
from zig_fixture import ROOT
try:
    from .zig_fixture import build_records, registry_identities
except ImportError:
    from zig_fixture import build_records, registry_identities


class ZigAssemblyTests(unittest.TestCase):
    def test_partial_matrix_is_a_profile_poc_and_never_release_eligible(self):
        result = assemble_zig(build_records(2), "f" * 40, 7, 1)
        self.assertEqual(result["schemaVersion"], 5)
        self.assertEqual(result["matrix"]["scope"], "poc")
        self.assertEqual(result["qualificationState"], "profile-poc")
        self.assertFalse(result["releaseEligible"])
        self.assertEqual(result["package"]["payloadSource"][0]["path"], "docs/zig-feasibility/probe/runtime_probe.zig")

    def test_full_matrix_becomes_automated_qualification(self):
        result = assemble_zig(build_records(12), "f" * 40, 7, 1)
        self.assertEqual(result["matrix"]["scope"], "full")
        self.assertEqual(result["qualificationState"], "automated-qualification")
        self.assertTrue(result["releaseEligible"])

    def test_full_matrix_requires_byte_identical_rebuilds(self):
        records = build_records(12)
        for record in records:
            record["reproducibility"] = {"checked": False}
        with self.assertRaisesRegex(ValueError, "byte-identical"):
            assemble_zig(records, "f" * 40, 7, 1)

    def test_duplicate_targets_are_rejected(self):
        records = build_records(2)
        records.append(copy.deepcopy(records[0]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            assemble_zig(records, "f" * 40, 7, 1)

    def test_mixed_profiles_are_rejected(self):
        records = build_records(2)
        records[1]["buildProfile"] = "zig+wasmtime"
        with self.assertRaisesRegex(ValueError, "mixed"):
            assemble_zig(records, "f" * 40, 7, 1)

    def test_local_run_clears_run_identity(self):
        result = assemble_zig(build_records(2), "f" * 40, "local-1", 1, local=True)
        self.assertIsNone(result["runId"])
        self.assertEqual(result["localRunId"], "local-1")
        self.assertFalse(result["releaseEligible"])

    def test_pinned_toolchain_metadata_is_complete(self):
        import json
        meta = json.loads((ROOT / "metadata/zig-toolchain.json").read_text())
        self.assertEqual(meta["toolchain"]["version"], "0.17.1")
        for archive in meta["toolchain"]["archives"].values():
            self.assertRegex(archive["sha256"], r"^[a-f0-9]{64}$")
        self.assertEqual(meta["targets"]["x86_64-unknown-linux-musl"], "x86_64-linux-musl")
        self.assertEqual(meta["targets"]["armv7-unknown-linux-musleabihf"], "armv7-linux-musleabihf")

    def test_registry_identities_are_stable(self):
        self.assertEqual(len(registry_identities()), 12)


if __name__ == "__main__":
    unittest.main()
