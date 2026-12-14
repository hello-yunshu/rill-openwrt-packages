"""Zig qualification profile tests: coexistence with the Rust profile.

The Rust profile (schema 3/4) stays untouched. Schema 5 adds an explicit Zig
build profile whose engine evidence is still Rust-owned whenever the WASM
sandbox is kept.
"""
import argparse
import copy
import hashlib
import tempfile
import unittest
from pathlib import Path

from scripts.openwrt_targets import entries
from scripts.qualification_attestation import LOCAL_KEY_SOURCE, generate_key, sign
from scripts.verify_qualification import verify, zig_target

ROOT = Path(__file__).resolve().parents[1]
PROBE = "docs/zig-feasibility/probe/runtime_probe.zig"

ZIG_VERSION = "0.17.1"
KEYS = {}


def signing_keys():
    if not KEYS:
        directory = tempfile.mkdtemp(prefix="rill-test-keys-")
        KEYS.update(generate_key(Path(directory), "openssl"))
    return KEYS


def attested(data):
    data = copy.deepcopy(data)
    keys = signing_keys()
    data["attestation"] = sign(data, keys["private"], keys["public"], "openssl", LOCAL_KEY_SOURCE)
    return data


def arguments(**overrides):
    values = dict(package_commit=None, version=None, release=None,
                  upstream_repository=None, upstream_tag=None, upstream_commit=None,
                  openwrt_version=None, package_arch=None, pkgtype=None,
                  channel="stable", allow_profile_poc=True, artifacts_dir=None, apk="apk",
                  allow_local_key=True)
    values.update(overrides)
    return argparse.Namespace(**values)


def registry_rows(architectures=("x86_64", "aarch64_generic")):
    by_arch = {item["packageArch"]: item for item in entries() if item["pkgtype"] == "ipk"}
    selected = [by_arch[arch] for arch in architectures]
    return selected


