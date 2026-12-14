#!/usr/bin/env python3
"""Verify canonical rill-runtime qualification evidence for consumers."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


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


ZIG_OPTIMIZE = {"Debug", "ReleaseSafe", "ReleaseFast", "ReleaseSmall"}
ZIG_LINK_MODES = {"static", "dynamic-musl"}
ZIG_ENGINE_FEATURES = {"component-model", "runtime", "cranelift"}
# The Zig profile keeps the registry as the only target identity source. The
# registry records Rust triples because OpenWrt's platform mapping produces
# them; the Zig profile derives its own triple from that record instead of
# adding a second, drifting registry.
ZIG_IDENTITY = ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")
ENGINE_ASSET_PREFIX = "https://github.com/bytecodealliance/wasmtime/releases/download/"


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


def verify_zig_v5(data: dict, args: argparse.Namespace) -> list[str]:
    """A Zig-built payload profile that can coexist with the Rust profile.

    The Zig profile replaces compiler, dependency and audit evidence with Zig
    equivalents. It never replaces engine evidence: when the WASM sandbox is
    kept, the Wasmtime engine is still built by Cargo, so its Rust toolchain,
    lock digest and advisory audit stay mandatory.
    """
    try:
        from .openwrt_targets import entries
    except ImportError:
        from openwrt_targets import entries
    errors: list[str] = []
    allow_poc = getattr(args, "allow_profile_poc", False)
    profile = data.get("buildProfile")
    if profile not in ("zig", "zig+wasmtime"):
        errors.append("buildProfile must be zig or zig+wasmtime")
    build = data.get("build", {})
    if not isinstance(build, dict) or build.get("profile") != profile:
        errors.append("build.profile differs from buildProfile")
        build = build if isinstance(build, dict) else {}
    release = data.get("releaseEligible") is True
    if not isinstance(data.get("releaseEligible"), bool):
        errors.append("releaseEligible must be a boolean")
    if data.get("qualificationState") not in ("automated-qualification", "profile-poc"):
        errors.append("qualificationState is not a supported Zig profile state")
    if release and data.get("qualificationState") != "automated-qualification":
        errors.append("releaseEligible requires automated-qualification")
    if not release and not allow_poc:
        errors.append("non-release Zig evidence requires --allow-profile-poc")
    if not SHA1.fullmatch(str(data.get("packageCommit", ""))):
        errors.append("invalid packageCommit")
    for key in ("runId", "runAttempt"):
        value = data.get(key)
        if value is not None and (type(value) is not int or value <= 0):
            errors.append(f"invalid {key}")
        if release and value is None:
            errors.append(f"release evidence requires {key}")
    package = data.get("package", {})
    if package.get("name") != "rill-runtime":
        errors.append("package.name is not rill-runtime")
    if release and package.get("recipe") != "package/rill-runtime/Makefile":
        errors.append("package.recipe is not canonical")
    if not isinstance(package.get("recipe"), str) or not package.get("recipe"):
        errors.append("package.recipe is missing")
    if package.get("binary") != "/usr/bin/rill-runtime":
        errors.append("package.binary is not /usr/bin/rill-runtime")
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(package.get("version", ""))):
        errors.append("invalid package version")
    if type(package.get("release")) is not int or package["release"] <= 0:
        errors.append("invalid package release")
    upstream = data.get("upstream", {})
    commit = str(upstream.get("commit", ""))
    if upstream.get("repository") != "hello-yunshu/rill-ml":
        errors.append("upstream repository mismatch")
    if upstream.get("sourceType") != "immutable-git-commit":
        errors.append("upstream source type is not an immutable commit")
    if upstream.get("version") != package.get("version"):
        errors.append("upstream version differs from package version")
    if not SHA1.fullmatch(commit):
        errors.append("invalid upstream commit")
    elif upstream.get("tag") != f"stable-main-{commit[:7]}":
        errors.append("upstream tag is not derived from the evidence commit")
    if not isinstance(upstream.get("sourcePatches"), list):
        errors.append("upstream sourcePatches must be a list")
    payload = package.get("payloadSource")
    if not isinstance(payload, list) or not payload:
        errors.append("package.payloadSource must list the compiled Zig sources")
        payload = []
    seen_sources = set()
    for item in payload:
        path = str(item.get("path", "")) if isinstance(item, dict) else ""
        digest = str(item.get("sha256", "")) if isinstance(item, dict) else ""
        if not path or Path(path).is_absolute() or ".." in Path(path).parts or path in seen_sources:
            errors.append("invalid payloadSource path")
            continue
        seen_sources.add(path)
        if not SHA256.fullmatch(digest):
            errors.append("payloadSource sha256 is invalid")
            continue
        source = Path(__file__).resolve().parents[1] / path
        try:
            import hashlib
            if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
                errors.append(f"payloadSource differs from {path}")
        except OSError:
            errors.append(f"payloadSource is unreadable: {path}")

    zig = build.get("zig", {})
    if not isinstance(zig, dict):
        errors.append("build.zig must describe the pinned toolchain")
        zig = {}
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(zig.get("version", ""))):
        errors.append("build.zig.version is not a pinned release")
    if zig.get("optimize") not in ZIG_OPTIMIZE:
        errors.append("build.zig.optimize is not a Zig optimize mode")
    if zig.get("linkMode") not in ZIG_LINK_MODES:
        errors.append("build.zig.linkMode is not static or dynamic-musl")
    if build.get("defaultFeatures") is not True:
        errors.append("Zig profile must qualify the default feature set")
    features = build.get("runtimeFeatures")
    if not isinstance(features, list) or not features:
        errors.append("build.runtimeFeatures is missing")
        features = []
    dependencies = build.get("dependencies", {})
    if not isinstance(dependencies, dict) or not isinstance(dependencies.get("thirdParty"), list):
        errors.append("build.dependencies.thirdParty must be a list")
        dependencies = {}
    engine = build.get("wasmEngine")
    if profile == "zig+wasmtime" or "wasm" in features:
        if profile != "zig+wasmtime" or "wasm" not in features:
            errors.append("zig+wasmtime must enable the wasm runtime feature")
        if not isinstance(engine, dict):
            errors.append("wasm engine provenance missing for a WASM-capable profile")
        else:
            if not re.fullmatch(r"wasmtime v\d+\.\d+\.\d+", str(engine.get("engine", ""))):
                errors.append("resolved WASM engine identity missing")
            engine_features = set(engine.get("features", []))
            if not ZIG_ENGINE_FEATURES <= engine_features or "component-model-async" in engine_features:
                errors.append("resolved WASM engine feature boundary missing or changed")
            source = engine.get("source")
            if source == "cargo-build":
                rust = engine.get("rust", {})
                if not re.fullmatch(r"\d+\.\d+\.\d+", str(rust.get("toolchain", ""))):
                    errors.append("Cargo-built engine requires its Rust toolchain identity")
                if not SHA256.fullmatch(str(rust.get("lockSha256", ""))):
                    errors.append("Cargo-built engine requires its dependency lock digest")
                audit = rust.get("audit", {})
                database = audit.get("database", {}) if isinstance(audit, dict) else {}
                if not SHA1.fullmatch(str(database.get("last-commit", ""))) or not database.get("last-updated"):
                    errors.append("Cargo-built engine requires its advisory database identity")
                if audit.get("vulnerabilityCount") != 0 or audit.get("warnings") != {} or audit.get("ignoredAdvisories") != []:
                    errors.append("Cargo-built engine dependency audit is unresolved or ignored")
            elif source == "prebuilt-release":
                asset = engine.get("asset", {})
                if not SHA256.fullmatch(str(asset.get("sha256", ""))):
                    errors.append("prebuilt engine requires its asset SHA-256")
                url = str(asset.get("url", ""))
                if not url.startswith(ENGINE_ASSET_PREFIX):
                    errors.append("prebuilt engine must come from the official Wasmtime release")
                version = str(engine.get("engine", "")).split()[-1]
                if version and version not in url:
                    errors.append("prebuilt engine asset URL does not match the engine version")
            else:
                errors.append("engine source must be cargo-build or prebuilt-release")
        if dependencies.get("engine") != "wasmtime-c-api":
            errors.append("WASM-capable profile must declare the wasmtime-c-api engine dependency")
    else:
        if engine not in (None, {}):
            errors.append("engine provenance declared without the wasm runtime feature")
        if dependencies.get("engine") not in (None, ""):
            errors.append("engine dependency declared without the wasm runtime feature")

    registry = {tuple(str(item[key]) for key in ZIG_IDENTITY): item for item in entries()}
    matrix = data.get("matrix", {})
    if matrix.get("registry") != "metadata/openwrt-targets.json":
        errors.append("matrix.registry is not the canonical registry")
    scope = matrix.get("scope")
    if scope not in ("full", "poc"):
        errors.append("matrix.scope must be full or poc")
    declared = []
    for item in matrix.get("targets", []) or []:
        declared.append(tuple(str(item.get(key, "")) for key in ZIG_IDENTITY))
    if not declared:
        errors.append("matrix.targets is empty")
    if len(set(declared)) != len(declared):
        errors.append("matrix.targets contains duplicates")
    if any(item not in registry for item in declared):
        errors.append("matrix.targets contains an unknown target")
    if scope == "full" and set(declared) != set(registry):
        errors.append("full matrix must equal the registry")
    if scope == "poc" and release:
        errors.append("poc matrix cannot be release eligible")

    rows = data.get("targets")
    if not isinstance(rows, list) or not rows:
        errors.append("qualification targets are missing")
        return errors
    seen = set()
    artifacts = set()
    for row in rows:
        if not isinstance(row, dict):
            errors.append("invalid target object")
            continue
        identity = tuple(str(row.get(key, "")) for key in ZIG_IDENTITY)
        if identity not in registry or identity in seen:
            errors.append(f"unknown or duplicate target {identity}")
        seen.add(identity)
        for key in ("sha256", "binarySha256"):
            if not SHA256.fullmatch(str(row.get(key, ""))):
                errors.append(f"missing/invalid {key}")
        if "binarySize" in row and (type(row["binarySize"]) is not int or row["binarySize"] <= 0):
            errors.append("invalid binarySize")
        artifact = row.get("artifact", "")
        # OpenWrt APKs carry the architecture in their directory, not their
        # filename, so the same name legitimately appears once per target.
        # Uniqueness is therefore over (pkgtype, arch, name).
        artifact_key = (str(row.get("pkgtype", "")), str(row.get("packageArch", "")), str(artifact))
        if not isinstance(artifact, str) or Path(artifact).name != artifact or not artifact or artifact_key in artifacts:
            errors.append("invalid/duplicate artifact")
        artifacts.add(artifact_key)
        if not str(artifact).endswith("." + str(row.get("pkgtype", ""))):
            errors.append("artifact format mismatch")
        if row.get("qualificationState") != "PASS" or row.get("binary") != "/usr/bin/rill-runtime":
            errors.append("target not qualified")
        target = registry.get(identity, {})
        try:
            expected_zig = zig_target(str(target.get("rustTarget", "")))
        except ValueError:
            expected_zig = None
            errors.append("registry target has no Zig triple mapping")
        if expected_zig and row.get("zigTarget") != expected_zig:
            errors.append("Zig target triple mismatch")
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
        if release or "feeds" in sdk:
            feeds = sdk.get("feeds", {})
            if set(feeds) != {"base", "packages"} or any(not isinstance(feed, dict) or not SHA1.fullmatch(str(feed.get("commit", ""))) or not feed.get("source") for feed in feeds.values()):
                errors.append("SDK feed identities missing")
        actual = row.get("packageMetadata", {})
        expected_version = f"{package.get('version')}-r{package.get('release')}"
        if actual.get("name") != "rill-runtime" or actual.get("architecture") != row.get("packageArch") or actual.get("version") != expected_version or actual.get("conflicts") != ["rill-runtime-preview"]:
            errors.append("actual package metadata mismatch")
        artifact_dir = getattr(args, "artifacts_dir", None)
        if artifact_dir and isinstance(artifact, str) and artifact and Path(artifact).name == artifact:
            try:
                try:
                    from .inspect_runtime_package import inspect
                except ImportError:
                    from inspect_runtime_package import inspect
                # Prefer the per-target directory that OpenWrt feeds use; a flat
                # directory only works when every artifact name is unique.
                path = Path(artifact_dir) / str(row.get("packageArch", "")) / artifact
                if not path.is_file():
                    path = Path(artifact_dir) / artifact
                inspected = inspect(path, "rill-runtime", str(row.get("packageArch", "")), expected_version, getattr(args, "apk", "apk"))
                for field in ("sha256", "binarySha256", "binarySize", "elfClass", "endianness", "elfMachine", "elfABI", "interpreter", "packageMetadata"):
                    if field in row and inspected.get(field) != row.get(field):
                        errors.append(f"actual artifact {field} differs from evidence")
            except Exception as error:  # corrupt archives raise several unrelated types
                errors.append(f"actual artifact inspection failed: {error}")
    if isinstance(engine, dict):
        # Portable execution is a registry property, not a build preference.
        # A matrix that includes a 32-bit target has to prove the pulley
        # feature, otherwise it claims WASM capability the engine cannot
        # deliver on that target.
        portable = [row for row in rows if isinstance(row, dict) and
                    registry.get(tuple(str(row.get(key, "")) for key in ZIG_IDENTITY), {}).get("elfClass") == "ELF32"]
        if portable and "pulley" not in set(engine.get("features", [])):
            errors.append("32-bit matrix target requires the pulley portable engine feature")
    if seen != set(declared):
        errors.append("target evidence differs from the declared matrix")
    attestation = data.get("attestation")
    if not isinstance(attestation, dict):
        errors.append("Zig evidence must carry an attestation block")
    else:
        try:
            from .qualification_attestation import LOCAL_KEY_SOURCE, verify as verify_attestation
        except ImportError:
            from qualification_attestation import LOCAL_KEY_SOURCE, verify as verify_attestation
        errors.extend(verify_attestation(data, attestation))
        if attestation.get("keySource") == LOCAL_KEY_SOURCE and not getattr(args, "allow_local_key", False):
            errors.append("local test signing key is not a production qualification key")

    selected = data.get("package", {})
    for key, expected in (("version", args.version), ("release", args.release)):
        if expected and str(selected.get(key)) != str(expected):
            errors.append(f"selected channel {key} mismatch")
    for key, expected in (("repository", args.upstream_repository), ("tag", args.upstream_tag), ("commit", args.upstream_commit)):
        if expected and upstream.get(key) != expected:
            errors.append(f"selected upstream.{key} mismatch")
    if args.openwrt_version or args.package_arch or args.pkgtype:
        if not any((not args.openwrt_version or row.get("openwrtVersion") == args.openwrt_version) and (not args.package_arch or row.get("packageArch") == args.package_arch) and (not args.pkgtype or row.get("pkgtype") == args.pkgtype) for row in rows if isinstance(row, dict)):
            errors.append("no target matches requested identity")
    return errors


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
    parser.add_argument("--allow-profile-poc", action="store_true", help="read non-release Zig profile evidence; never a promotion")
    parser.add_argument("--allow-local-key", action="store_true", help="accept attestation signed by the documented local test key")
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
    args = parser.parse_args()
    try:
        data = json.loads(args.evidence.read_text(encoding="utf-8"))
        errors = verify(data, args)
    except (OSError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("PASS" if data.get("schemaVersion")==4 else ("PASS Zig profile evidence; not a Rust-profile promotion" if data.get("schemaVersion")==5 else "PASS historical Stable structure only; not new promotion/Preview qualification"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
