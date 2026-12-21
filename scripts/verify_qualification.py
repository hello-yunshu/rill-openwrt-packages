#!/usr/bin/env python3
"""Verify canonical rill-runtime qualification evidence for consumers.

Schema 3/4 is the Stable Rust Runtime contract and stays unchanged. Schema 5
is the *experimental* Zig probe evidence: it is accepted only to prove that
the research pipeline built, packaged and ran a probe, and it can never become
release eligible. Formal consumers (scripts/qualified_runtime_artifacts.py,
release.yml, build_feed_manifest.py) reject schema 5 outright.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
SHA1 = re.compile(r"^[0-9a-fA-F]{40}$")


def verify_v3(data: dict, args: argparse.Namespace) -> list[str]:
    """The single Stable package must cover the exact target registry."""
    try:
        from .openwrt_targets import entries
    except ImportError:
        from openwrt_targets import entries
    errors = []
    if data.get("qualificationState") != "automated-qualification" or data.get("releaseEligible") is not True:
        errors.append("qualification is not release eligible")
    if not SHA1.fullmatch(str(data.get("packageCommit", ""))):
        errors.append("invalid packageCommit")
    for key in ("runId", "runAttempt"):
        if type(data.get(key)) is not int or data[key] <= 0:
            errors.append(f"invalid {key}")
    if args.package_commit and data.get("packageCommit") != args.package_commit:
        errors.append("package commit mismatch")
    identity_keys = ("openwrtVersion", "target", "subtarget", "packageArch", "rustTarget", "pkgtype")
    registry = {tuple(str(item[key]) for key in identity_keys): item for item in entries()}
    artifacts = set()
    for channel in ("stable",):
        package = data.get("package", {})
        upstream = data.get("upstream", {})
        build = data.get("build", {})
        rows = data.get("targets")
        expected_name = "rill-runtime"
        if package.get("name") != expected_name or package.get("recipe") != f"package/{expected_name}/Makefile":
            errors.append(f"{channel}: incorrect package owner/recipe")
        if package.get("binary") != "/usr/bin/rill-runtime":
            errors.append(f"{channel}: incorrect binary path")
        if not re.fullmatch(r"\d+\.\d+\.\d+", str(package.get("version", ""))) or type(package.get("release")) is not int or package["release"] <= 0:
            errors.append(f"{channel}: invalid package version/release")
        if upstream.get("repository") != "hello-yunshu/rill-ml" or upstream.get("version") != package.get("version"):
            errors.append(f"{channel}: source repository/version mismatch")
        # The tag must be derived from this evidence's own immutable commit,
        # not from a hard-coded commit. A fixed tag would turn every upstream
        # pin promotion into a permanent qualification failure: pin_upstream.py
        # advances metadata/rill-runtime.json, but a literal here would still
        # demand the previous commit. release.yml independently binds the
        # metadata tag to its commit at publish time, so this check only needs
        # to prove the evidence is internally consistent and untampered.
        source_commit = str(upstream.get("commit", ""))
        if (
            upstream.get("sourceType") != "immutable-git-commit"
            or upstream.get("tag") != f"stable-main-{source_commit[:7]}"
        ):
            errors.append("stable: immutable upstream source identity mismatch")
        if not SHA1.fullmatch(source_commit):
            errors.append(f"{channel}: invalid source commit")
        if not SHA256.fullmatch(str(build.get("sourceLockSha256", ""))):
            errors.append(f"{channel}: missing source lock digest")
        if not re.fullmatch(r"\d+\.\d+\.\d+", str(build.get("rustToolchain", ""))):
            errors.append(f"{channel}: missing Rust toolchain identity")
        if build.get("defaultFeatures") is not True or "wasm" not in build.get("runtimeFeatures", []):
            errors.append(f"{channel}: full default WASM capability not qualified")
        source_identity=build.get("verifiedSource", {})
        if source_identity.get("baseCommit") != upstream.get("commit") or not SHA1.fullmatch(str(source_identity.get("gitTree", ""))) or not SHA256.fullmatch(str(source_identity.get("patchedTreeSha256", ""))):
            errors.append(f"{channel}: immutable Git tree plus patched source proof missing")
        patches = build.get("sourcePatches", [])
        if not isinstance(patches, list) or patches != upstream.get("sourcePatches", []):
            errors.append(f"{channel}: source patch set differs from upstream/build identity")
        elif any(not isinstance(patch, dict) or patch.get("baseCommit") != upstream.get("commit") or patch.get("patchedSourceLockSha256") != build.get("sourceLockSha256") or not SHA256.fullmatch(str(patch.get("sha256", ""))) for patch in patches):
            errors.append(f"{channel}: invalid source patch/base/lock binding")
        if not isinstance(rows, list):
            errors.append(f"{channel}: target evidence missing")
            continue
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                errors.append(f"{channel}: invalid target object")
                continue
            identity = tuple(str(row.get(key, "")) for key in identity_keys)
            if identity not in registry or identity in seen:
                errors.append(f"{channel}: unknown or duplicate target {identity}")
            seen.add(identity)
            for key in ("sha256", "binarySha256"):
                if not SHA256.fullmatch(str(row.get(key, ""))):
                    errors.append(f"{channel}: missing/invalid {key}")
            artifact = row.get("artifact", "")
            if not isinstance(artifact, str) or Path(artifact).name != artifact or not artifact or artifact in artifacts:
                errors.append(f"{channel}: invalid/duplicate artifact")
            artifacts.add(str(artifact))
            if not str(artifact).endswith('.' + str(row.get("pkgtype", ""))):
                errors.append(f"{channel}: artifact format mismatch")
            if row.get("qualificationState") != "PASS" or row.get("binary") != "/usr/bin/rill-runtime":
                errors.append(f"{channel}: target not qualified")
            target = registry.get(identity, {})
            expected_elf_class = target.get("elfClass", "ELF64")
            if row.get("elfClass") != expected_elf_class or row.get("endianness") != "little" or row.get("elfMachine") != target.get("elfMachine"):
                errors.append(f"{channel}: ELF identity mismatch")
            if target.get("elfABI") and row.get("elfABI") != target.get("elfABI"):
                errors.append(f"{channel}: ELF ABI identity mismatch")
            sdk = row.get("sdk", {})
            if sdk.get("openwrtVersion") != row.get("openwrtVersion") or any(not SHA256.fullmatch(str(sdk.get(key, ""))) for key in ("archiveSha256", "configurationLogSha256")):
                errors.append(f"{channel}: SDK archive/configuration identity missing")
            feeds = sdk.get("feeds", {})
            if set(feeds) != {"base", "packages"} or any(not isinstance(feed, dict) or not SHA1.fullmatch(str(feed.get("commit", ""))) or not feed.get("source") for feed in feeds.values()):
                errors.append(f"{channel}: SDK feed identities missing")
            engine = row.get("resolvedWasmtime", {})
            features = set(engine.get("features", []))
            if not re.fullmatch(r"wasmtime v\d+\.\d+\.\d+", str(engine.get("engine", ""))) or not {"component-model", "runtime", "cranelift", "pulley"} <= features or "component-model-async" in features:
                errors.append(f"{channel}: resolved WASM engine feature boundary missing or changed")
            security = row.get("securityAudit", {})
            if security.get("sourceLockSha256") != build.get("sourceLockSha256") or security.get("vulnerabilityCount") != 0 or security.get("warnings") != {} or security.get("ignoredAdvisories") != []:
                errors.append(f"{channel}: missing or unresolved source security audit")
            database = security.get("database", {})
            if not SHA1.fullmatch(str(database.get("last-commit", ""))) or not database.get("last-updated"):
                errors.append(f"{channel}: missing advisory database identity")
            artifact_dir = getattr(args, "artifacts_dir", None)
            if artifact_dir and isinstance(artifact, str) and artifact and Path(artifact).name == artifact:
                try:
                    try:
                        from .inspect_runtime_package import inspect
                    except ImportError:
                        from inspect_runtime_package import inspect
                    path = Path(artifact_dir) / artifact
                    inspected = inspect(path, expected_name, str(row.get("packageArch", "")),
                        f"{package.get('version')}-r{package.get('release')}", getattr(args, "apk", "apk"))
                    for field in ("sha256", "binarySha256", "elfClass", "endianness", "elfMachine", "elfABI", "interpreter", "packageMetadata"):
                        if inspected.get(field) != row.get(field):
                            errors.append(f"{channel}: actual artifact {field} differs from evidence")
                except (OSError, ValueError, KeyError) as error:
                    errors.append(f"{channel}: actual artifact inspection failed: {error}")
            expected_loader = target.get("elfInterpreter") or ("/lib/ld-musl-x86_64.so.1" if row.get("packageArch") == "x86_64" else "/lib/ld-musl-aarch64.so.1")
            if row.get("interpreter") != expected_loader:
                errors.append(f"{channel}: ELF loader identity mismatch")
            actual = row.get("packageMetadata", {})
            expected_version = f"{package.get('version')}-r{package.get('release')}"
            expected_conflicts = ["rill-runtime-preview"]
            if actual.get("name") != expected_name or actual.get("architecture") != row.get("packageArch") or actual.get("version") != expected_version or actual.get("conflicts") != expected_conflicts:
                errors.append(f"{channel}: actual package metadata mismatch")
        if seen != set(registry):
            errors.append(f"{channel}: target set differs from registry")
    selected = data.get("package", {})
    for key, expected in (("version", args.version), ("release", args.release)):
        if expected and str(selected.get(key)) != str(expected):
            errors.append(f"selected channel {key} mismatch")
    selected_upstream = data.get("upstream", {})
    for key, expected in (("repository", args.upstream_repository), ("tag", args.upstream_tag), ("commit", args.upstream_commit)):
        if expected and selected_upstream.get(key) != expected:
            errors.append(f"selected upstream.{key} mismatch")
    if args.openwrt_version or args.package_arch or args.pkgtype:
        rows = data.get("targets", [])
        if not any((not args.openwrt_version or row.get("openwrtVersion") == args.openwrt_version) and (not args.package_arch or row.get("packageArch") == args.package_arch) and (not args.pkgtype or row.get("pkgtype") == args.pkgtype) for row in rows):
            errors.append("no target matches requested identity")
    return errors


PROBE_IDENTITY = ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")


def zig_target(rust_target: str) -> str:
    """Translate an OpenWrt platform triple into the matching Zig triple.

    Zig names 32-bit ARM `arm`, not `armv7`: the CPU level is a `-mcpu` choice
    that is not part of the triple, so the rustc `armv7` prefix does not carry
    over. The Zig 0.17.1 compiler rejects `armv7-...` outright.
    """
    if rust_target == "armv7-unknown-linux-musleabihf":
        return "arm-linux-musleabihf"
    if rust_target.endswith("-unknown-linux-musl"):
        return rust_target[: -len("-unknown-linux-musl")] + "-linux-musl"
    if rust_target.endswith("-unknown-linux-musleabihf"):
        return rust_target[: -len("-unknown-linux-musleabihf")] + "-linux-musleabihf"
    raise ValueError("unsupported Zig target mapping: " + rust_target)


def _probe_modules():
    try:
        from . import zig_probe_profile as profile
    except ImportError:
        import zig_probe_profile as profile
    return profile


def verify_zig_v5(data: dict, args: argparse.Namespace) -> list[str]:
    """Verify experimental Zig probe evidence.

    Every check here is chosen so that a passing result says exactly one
    thing: this commit built the real probe package for the registered
    targets from the committed inputs, and the package bytes and the executed
    binary match. It deliberately cannot say that the Runtime is qualified.
    """
    try:
        from .openwrt_targets import entries
        from .qualification_attestation import load_trust_store, trust_errors
        from .qualification_attestation import verify as verify_attestation
        from .inspect_zig_probe_package import inspect as inspect_probe
    except ImportError:
        from openwrt_targets import entries
        from qualification_attestation import load_trust_store, trust_errors
        from qualification_attestation import verify as verify_attestation
        from inspect_zig_probe_package import inspect as inspect_probe
    profile = _probe_modules()
    item = profile.identity(ROOT)
    meta = json.loads((ROOT / "metadata/zig-toolchain.json").read_text(encoding="utf-8"))
    errors: list[str] = []

    if data.get("buildProfile") != "zig":
        errors.append("only the experimental zig probe profile exists; a Zig Runtime/WASM profile is not qualified")
    if data.get("evidenceKind") != "zig-probe":
        errors.append("evidenceKind must be zig-probe")
    if data.get("qualificationState") != profile.PROBE_QUALIFICATION_STATE:
        errors.append("Zig probe evidence must declare qualificationState=experimental-probe")
    if data.get("releaseEligible") is not False:
        errors.append("experimental probe evidence cannot be release eligible")
    package = data.get("package", {})
    try:
        profile.assert_probe_package(package, ROOT)
    except ValueError as error:
        errors.append(str(error))
    if package.get("binary") == profile.STABLE_BINARY or package.get("name") == profile.STABLE_PACKAGE_NAME:
        errors.append("experimental probe evidence must not claim the Stable Runtime identity")

    package_commit = str(data.get("packageCommit", ""))
    if not SHA1.fullmatch(package_commit):
        errors.append("invalid packageCommit")
    if getattr(args, "package_commit", None) and package_commit != args.package_commit:
        errors.append("package commit mismatch")
    head = getattr(args, "checkout_head", None)
    if head and package_commit != head:
        errors.append("evidence packageCommit differs from the checked out candidate")
    run = data.get("run")
    if not isinstance(run, dict):
        errors.append("run identity is missing")
        run = {}
    if run.get("workflow") != profile.WORKFLOW_PATH:
        errors.append("run workflow is not the Zig probe gate")
    if run.get("registry") != profile.REGISTRY_PATH:
        errors.append("run registry is not the canonical target registry")
    if run.get("profile") != "zig":
        errors.append("run profile is not the experimental zig probe")
    if run.get("commit") != package_commit:
        errors.append("run commit differs from packageCommit")
    for key in ("runId", "runAttempt"):
        value = data.get(key)
        if type(value) is not int or value <= 0:
            errors.append(f"invalid {key}")
        if run.get(key) is not None and run.get(key) != value:
            errors.append(f"run {key} differs from the evidence {key}")

    build = data.get("build", {})
    if not isinstance(build, dict) or build.get("profile") != "zig":
        errors.append("build.profile is not the experimental zig profile")
        build = build if isinstance(build, dict) else {}
    zig = build.get("zig", {})
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(zig.get("version", ""))):
        errors.append("build.zig.version is not a pinned release")
    elif zig.get("version") != meta["toolchain"]["version"]:
        errors.append("build.zig.version differs from the pinned toolchain")
    archive = meta["toolchain"]["archives"].get("x86_64-linux", {})
    if archive.get("sha256") != zig.get("archiveSha256"):
        errors.append("build.zig.archiveSha256 differs from the pinned compiler archive")
    if not SHA256.fullmatch(str(zig.get("compilerSha256", ""))):
        errors.append("build.zig.compilerSha256 is missing")
    if build.get("defaultFeatures") is not False:
        errors.append("the probe does not implement the Runtime default feature set")
    features = build.get("runtimeFeatures")
    if not isinstance(features, list) or sorted(features) != sorted(profile.PROBE_RUNTIME_FEATURES):
        errors.append("build.runtimeFeatures does not describe the probe's real behaviour")
    if build.get("wasmEngine") not in (None, {}) or build.get("dependencies", {}).get("engine") not in (None, ""):
        errors.append("the WASM engine profile is not qualified and cannot be claimed")
    if build.get("sourcePatches") not in ([], None):
        errors.append("the probe has no source patches")

    inputs = build.get("inputs", {})
    if not isinstance(inputs, dict):
        errors.append("build.inputs is missing")
        inputs = {}
    params_path = ROOT / profile.PARAMS_PATH
    recipe_path = ROOT / profile.RECIPE_PATH
    for label, recorded, path in (
        ("buildParams", inputs.get("buildParams", {}), params_path),
        ("recipe", inputs.get("recipe", {}), recipe_path),
    ):
        if not isinstance(recorded, dict) or recorded.get("path") != str(path.relative_to(ROOT)):
            errors.append(f"build.inputs.{label} does not name the committed file")
            continue
        try:
            if profile.sha256_file(path) != recorded.get("sha256"):
                errors.append(f"build.inputs.{label} differs from the committed file")
        except OSError:
            errors.append(f"build.inputs.{label} is unreadable")
    params = profile.load_params(ROOT)
    for key, expected in (("entry", params["entry"]), ("optimize", params["optimize"]),
                          ("linkMode", params["linkMode"]), ("zigArgs", list(params.get("zigArgs", [])))):
        if inputs.get(key) != expected:
            errors.append(f"build.inputs.{key} differs from the committed build parameters")
    sysroot = inputs.get("sysroot", {})
    if sysroot and (not isinstance(sysroot, dict) or not sysroot.get("toolchain")
                    or not SHA256.fullmatch(str(sysroot.get("identitySha256", "")))):
        errors.append("build.inputs.sysroot identity is missing")

    payload_sources = package.get("payloadSource")
    if not isinstance(payload_sources, list) or not payload_sources:
        errors.append("package.payloadSource must list the compiled Zig sources")
        payload_sources = []
    seen_sources = set()
    for entry in payload_sources:
        path = str(entry.get("path", "")) if isinstance(entry, dict) else ""
        digest = str(entry.get("sha256", "")) if isinstance(entry, dict) else ""
        if not path or Path(path).is_absolute() or ".." in Path(path).parts or path in seen_sources:
            errors.append("invalid payloadSource path")
            continue
        seen_sources.add(path)
        if not SHA256.fullmatch(digest):
            errors.append("payloadSource sha256 is invalid")
            continue
        try:
            if profile.sha256_file(ROOT / path) != digest:
                errors.append(f"payloadSource differs from {path}")
        except OSError:
            errors.append(f"payloadSource is unreadable: {path}")
    try:
        closure = {str(path.relative_to(ROOT)) for path in profile.source_closure(ROOT / profile.PROBE_DIR, params["entry"])}
    except ValueError as error:
        closure = set()
        errors.append(str(error))
    if closure and seen_sources != closure:
        errors.append("payloadSource is not the complete imported source closure")

    formal = data.get("formalRuntime", {})
    runtime_path = ROOT / "metadata/rill-runtime.json"
    runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
    if not isinstance(formal, dict) or formal.get("metadata", {}).get("path") != "metadata/rill-runtime.json":
        errors.append("formalRuntime metadata identity is missing")
    else:
        if formal["metadata"].get("sha256") != profile.sha256_file(runtime_path):
            errors.append("formalRuntime metadata differs from the committed pin")
        if formal.get("upstreamCommit") != runtime["upstream"]["commit"]:
            errors.append("formalRuntime upstream commit differs from the committed pin")
        if formal.get("packageVersion") != runtime["package"]["version"] or formal.get("packageRelease") != runtime["package"]["release"]:
            errors.append("formalRuntime package version differs from the committed pin")
        version_file = formal.get("versionFile", {})
        if version_file.get("path") != "VERSION" or version_file.get("value") != (ROOT / "VERSION").read_text(encoding="utf-8").strip():
            errors.append("formalRuntime version file differs from the single version resolver")

    registry = {tuple(str(row[key]) for key in PROBE_IDENTITY): row for row in entries()}
    matrix = data.get("matrix", {})
    if matrix.get("registry") != profile.REGISTRY_PATH:
        errors.append("matrix.registry is not the canonical registry")
    scope = matrix.get("scope")
    if scope not in ("full", "poc"):
        errors.append("matrix.scope must be full or poc")
    declared = [tuple(str(row.get(key, "")) for key in PROBE_IDENTITY) for row in matrix.get("targets", []) or []]
    if not declared:
        errors.append("matrix.targets is empty")
    if len(set(declared)) != len(declared):
        errors.append("matrix.targets contains duplicates")
    if any(row not in registry for row in declared):
        errors.append("matrix.targets contains an unknown target")
    if scope == "full" and set(declared) != set(registry):
        errors.append("full matrix must equal the registry")
    if getattr(args, "require_full_matrix", False) and scope != "full":
        errors.append("this gate requires the full registry matrix")

    rows = data.get("targets")
    if not isinstance(rows, list) or not rows:
        errors.append("qualification targets are missing")
        rows = []
    seen = set()
    artifacts = set()
    require_rebuild = getattr(args, "require_rebuild", False)
    require_execution = getattr(args, "require_execution", False)
    artifact_dir = getattr(args, "artifacts_dir", None)
    for row in rows:
        if not isinstance(row, dict):
            errors.append("invalid target object")
            continue
        identity = tuple(str(row.get(key, "")) for key in PROBE_IDENTITY)
        if identity not in registry or identity in seen:
            errors.append(f"unknown or duplicate target {identity}")
        seen.add(identity)
        target = registry.get(identity, {})
        for key in ("sha256", "binarySha256"):
            if not SHA256.fullmatch(str(row.get(key, ""))):
                errors.append(f"missing/invalid {key}")
        if type(row.get("binarySize")) is not int or row["binarySize"] <= 0:
            errors.append("invalid binarySize")
        artifact = row.get("artifact", "")
        if not isinstance(artifact, str) or Path(artifact).name != artifact or not artifact:
            errors.append("invalid artifact name")
        artifact_key = (str(row.get("openwrtVersion", "")), str(row.get("pkgtype", "")), str(row.get("packageArch", "")), str(artifact))
        if artifact_key in artifacts:
            errors.append("invalid/duplicate artifact")
        artifacts.add(artifact_key)
        try:
            expected_pattern = profile.expected_artifact(str(row.get("packageArch", "")), str(row.get("pkgtype", "")))
            if not expected_pattern.match(str(artifact)):
                errors.append("artifact name is not the isolated probe package for this target")
        except ValueError as error:
            errors.append(str(error))
        if row.get("qualificationState") != "PASS" or row.get("binary") != item["binary"]:
            errors.append("target is not recorded as an experimental probe")
        if not SHA256.fullmatch(str(row.get("renderedRecipeSha256", ""))):
            errors.append("target record is missing the rendered probe recipe digest")
        try:
            if row.get("zigTarget") != zig_target(str(target.get("rustTarget", ""))):
                errors.append("Zig target triple mismatch")
        except ValueError:
            errors.append("registry target has no Zig triple mapping")
        if row.get("elfClass") != target.get("elfClass", "ELF64") or row.get("endianness") != "little" or row.get("elfMachine") != target.get("elfMachine"):
            errors.append("ELF identity mismatch")
        if target.get("elfABI") and row.get("elfABI") != target.get("elfABI"):
            errors.append("ELF ABI identity mismatch")
        expected_loader = target.get("elfInterpreter") or ("/lib/ld-musl-x86_64.so.1" if row.get("packageArch") == "x86_64" else "/lib/ld-musl-aarch64.so.1")
        if row.get("interpreter") != expected_loader:
            errors.append("ELF loader identity mismatch")
        sdk = row.get("sdk", {})
        if sdk.get("openwrtVersion") != row.get("openwrtVersion") or any(not SHA256.fullmatch(str(sdk.get(key, ""))) for key in ("archiveSha256", "configurationLogSha256")):
            errors.append("SDK archive/configuration identity missing")
        if not isinstance(sdk.get("sysroot", {}), dict) or not SHA256.fullmatch(str(sdk.get("sysroot", {}).get("identitySha256", ""))):
            errors.append("SDK sysroot identity missing")
        feeds = sdk.get("feeds", {})
        if set(feeds) != {"base", "packages"} or any(not isinstance(feed, dict) or not SHA1.fullmatch(str(feed.get("commit", ""))) or not feed.get("source") for feed in feeds.values()):
            errors.append("SDK feed identities missing")
        metadata = row.get("packageMetadata", {})
        expected_version = f"{item['version']}-r{item['release']}"
        if metadata != {"name": item["name"], "version": expected_version,
                        "architecture": row.get("packageArch"), "conflicts": []}:
            errors.append("actual package metadata mismatch")
        reproducibility = row.get("reproducibility", {})
        if not isinstance(reproducibility, dict):
            reproducibility = {}
        if reproducibility.get("checked") is True:
            if reproducibility.get("runs") != 2 or reproducibility.get("byteIdentical") is not True:
                errors.append("payload rebuild evidence is incomplete")
            if reproducibility.get("shippedBinarySha256") != row.get("binarySha256") or reproducibility.get("rebuiltBinarySha256") != row.get("binarySha256"):
                errors.append("payload rebuild digests are not bound to the target binary")
        elif require_rebuild:
            errors.append("this gate requires two byte-identical independent rebuilds")
        probe_run = row.get("probeRun")
        if probe_run is None:
            if require_execution:
                errors.append("this gate requires the probe to be executed from the built package")
        elif not isinstance(probe_run, dict):
            errors.append("probeRun evidence is malformed")
        else:
            if probe_run.get("binarySha256") != row.get("binarySha256"):
                errors.append("probe execution used a different binary")
            if probe_run.get("selfTest") is not True or probe_run.get("hashPassed") is not True:
                errors.append("probe execution did not pass its own checks")
            if type(probe_run.get("missingFileExitCode")) is not int or probe_run.get("missingFileExitCode") == 0:
                errors.append("probe must fail on unreadable input")
            if type(probe_run.get("unknownCommandExitCode")) is not int or probe_run.get("unknownCommandExitCode") == 0:
                errors.append("probe must fail on unknown commands")
            try:
                expected_mode = profile.probe_mode(str(row.get("packageArch", "")))
            except ValueError:
                expected_mode = None
            if probe_run.get("mode") != expected_mode:
                errors.append("probe execution mode differs from the target architecture")
        if artifact_dir and isinstance(artifact, str) and Path(artifact).name == artifact:
            try:
                base = Path(artifact_dir)
                path = base / profile.row_directory(row) / artifact
                if not path.is_file():
                    path = base / str(row.get("packageArch", "")) / artifact
                if not path.is_file():
                    path = base / artifact
                inspected = inspect_probe(path, str(row.get("packageArch", "")), str(row.get("pkgtype", "")),
                                          getattr(args, "apk", "apk"))
                for field in ("sha256", "binarySha256", "binarySize", "elfClass", "endianness",
                              "elfMachine", "elfABI", "interpreter", "packageMetadata"):
                    if field in inspected and inspected.get(field) != row.get(field):
                        errors.append(f"actual artifact {field} differs from evidence")
            except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
                errors.append(f"actual artifact inspection failed: {error}")
    if seen != set(declared):
        errors.append("target evidence differs from the declared matrix")

    attestation = data.get("attestation")
    if not isinstance(attestation, dict):
        errors.append("Zig probe evidence must carry an attestation block")
    else:
        errors.extend(verify_attestation(data, attestation))
        try:
            store = load_trust_store(getattr(args, "trust_store", None), ROOT)
        except (OSError, ValueError) as error:
            errors.append(f"qualification trust store is unusable: {error}")
            store = {"production": {"configured": False, "keys": []}}
        errors.extend(trust_errors(attestation, store, getattr(args, "allow_local_test_key", False)))

    if getattr(args, "openwrt_version", None) or getattr(args, "package_arch", None) or getattr(args, "pkgtype", None):
        if not any(
            (not getattr(args, "openwrt_version", None) or row.get("openwrtVersion") == args.openwrt_version)
            and (not getattr(args, "package_arch", None) or row.get("packageArch") == args.package_arch)
            and (not getattr(args, "pkgtype", None) or row.get("pkgtype") == args.pkgtype)
            for row in rows if isinstance(row, dict)
        ):
            errors.append("no target matches requested identity")
    return errors


def _reject_duplicate_keys(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(f"duplicate JSON key {key!r} in qualification evidence")
        seen[key] = value
    return seen


def verify(data: dict, args: argparse.Namespace) -> list[str]:
    errors: list[str] = []
    schema = data.get("schemaVersion")
    if getattr(args, "channel", "stable") != "stable":
        return ["only the canonical Stable Runtime channel is supported"]
    if schema == 5:
        return verify_zig_v5(data, args)
    if schema in (3, 4):
        errors = verify_v3(data, args)
        if isinstance(data.get("attestation"), dict):
            try:
                from .qualification_attestation import verify as verify_attestation
            except ImportError:
                from qualification_attestation import verify as verify_attestation
            errors.extend(verify_attestation(data, data["attestation"]))
        return errors
    if getattr(args, "channel", "stable") == "preview":
        return ["Preview requires schemaVersion 3 with per-target binary identity"]
    if schema in (1, 2) and not getattr(args, "allow_legacy_stable", False):
        return ["legacy Stable evidence requires explicit --allow-legacy-stable; it cannot qualify a new promotion"]
    if schema not in (1, 2):
        errors.append(f"unsupported schemaVersion={schema!r}")
        return errors
    if data.get("qualificationState") != "automated-qualification":
        errors.append("qualificationState is not automated-qualification")
    if data.get("releaseEligible") is not True:
        errors.append("releaseEligible is not true")

    package = data.get("package", {})
    if package.get("name") != "rill-runtime":
        errors.append("package.name is not rill-runtime")
    if package.get("recipe") != "package/rill-runtime/Makefile":
        errors.append("package.recipe is not canonical")
    if args.package_commit and data.get("packageCommit") != args.package_commit:
        errors.append("package commit mismatch")
    if args.version and package.get("version") != args.version:
        errors.append("package version mismatch")
    if args.release and str(package.get("release")) != args.release:
        errors.append("package release mismatch")

    upstream = data.get("upstream", {})
    for key, expected in (
        ("repository", args.upstream_repository),
        ("tag", args.upstream_tag),
        ("commit", args.upstream_commit),
    ):
        if expected and upstream.get(key) != expected:
            errors.append(f"upstream.{key} mismatch")
    if not SHA1.fullmatch(str(upstream.get("commit", ""))):
        errors.append("upstream.commit is not a SHA-1")
    if not SHA256.fullmatch(str(upstream.get("archiveSha256", ""))):
        errors.append("upstream.archiveSha256 is not SHA-256")

    targets = data.get("targets") if schema == 2 else data.get("artifacts")
    if not isinstance(targets, list) or not targets:
        errors.append("qualification targets are missing")
        return errors
    for index, target in enumerate(targets):
        if not isinstance(target, dict):
            errors.append(f"target[{index}] is not an object")
            continue
        if schema == 2 and target.get("qualificationState") != "PASS":
            errors.append(f"target[{index}] is not PASS")
        if not SHA256.fullmatch(str(target.get("sha256", ""))):
            errors.append(f"target[{index}].sha256 is invalid")
        if schema == 2:
            for key in ("openwrtVersion", "packageArch", "pkgtype", "binary"):
                if not target.get(key):
                    errors.append(f"target[{index}].{key} is missing")
        elif not target.get("path"):
            errors.append(f"target[{index}].path is missing")

    if args.openwrt_version or args.package_arch or args.pkgtype:
        matching = [
            target
            for target in targets
            if (not args.openwrt_version or target.get("openwrtVersion") == args.openwrt_version)
            and (not args.package_arch or target.get("packageArch") == args.package_arch)
            and (not args.pkgtype or target.get("pkgtype") == args.pkgtype)
        ]
        if not matching:
            errors.append("no target matches requested identity")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--artifacts-dir", type=Path, help="verify real package and binary bytes")
    parser.add_argument("--apk", default="apk", help="SDK apk executable for actual APK inspection")
    parser.add_argument("--allow-legacy-stable", action="store_true", help="read historical Stable structure only; never Preview/new promotion")
    parser.add_argument("--channel", choices=("stable", "preview"), default="stable")
    parser.add_argument("--package-commit")
    parser.add_argument("--version")
    parser.add_argument("--release")
    parser.add_argument("--upstream-repository")
    parser.add_argument("--upstream-tag")
    parser.add_argument("--upstream-commit")
    parser.add_argument("--openwrt-version")
    parser.add_argument("--package-arch")
    parser.add_argument("--pkgtype")
    parser.add_argument("--checkout", type=Path, help="prove packageCommit is this checked out candidate")
    parser.add_argument("--trust-store", type=Path, help="pinned qualification trust root")
    parser.add_argument("--allow-local-test-key", action="store_true", help="accept experimental evidence signed by an ephemeral local key")
    parser.add_argument("--require-full-matrix", action="store_true")
    parser.add_argument("--require-rebuild", action="store_true")
    parser.add_argument("--require-execution", action="store_true")
    args = parser.parse_args()
    try:
        data = json.loads(args.evidence.read_text(encoding="utf-8"),
                          object_pairs_hook=_reject_duplicate_keys)
        if args.checkout:
            args.checkout_head = subprocess.check_output(
                ["git", "-C", str(args.checkout), "rev-parse", "HEAD"], text=True).strip()
        errors = verify(data, args)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as error:
        print(f"ERROR: cannot resolve the checkout HEAD: {error}", file=sys.stderr)
        return 2
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    if data.get("schemaVersion") == 4:
        print("PASS")
    elif data.get("schemaVersion") == 5:
        print("PASS experimental Zig probe evidence; not a Runtime qualification and never release eligible")
    else:
        print("PASS historical Stable structure only; not new promotion/Preview qualification")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
