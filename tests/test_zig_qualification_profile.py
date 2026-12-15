"""Experimental Zig probe evidence: isolation, trust root and negatives.

The important property is that a *passing* schema 5 verification can never
mean "the Runtime is qualified": the probe keeps its own package identity,
the evidence is always releaseEligible=false, and the signing key is only
trusted through an independent pin.
"""
import argparse
import copy
import json
import tempfile
import unittest
from pathlib import Path

from scripts.qualification_attestation import LOCAL_KEY_SOURCE, generate_key, sign
from scripts.verify_qualification import _reject_duplicate_keys, verify, zig_target

try:
    from tests import zig_fixture as fixture
except ImportError:
    import zig_fixture as fixture

KEYS = {}


def signing_keys():
    if not KEYS:
        directory = tempfile.mkdtemp(prefix="rill-test-keys-")
        KEYS.update(generate_key(Path(directory), "openssl"))
    return KEYS


def attested(data, key_source=LOCAL_KEY_SOURCE, keys=None):
    data = copy.deepcopy(data)
    keys = keys or signing_keys()
    data["attestation"] = sign(data, keys["private"], keys["public"], "openssl", key_source)
    return data


def arguments(**overrides):
    values = dict(package_commit=None, version=None, release=None,
                  upstream_repository=None, upstream_tag=None, upstream_commit=None,
                  openwrt_version=None, package_arch=None, pkgtype=None,
                  channel="stable", artifacts_dir=None, apk="apk",
                  allow_local_test_key=True, allow_legacy_stable=False,
                  require_full_matrix=False, require_rebuild=False, require_execution=False,
                  trust_store=None, checkout_head=None)
    values.update(overrides)
    return argparse.Namespace(**values)


