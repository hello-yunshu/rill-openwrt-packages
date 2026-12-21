"""Assembly tests for experimental Zig probe evidence.

Assembly must keep two promises: the evidence is signed, and it is never
release eligible no matter how complete the matrix is.
"""
import argparse
import copy
import json
import tempfile
import unittest
from pathlib import Path

from scripts.build_qualification import assemble_zig
from scripts.qualification_attestation import LOCAL_KEY_SOURCE, generate_key, sign
from scripts.verify_qualification import verify
from scripts.zig_probe_profile import identity, load_params, source_closure

try:
    from tests import zig_fixture as fixture
except ImportError:
    import zig_fixture as fixture

ROOT = fixture.ROOT
FULL = len(fixture.registry_identities())
KEYS = {}


def signing_keys():
    if not KEYS:
        KEYS.update(generate_key(Path(tempfile.mkdtemp(prefix="rill-test-keys-")), "openssl"))
    return KEYS


def arguments(**overrides):
    values = dict(channel="stable", package_commit=None, version=None, release=None,
                  upstream_repository=None, upstream_tag=None, upstream_commit=None,
                  openwrt_version=None, package_arch=None, pkgtype=None, artifacts_dir=None,
                  apk="apk", allow_local_test_key=True, require_full_matrix=True,
                  require_rebuild=True, require_execution=True, trust_store=None,
                  checkout_head=None)
    values.update(overrides)
    return argparse.Namespace(**values)


class ZigAssemblyTests(unittest.TestCase):
    def test_partial_matrix_is_a_poc_and_never_release_eligible(self):
        result = assemble_zig(fixture.build_records(2), fixture.COMMIT, 7, 1)
        self.assertEqual(result["schemaVersion"], 5)
        self.assertEqual(result["evidenceKind"], "zig-probe")
        self.assertEqual(result["matrix"]["scope"], "poc")
        self.assertEqual(result["qualificationState"], "experimental-probe")
        self.assertFalse(result["releaseEligible"])
        self.assertEqual(result["package"]["payloadSource"][0]["path"],
                         "docs/zig-feasibility/probe/runtime_probe.zig")

    def test_full_matrix_is_still_experimental(self):
        result = assemble_zig(fixture.build_records(FULL), fixture.COMMIT, 7, 1)
        self.assertEqual(result["matrix"]["scope"], "full")
        self.assertFalse(result["releaseEligible"])
        self.assertEqual(result["qualificationState"], "experimental-probe")

    def test_assembled_evidence_verifies_and_is_signed(self):
        keys = signing_keys()
        result = assemble_zig(fixture.build_records(FULL), fixture.COMMIT, 7, 1)
        result["attestation"] = sign(result, keys["private"], keys["public"], "openssl", LOCAL_KEY_SOURCE)
        self.assertEqual(verify(result, arguments()), [])

    def test_every_target_needs_two_byte_identical_rebuilds(self):
        records = fixture.build_records(2)
        records[0]["reproducibility"] = {"checked": False}
        with self.assertRaisesRegex(ValueError, "two byte-identical"):
            assemble_zig(records, fixture.COMMIT, 7, 1)

    def test_rebuild_digests_must_match_the_packaged_binary(self):
        records = fixture.build_records(2)
        records[0]["reproducibility"] = {**records[0]["reproducibility"],
                                         "rebuiltBinarySha256": "0" * 64}
        with self.assertRaisesRegex(ValueError, "not bound"):
            assemble_zig(records, fixture.COMMIT, 7, 1)

    def test_records_from_another_commit_are_rejected(self):
        records = fixture.build_records(2)
        records[0]["packageCommit"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "different commit"):
            assemble_zig(records, fixture.COMMIT, 7, 1)

    def test_duplicate_targets_are_rejected(self):
        records = fixture.build_records(2)
        records.append(copy.deepcopy(records[0]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            assemble_zig(records, fixture.COMMIT, 7, 1)

    def test_mixed_profiles_are_rejected(self):
        records = fixture.build_records(2)
        records[1]["buildProfile"] = "zig+wasmtime"
        with self.assertRaisesRegex(ValueError, "only the experimental zig probe"):
            assemble_zig(records, fixture.COMMIT, 7, 1)

    def test_wasm_capability_cannot_be_assembled(self):
        records = fixture.build_records(2)
        for record in records:
            record["build"] = copy.deepcopy(record["build"])
            record["build"]["wasmEngine"] = {"engine": "wasmtime v49.0.6"}
        with self.assertRaisesRegex(ValueError, "WASM engine profile is not qualified"):
            assemble_zig(records, fixture.COMMIT, 7, 1)

    def test_inconsistent_probe_identity_is_rejected(self):
        records = fixture.build_records(2)
        records[1]["package"] = {**records[1]["package"], "name": "rill-runtime"}
        with self.assertRaisesRegex(ValueError, "inconsistent probe package identity"):
            assemble_zig(records, fixture.COMMIT, 7, 1)

    def test_local_run_clears_run_identity_but_stays_experimental(self):
        result = assemble_zig(fixture.build_records(2), fixture.COMMIT, "local-1", 1, local=True)
        self.assertIsNone(result["runId"])
        self.assertEqual(result["localRunId"], "local-1")
        self.assertFalse(result["releaseEligible"])

    def test_full_gate_still_requires_execution_and_rebuild(self):
        keys = signing_keys()
        result = assemble_zig(fixture.build_records(FULL), fixture.COMMIT, 7, 1)
        for row in result["targets"]:
            row["probeRun"] = None
        result["attestation"] = sign(result, keys["private"], keys["public"], "openssl", LOCAL_KEY_SOURCE)
        errors = verify(result, arguments())
        self.assertTrue(any("executed from the built package" in error for error in errors), errors)

    def test_pinned_toolchain_metadata_is_official(self):
        meta = json.loads((ROOT / "metadata/zig-toolchain.json").read_text())
        self.assertEqual(meta["toolchain"]["version"], "0.17.1")
        for archive in meta["toolchain"]["archives"].values():
            self.assertRegex(archive["sha256"], r"^[a-f0-9]{64}$")
        self.assertEqual(meta["targets"]["x86_64-unknown-linux-musl"], "x86_64-linux-musl")
        self.assertEqual(meta["targets"]["armv7-unknown-linux-musleabihf"], "arm-linux-musleabihf")

    def test_build_parameters_describe_an_isolated_probe(self):
        params = load_params(ROOT)
        item = identity(ROOT)
        self.assertNotEqual(item["name"], "rill-runtime")
        self.assertNotEqual(item["binary"], "/usr/bin/rill-runtime")
        self.assertNotEqual(item["version"], "1.5.6")
        self.assertEqual(params["channel"], "experimental")
        self.assertEqual({path.name for path in source_closure(ROOT / "docs/zig-feasibility/probe", item["entry"])},
                         {"runtime_probe.zig"})

    def test_registry_identities_are_stable(self):
        self.assertEqual(len(fixture.registry_identities()), FULL)


if __name__ == "__main__":
    unittest.main()