def target_row(item, index):
    arm = item["packageArch"] == "arm_cortex-a7_neon-vfpv4"
    loader = item.get("elfInterpreter") or (
        "/lib/ld-musl-x86_64.so.1" if item["packageArch"] == "x86_64" else "/lib/ld-musl-aarch64.so.1")
    return {
        **{key: item[key] for key in ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")},
        "artifact": f"rill-runtime-v{item['openwrtVersion']}-{item['packageArch']}.ipk",
        "sha256": "d" * 64, "binarySha256": "e" * 64, "binarySize": 190000 + index,
        "qualificationState": "PASS", "binary": "/usr/bin/rill-runtime",
        "zigTarget": zig_target(item["rustTarget"]),
        "interpreter": loader, "elfClass": "ELF32" if arm else "ELF64",
        "elfMachine": item["elfMachine"], "elfABI": item.get("elfABI"), "endianness": "little",
        "sdk": {"openwrtVersion": item["openwrtVersion"], "archiveSha256": "a" * 64,
                "configurationLogSha256": "b" * 64},
        "packageMetadata": {"name": "rill-runtime", "version": "1.5.6-r1",
                            "architecture": item["packageArch"], "conflicts": ["rill-runtime-preview"]},
    }


def zig_evidence(profile="zig", runtime_features=("bandit",)):
    rows = [target_row(item, index) for index, item in enumerate(registry_rows())]
    build = {
        "profile": profile,
        "zig": {"version": ZIG_VERSION, "optimize": "ReleaseSmall", "linkMode": "dynamic-musl"},
        "defaultFeatures": True,
        "runtimeFeatures": list(runtime_features),
        "dependencies": {"thirdParty": [], "engine": None},
        "wasmEngine": None,
    }
    if profile == "zig+wasmtime":
        build["runtimeFeatures"] = ["bandit", "wasm"]
        build["dependencies"]["engine"] = "wasmtime-c-api"
        build["wasmEngine"] = {
            "engine": "wasmtime v49.0.6",
            "features": ["component-model", "runtime", "cranelift"],
            "source": "prebuilt-release",
            "asset": {"url": "https://github.com/bytecodealliance/wasmtime/releases/download/v49.0.6/wasmtime-v49.0.6-x86_64-musl-c-api.tar.xz",
                      "sha256": "c" * 64},
        }
    return {
        "schemaVersion": 5, "buildProfile": profile,
        "qualificationState": "profile-poc", "releaseEligible": False,
        "packageCommit": "f" * 40, "runId": None, "runAttempt": None,
        "package": {"name": "rill-runtime", "recipe": "package/rill-runtime/Makefile",
                    "binary": "/usr/bin/rill-runtime", "version": "1.5.6", "release": 1,
                    "payloadSource": [{"path": PROBE, "sha256": hashlib.sha256((ROOT / PROBE).read_bytes()).hexdigest()}]},
        "upstream": {"repository": "hello-yunshu/rill-ml", "version": "1.5.6",
                     "commit": "a2fb93a46938cbce05696c113876ab00d5c80702",
                     "tag": "stable-main-a2fb93a", "sourceType": "immutable-git-commit",
                     "sourcePatches": []},
        "matrix": {"registry": "metadata/openwrt-targets.json", "scope": "poc",
                   "targets": [{key: item[key] for key in ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")} for item in registry_rows()]},
        "build": build, "targets": rows,
    }


class ZigProfileTests(unittest.TestCase):
    def assertPasses(self, data, **kwargs):
        self.assertEqual(verify(attested(data), arguments(**kwargs)), [])

    def assertFails(self, data, fragment, **kwargs):
        errors = verify(attested(data), arguments(**kwargs))
        self.assertTrue(any(fragment in error for error in errors), errors)

    def test_zig_profile_poc_passes_with_explicit_flag(self):
        self.assertPasses(zig_evidence())

    def test_zig_profile_poc_requires_explicit_flag(self):
        self.assertFails(zig_evidence(), "--allow-profile-poc", allow_profile_poc=False)

    def test_zig_profile_rejects_release_eligible_partial_matrix(self):
        data = zig_evidence()
        data["releaseEligible"] = True
        data["qualificationState"] = "automated-qualification"
        data["runId"] = 1
        data["runAttempt"] = 1
        self.assertFails(data, "poc matrix cannot be release eligible")

    def test_zig_profile_full_matrix_must_equal_registry(self):
        data = zig_evidence()
        data["matrix"]["scope"] = "full"
        self.assertFails(data, "full matrix must equal the registry")

    def test_zig_profile_requires_pinned_toolchain_and_optimize_mode(self):
        for key, value, fragment in (("version", "master", "build.zig.version"),
                                     ("optimize", "-O3", "build.zig.optimize"),
                                     ("linkMode", "glibc", "build.zig.linkMode")):
            data = zig_evidence()
            data["build"]["zig"][key] = value
            self.assertFails(data, fragment)

    def test_zig_profile_hides_no_engine_without_wasm(self):
        data = zig_evidence(profile="zig+wasmtime")
        data["build"]["wasmEngine"] = None
        self.assertFails(data, "wasm engine provenance missing")

    def test_zig_profile_prebuilt_engine_needs_official_asset_identity(self):
        data = zig_evidence(profile="zig+wasmtime")
        data["build"]["wasmEngine"]["asset"]["sha256"] = "not-a-digest"
        self.assertFails(data, "prebuilt engine requires its asset SHA-256")
        data = zig_evidence(profile="zig+wasmtime")
        data["build"]["wasmEngine"]["asset"]["url"] = "https://example.invalid/wasmtime.tar.xz"
        self.assertFails(data, "official Wasmtime release")

    def test_zig_profile_cargo_engine_keeps_rust_evidence(self):
        """Keeping WASM means the engine still needs Rust toolchain/lock/audit."""
        data = zig_evidence(profile="zig+wasmtime")
        engine = data["build"]["wasmEngine"]
        engine["source"] = "cargo-build"
        self.assertFails(data, "Rust toolchain identity")
        engine["rust"] = {"toolchain": "1.96.0", "lockSha256": "9" * 64,
                          "audit": {"vulnerabilityCount": 0, "warnings": {}, "ignoredAdvisories": []}}
        self.assertFails(data, "advisory database identity")
        engine["rust"]["audit"]["database"] = {"last-commit": "8" * 40, "last-updated": "2026-12-14T00:00:00Z"}
        self.assertPasses(data)

    def test_zig_profile_rejects_engine_feature_drift(self):
        data = zig_evidence(profile="zig+wasmtime")
        data["build"]["wasmEngine"]["features"] = ["component-model", "runtime", "cranelift", "component-model-async"]
        self.assertFails(data, "feature boundary")

    def test_zig_profile_rejects_wrong_triple(self):
        data = zig_evidence()
        data["targets"][0]["zigTarget"] = "x86_64-linux-gnu"
        self.assertFails(data, "Zig target triple mismatch")

    def test_zig_profile_rejects_wrong_loader(self):
        data = zig_evidence()
        data["targets"][0]["interpreter"] = "/lib/ld-musl-aarch64.so.1"
        self.assertFails(data, "ELF loader identity mismatch")

    def test_zig_profile_rejects_target_outside_declared_matrix(self):
        data = zig_evidence()
        extra = registry_rows(("aarch64_cortex-a53",))[0]
        data["targets"].append(target_row(extra, 5))
        self.assertFails(data, "differs from the declared matrix")

    def test_zig_profile_inspects_real_bytes_when_requested(self):
        data = zig_evidence()
        data["targets"][0]["sha256"] = "0" * 64
        errors = verify(data, arguments(artifacts_dir=Path("/nonexistent-rill-artifacts")))
        self.assertTrue(any("actual artifact inspection failed" in error for error in errors), errors)

    def test_zig_profile_32_bit_target_requires_pulley_engine(self):
        # The pinned Wasmtime release set has no armv7-musl C API, so a 32-bit
        # matrix row can only claim WASM support through the portable engine.
        data = zig_evidence("zig+wasmtime")
        selected = registry_rows(("x86_64", "arm_cortex-a7_neon-vfpv4"))
        data["targets"] = [target_row(item, index) for index, item in enumerate(selected)]
        data["matrix"]["targets"] = [
            {key: row[key] for key in ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")}
            for row in data["targets"]]
        self.assertFails(data, "32-bit matrix target requires the pulley portable engine feature")
        data["build"]["wasmEngine"]["features"].append("pulley")
        self.assertPasses(data)

    def test_zig_profile_apk_rows_may_share_a_basename(self):
        # OpenWrt APKs carry the architecture in their directory, so the same
        # file name appears once per target; uniqueness is per (pkgtype, arch).
        data = zig_evidence()
        apk = [item for item in entries() if item["pkgtype"] == "apk"
               and item["packageArch"] in ("x86_64", "aarch64_generic")]
        rows = []
        for index, item in enumerate(apk):
            row = target_row(item, index)
            row["artifact"] = "rill-runtime-1.5.6-r11.apk"
            rows.append(row)
        data["targets"] = rows
        data["matrix"]["targets"] = [
            {key: row[key] for key in ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")}
            for row in rows]
        self.assertPasses(data)
        data["targets"][1] = dict(data["targets"][0])
        self.assertFails(data, "invalid/duplicate artifact")

    def test_zig_triple_mapping_covers_registry_arches(self):
        self.assertEqual(zig_target("x86_64-unknown-linux-musl"), "x86_64-linux-musl")
        self.assertEqual(zig_target("aarch64-unknown-linux-musl"), "aarch64-linux-musl")
        self.assertEqual(zig_target("armv7-unknown-linux-musleabihf"), "arm-linux-musleabihf")
        with self.assertRaises(ValueError):
            zig_target("x86_64-linux-musl")


class ZigAttestationTests(unittest.TestCase):
    def assertFails(self, data, fragment, **kwargs):
        errors = verify(data, arguments(**kwargs))
        self.assertTrue(any(fragment in error for error in errors), errors)

    def test_missing_attestation_is_rejected(self):
        self.assertFails(zig_evidence(), "must carry an attestation block")

    def test_rewritten_profile_or_payload_breaks_the_signature(self):
        for mutate in (lambda data: data["build"].__setitem__("profile", "zig+wasmtime"),
                       lambda data: data["targets"][0].__setitem__("binarySha256", "0" * 64),
                       lambda data: data["build"].__setitem__("wasmEngine", {"engine": "wasmtime v49.0.6"})):
            data = attested(zig_evidence())
            mutate(data)
            self.assertFails(data, "attestation signature does not cover the current evidence")

    def test_local_key_needs_explicit_opt_in(self):
        self.assertFails(attested(zig_evidence()), "local test signing key", allow_local_key=False)

    def test_unsigned_handwritten_evidence_cannot_pass(self):
        data = zig_evidence()
        data["attestation"] = {"algorithm": "ed25519", "canonicalization": "json-sorted-compact-utf8-excluding-attestation",
                               "publicKey": "x", "publicKeySha256": "0" * 64, "signature": "AA==", "keySource": "external"}
        self.assertFails(data, "attestation signature does not cover")


class RustProfileCoexistenceTests(unittest.TestCase):
    def test_schema_four_still_takes_the_rust_path(self):
        data = {"schemaVersion": 4}
        errors = verify(data, arguments())
        self.assertTrue(any("target evidence missing" in error for error in errors), errors)

    def test_unknown_schema_is_not_silently_accepted(self):
        errors = verify({"schemaVersion": 5, "buildProfile": "unknown"}, arguments())
        self.assertIn("buildProfile must be zig or zig+wasmtime", errors)

    def test_rust_fixture_unaffected_by_zig_dispatch(self):
        # A Rust-shaped schema 4 fixture missing the Zig fields must never be
        # routed through the Zig verifier.
        data = {"schemaVersion": 4, "package": {"name": "rill-runtime"}}
        errors = verify(data, arguments())
        self.assertTrue(any("target evidence missing" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