class ProbeEvidenceTests(unittest.TestCase):
    def assertPasses(self, data, **kwargs):
        self.assertEqual(verify(data, arguments(**kwargs)), [])

    def assertFails(self, data, fragment, **kwargs):
        errors = verify(data, arguments(**kwargs))
        self.assertTrue(any(fragment in error for error in errors), errors)

    def test_signed_poc_evidence_passes_but_is_never_release_eligible(self):
        data = attested(fixture.evidence_doc())
        self.assertPasses(data)
        self.assertIs(data["releaseEligible"], False)
        self.assertEqual(data["qualificationState"], "experimental-probe")

    def test_full_matrix_stays_experimental(self):
        data = attested(fixture.evidence_doc(full=True))
        self.assertPasses(data, require_full_matrix=True)
        self.assertEqual(data["matrix"]["scope"], "full")
        self.assertIs(data["releaseEligible"], False)

    def test_full_matrix_gate_rejects_partial_evidence(self):
        self.assertFails(attested(fixture.evidence_doc()), "full registry matrix",
                         require_full_matrix=True)

    def test_release_eligible_probe_is_rejected(self):
        data = attested(fixture.evidence_doc())
        data["releaseEligible"] = True
        self.assertFails(data, "cannot be release eligible")

    def test_automated_qualification_state_is_rejected(self):
        data = attested(fixture.evidence_doc())
        data["qualificationState"] = "automated-qualification"
        self.assertFails(data, "qualificationState=experimental-probe")

    def test_stable_package_identity_cannot_be_claimed(self):
        for mutate, fragment in (
            (lambda data: data["package"].__setitem__("name", "rill-runtime"), "isolated Zig probe"),
            (lambda data: data["package"].__setitem__("binary", "/usr/bin/rill-runtime"), "isolated probe path"),
            (lambda data: data["package"].__setitem__("recipe", "package/rill-runtime/Makefile"), "recipe"),
            (lambda data: data["package"].__setitem__("version", "1.5.6"), "version namespace"),
        ):
            data = attested(fixture.evidence_doc())
            mutate(data)
            self.assertFails(data, fragment)

    def test_runtime_capability_must_not_be_claimed(self):
        for mutate, fragment in (
            (lambda data: data["build"].__setitem__("defaultFeatures", True), "default feature set"),
            (lambda data: data["build"]["runtimeFeatures"].append("bandit"), "runtimeFeatures"),
            (lambda data: data["build"]["runtimeFeatures"].append("wasm"), "runtimeFeatures"),
            (lambda data: data["build"].__setitem__("wasmEngine", {"engine": "wasmtime v49.0.6"}), "WASM engine"),
            (lambda data: data["build"].__setitem__("profile", "zig+wasmtime"), "build.profile"),
        ):
            data = attested(fixture.evidence_doc())
            mutate(data)
            self.assertFails(data, fragment)

    def test_wasmtime_profile_is_refused_outright(self):
        data = attested(fixture.evidence_doc())
        data["buildProfile"] = "zig+wasmtime"
        self.assertFails(data, "not qualified")

    def test_pinned_toolchain_and_archive_are_enforced(self):
        for path, value, fragment in (
            (("zig", "version"), "master", "pinned release"),
            (("zig", "version"), "0.16.0", "pinned toolchain"),
            (("zig", "archiveSha256"), "0" * 64, "pinned compiler archive"),
            (("zig", "compilerSha256"), "not-a-digest", "compilerSha256"),
            (("inputs", "optimize"), "-O3", "optimize"),
            (("inputs", "linkMode"), "glibc", "linkMode"),
        ):
            data = attested(fixture.evidence_doc())
            section = data["build"][path[0]]
            section[path[1]] = value
            self.assertFails(data, fragment)

    def test_committed_build_inputs_are_bound_by_digest(self):
        data = attested(fixture.evidence_doc())
        data["build"]["inputs"]["buildParams"]["sha256"] = "0" * 64
        self.assertFails(data, "build.inputs.buildParams differs")
        data = attested(fixture.evidence_doc())
        data["build"]["inputs"]["recipe"]["sha256"] = "0" * 64
        self.assertFails(data, "build.inputs.recipe differs")
        data = attested(fixture.evidence_doc())
        data["build"]["inputs"]["recipe"]["path"] = "package/rill-runtime/Makefile"
        self.assertFails(data, "does not name the committed file")

    def test_payload_source_must_be_the_real_import_closure(self):
        data = attested(fixture.evidence_doc())
        data["package"]["payloadSource"][0]["sha256"] = "0" * 64
        self.assertFails(data, "payloadSource differs")
        data = attested(fixture.evidence_doc())
        data["package"]["payloadSource"] = []
        self.assertFails(data, "payloadSource")
        data = attested(fixture.evidence_doc())
        data["package"]["payloadSource"].append({"path": "docs/zig-feasibility/probe/wasmtime_c.zig",
                                                 "sha256": "0" * 64})
        self.assertFails(data, "complete imported source closure")

    def test_formal_runtime_pin_must_match_the_commit(self):
        data = attested(fixture.evidence_doc())
        data["formalRuntime"]["upstreamCommit"] = "0" * 40
        self.assertFails(data, "upstream commit")
        data = attested(fixture.evidence_doc())
        data["formalRuntime"]["metadata"]["sha256"] = "0" * 64
        self.assertFails(data, "committed pin")
        data = attested(fixture.evidence_doc())
        data["formalRuntime"]["packageRelease"] = 11
        self.assertFails(data, "package version")

    def test_run_and_checkout_identity_are_bound(self):
        data = attested(fixture.evidence_doc())
        data["run"]["commit"] = "0" * 40
        self.assertFails(data, "run commit differs")
        data = attested(fixture.evidence_doc())
        self.assertFails(data, "checked out candidate", checkout_head="a" * 40)
        self.assertFails(attested(fixture.evidence_doc()), "package commit mismatch",
                         package_commit="a" * 40)
        data = attested(fixture.evidence_doc())
        data["run"]["workflow"] = ".github/workflows/qualify.yml"
        self.assertFails(data, "Zig probe gate")

    def test_matrix_must_match_the_registry(self):
        data = attested(fixture.evidence_doc())
        data["matrix"]["targets"].append({
            "openwrtVersion": "24.10.8", "target": "unknown", "subtarget": "x",
            "packageArch": "mips", "pkgtype": "ipk"})
        self.assertFails(data, "unknown target")
        data = attested(fixture.evidence_doc())
        data["matrix"]["scope"] = "full"
        self.assertFails(data, "full matrix must equal the registry")

    def test_artifact_must_be_the_isolated_probe_package(self):
        data = attested(fixture.evidence_doc())
        data["targets"][0]["artifact"] = "rill-runtime_1.5.6-r12_x86_64.ipk"
        self.assertFails(data, "isolated probe package")
        data = attested(fixture.evidence_doc())
        data["targets"][0]["packageMetadata"]["name"] = "rill-runtime"
        self.assertFails(data, "package metadata mismatch")

    def test_elf_and_loader_identity_is_enforced(self):
        data = attested(fixture.evidence_doc())
        data["targets"][0]["interpreter"] = "/lib/ld-musl-aarch64.so.1"
        self.assertFails(data, "ELF loader identity mismatch")
        data = attested(fixture.evidence_doc())
        data["targets"][0]["zigTarget"] = "x86_64-linux-gnu"
        self.assertFails(data, "Zig target triple mismatch")

    def test_rebuild_evidence_is_required_and_bound(self):
        data = attested(fixture.evidence_doc())
        data["targets"][0]["reproducibility"] = {"checked": False}
        self.assertFails(data, "byte-identical independent rebuilds", require_rebuild=True)
        data = attested(fixture.evidence_doc())
        data["targets"][0]["reproducibility"]["rebuiltBinarySha256"] = "0" * 64
        self.assertFails(data, "not bound to the target binary")

    def test_execution_evidence_is_required_and_negative_paths_must_fail(self):
        data = attested(fixture.evidence_doc())
        data["targets"][0]["probeRun"] = None
        self.assertFails(data, "executed from the built package", require_execution=True)
        data = attested(fixture.evidence_doc())
        data["targets"][0]["probeRun"]["missingFileExitCode"] = 0
        self.assertFails(data, "unreadable input")
        data = attested(fixture.evidence_doc())
        data["targets"][0]["probeRun"]["binarySha256"] = "0" * 64
        self.assertFails(data, "different binary")
        data = attested(fixture.evidence_doc())
        data["targets"][0]["probeRun"]["mode"] = "qemu-arm"
        self.assertFails(data, "execution mode")


class AttestationTrustTests(unittest.TestCase):
    def assertFails(self, data, fragment, **kwargs):
        errors = verify(data, arguments(**kwargs))
        self.assertTrue(any(fragment in error for error in errors), errors)

    def test_missing_attestation_is_rejected(self):
        self.assertFails(fixture.evidence_doc(), "must carry an attestation block")

    def test_rewritten_evidence_breaks_the_signature(self):
        data = attested(fixture.evidence_doc())
        data["targets"][0]["binarySha256"] = "0" * 64
        self.assertFails(data, "signature does not cover")

    def test_local_key_requires_explicit_opt_in(self):
        self.assertFails(attested(fixture.evidence_doc()), "local test signing key",
                         allow_local_test_key=False)

    def test_self_generated_external_key_is_not_a_trust_root(self):
        # The evidence names its own public key and calls it external; that
        # claim must not be enough to trust it.
        data = attested(fixture.evidence_doc(), key_source="external")
        self.assertFails(data, "no trusted production qualification key")

    def test_pinned_external_key_is_accepted_and_still_not_release_eligible(self):
        keys = generate_key(Path(tempfile.mkdtemp(prefix="rill-test-external-")), "openssl")
        import hashlib
        fingerprint = hashlib.sha256(keys["public"].read_bytes()).hexdigest()
        store = Path(tempfile.mkdtemp(prefix="rill-trust-store-")) / "trust.json"
        store.write_text(json.dumps({"schemaVersion": 1,
                                     "production": {"configured": True,
                                                    "keys": [{"name": "test",
                                                              "tool": "openssl",
                                                              "publicKeySha256": fingerprint}]}}))
        data = attested(fixture.evidence_doc(), key_source="external", keys=keys)
        self.assertEqual(verify(data, arguments(allow_local_test_key=False, trust_store=store)), [])
        mismatched = json.loads(store.read_text())
        mismatched["production"]["keys"][0]["publicKeySha256"] = "0" * 64
        store.write_text(json.dumps(mismatched))
        self.assertFails(data, "not in the production trust store", trust_store=store)

    def test_unconfigured_trust_store_cannot_be_overridden_by_the_evidence(self):
        store = Path(tempfile.mkdtemp(prefix="rill-trust-empty-")) / "trust.json"
        store.write_text(json.dumps({"schemaVersion": 1,
                                     "production": {"configured": False, "keys": []}}))
        data = attested(fixture.evidence_doc(), key_source="external")
        self.assertFails(data, "no trusted production qualification key", trust_store=store)

    def test_unknown_tool_and_algorithm_are_rejected(self):
        data = attested(fixture.evidence_doc())
        data["attestation"]["tool"] = "gpg"
        self.assertFails(data, "not allowlisted")
        data = attested(fixture.evidence_doc())
        data["attestation"]["algorithm"] = "rsa"
        self.assertFails(data, "not ed25519")
        data = attested(fixture.evidence_doc())
        data["attestation"]["signature"] = "%%%"
        self.assertFails(data, "not base64")

    def test_duplicate_json_keys_are_rejected(self):
        with self.assertRaises(ValueError):
            json.loads('{"schemaVersion": 5, "schemaVersion": 5}',
                       object_pairs_hook=_reject_duplicate_keys)

    def test_unknown_schema_and_rust_dispatch_are_unchanged(self):
        errors = verify({"schemaVersion": 4}, arguments())
        self.assertTrue(any("target evidence missing" in error for error in errors), errors)
        errors = verify({"schemaVersion": 6, "buildProfile": "zig"}, arguments())
        self.assertIn("unsupported schemaVersion=6", errors)


class ZigTargetTests(unittest.TestCase):
    def test_triple_mapping_covers_registry_arches(self):
        self.assertEqual(zig_target("x86_64-unknown-linux-musl"), "x86_64-linux-musl")
        self.assertEqual(zig_target("aarch64-unknown-linux-musl"), "aarch64-linux-musl")
        self.assertEqual(zig_target("armv7-unknown-linux-musleabihf"), "arm-linux-musleabihf")
        with self.assertRaises(ValueError):
            zig_target("x86_64-linux-musl")


if __name__ == "__main__":
    unittest.main()
