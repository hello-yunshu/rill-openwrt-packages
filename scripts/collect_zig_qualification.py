#!/usr/bin/env python3
"""Collect one SDK target record for the Zig build profile.

The Rust path proves compiler identity with rustc/cargo metadata and audits the
shipped dependency graph. The Zig profile proves the same things differently:

* the compiler is pinned by metadata/zig-toolchain.json and checked live;
* the payload is rebuilt twice from declared sources and must be byte-identical
  to the binary inside the SDK-built package;
* the WASM engine keeps its Rust-owned evidence (lock digest, advisory snapshot,
  toolchain) when it is built by Cargo, or its official release asset identity
  when a prebuilt C API is used.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path

try:
    from .inspect_runtime_package import inspect
    from .verify_sdk_feeds import inspect as inspect_feeds
except ImportError:
    from inspect_runtime_package import inspect
    from verify_sdk_feeds import inspect as inspect_feeds

ROOT = Path(__file__).resolve().parents[1]
SHA256 = re.compile(r"[a-f0-9]{64}")


def toolchain() -> dict:
    return json.loads((ROOT / "metadata/zig-toolchain.json").read_text())


def shipped_binary(package: Path, pkgtype: str, tool: str = "apk") -> bytes:
    if pkgtype == "apk":
        # An APK is a signed container, so the installed bytes are taken out
        # with the SDK's own apk tool. Comparing a locally re-unpacked guess
        # would prove nothing about what a device actually installs.
        with tempfile.TemporaryDirectory(prefix="rill-zig-apk-") as directory:
            subprocess.run([tool, "--allow-untrusted", "extract", "--destination", directory, str(package)],
                           check=True, capture_output=True)
            binary = Path(directory) / "usr/bin/rill-runtime"
            if not binary.is_file():
                raise ValueError("apk payload is missing usr/bin/rill-runtime")
            return binary.read_bytes()
    if pkgtype != "ipk":
        raise ValueError("rebuild comparison supports ipk and apk payloads only")
    with tarfile.open(package, "r:gz") as outer:
        members = [item for item in outer.getmembers() if item.name.lstrip("./").startswith("data.tar")]
        if len(members) != 1:
            raise ValueError("unexpected ipk layout")
        payload = outer.extractfile(members[0]).read()
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as inner:
        for item in inner.getmembers():
            if item.name.lstrip("./") == "usr/bin/rill-runtime":
                return inner.extractfile(item).read()
    raise ValueError("package payload is missing usr/bin/rill-runtime")


def build_payload(args, binary: Path) -> str:
    toolchain_dir = sorted((args.sdk_dir / "staging_dir").glob("toolchain-*"))
    if len(toolchain_dir) != 1:
        raise ValueError("SDK toolchain directory is ambiguous")
    command = [args.zig, "build-exe", str((Path(args.payload_dir).resolve()) / args.payload_entry),
               "-target", args.zig_target, "--sysroot", str(toolchain_dir[0]),
               "-O", args.optimize]
    if args.link_mode == "dynamic-musl":
        command += ["-dynamic", "-lc"]
    command += args.zig_arg + [f"-femit-bin={binary}"]
    completed = subprocess.run(command, capture_output=True, cwd=args.payload_dir)
    if completed.returncode:
        raise ValueError("payload rebuild failed: " + completed.stderr.decode(errors="replace")[-400:])
    return hashlib.sha256(binary.read_bytes()).hexdigest()


def payload_sources(payload_dir: Path, entry: str) -> list[Path]:
    """Hash the entry point and everything it imports, nothing else."""
    pending = [entry]
    seen: list[Path] = []
    while pending:
        name = pending.pop()
        path = payload_dir / name
        if path in seen:
            continue
        if not path.is_file():
            raise ValueError(f"payload source is missing: {name}")
        seen.append(path)
        pending.extend(re.findall(r'@import\("([^"]+\.zig)"\)', path.read_text()))
    return sorted(seen)


def engine_evidence(args, target: dict) -> dict | None:
    if args.profile != "zig+wasmtime":
        return None
    # The registry decides whether the portable interpreter is part of the
    # qualified engine: a 32-bit target has no native Cranelift backend in the
    # pinned Wasmtime release set, so shipping WASM there without pulley would
    # advertise a capability the engine cannot execute.
    if target.get("elfClass", "ELF64") == "ELF32" and not args.engine_pulley:
        raise ValueError("32-bit registry target requires the pulley portable engine")
    version = args.engine_version or ""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("zig+wasmtime requires --engine-version")
    features = ["component-model", "runtime", "cranelift"] + (["pulley"] if args.engine_pulley else [])
    if args.engine_source == "cargo-build":
        if not args.engine_lock or not args.engine_audit_json or not args.engine_rust_toolchain:
            raise ValueError("cargo-built engine requires lock, audit snapshot and Rust toolchain")
        lock = Path(args.engine_lock)
        audit = json.loads(Path(args.engine_audit_json).read_text())
        if audit.get("vulnerabilities", {}).get("count") != 0:
            raise ValueError("engine dependency audit has unresolved findings")
        if audit.get("warnings") or audit.get("settings", {}).get("ignore"):
            raise ValueError("engine dependency audit is ignored or warned")
        if not audit.get("database", {}).get("last-commit") or not audit["database"].get("last-updated"):
            raise ValueError("engine dependency audit has no advisory database identity")
        return {"engine": f"wasmtime v{version}", "features": features, "source": "cargo-build",
                "rust": {"toolchain": args.engine_rust_toolchain,
                         "lockSha256": hashlib.sha256(lock.read_bytes()).hexdigest(),
                         "audit": {"database": audit["database"], "vulnerabilityCount": 0,
                                   "warnings": {}, "ignoredAdvisories": []}}}
    if args.engine_source == "prebuilt-release":
        if not args.engine_asset_url or not SHA256.fullmatch(args.engine_asset_sha256 or ""):
            raise ValueError("prebuilt engine requires its official asset URL and SHA-256")
        return {"engine": f"wasmtime v{version}", "features": features, "source": "prebuilt-release",
                "asset": {"url": args.engine_asset_url, "sha256": args.engine_asset_sha256}}
    raise ValueError("--engine-source must be cargo-build or prebuilt-release")


def collect(args) -> dict:
    meta = toolchain()
    actual = subprocess.check_output([args.zig, "version"], text=True).strip()
    if actual != meta["toolchain"]["version"]:
        raise ValueError("actual Zig compiler differs from the pinned toolchain")
    rows = [row for row in json.loads((ROOT / "metadata/openwrt-targets.json").read_text())["targets"]
            if row["openwrtVersion"] == args.openwrt_version and row["packageArch"] == args.architecture
            and row["pkgtype"] == args.pkgtype]
    if len(rows) != 1:
        raise ValueError("SDK target must resolve uniquely from registry")
    target = rows[0]
    expected_zig = meta["targets"].get(target["rustTarget"])
    if args.zig_target != expected_zig:
        raise ValueError("Zig target triple differs from the pinned mapping")
    payload_dir = Path(args.payload_dir).resolve()
    sources = payload_sources(payload_dir, args.payload_entry)
    if not sources:
        raise ValueError("payload sources are missing")
    payload = [{"path": str(path.relative_to(ROOT)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
               for path in sources]
    filename = "rill-runtime" if args.channel == "stable" else "rill-runtime-preview"
    metadata = json.loads((ROOT / "metadata" / (filename + ".json")).read_text())
    package = {**metadata["package"], "recipe": metadata["package"]["canonicalRecipe"]}
    upstream = dict(metadata["upstream"])
    if upstream.get("repository") != "https://github.com/hello-yunshu/rill-ml":
        raise ValueError("noncanonical upstream repository")
    upstream["repository"] = "hello-yunshu/rill-ml"
    if args.channel == "preview":
        package["channel"] = metadata["channel"]
    actual_package = inspect(args.package, package["name"], args.architecture,
                             f"{package['version']}-r{package['release']}", args.apk)
    reproducibility = {"checked": False, "runs": 0, "byteIdentical": False}
    if not args.skip_rebuild:
        shipped = hashlib.sha256(shipped_binary(args.package, args.pkgtype, args.apk)).hexdigest()
        with tempfile.TemporaryDirectory(prefix="rill-zig-rebuild-") as directory:
            digests = [build_payload(args, Path(directory) / f"rill-runtime-{index}") for index in (1, 2)]
        if digests[0] != digests[1] or digests[0] != shipped:
            raise ValueError("payload rebuild is not byte-identical to the shipped package")
        reproducibility = {"checked": True, "runs": 2, "rebuiltBinarySha256": digests[0],
                           "shippedBinarySha256": shipped, "byteIdentical": True}
    if not SHA256.fullmatch(args.sdk_archive_sha256):
        raise ValueError("missing SDK archive identity")
    config = args.config_log.read_bytes()
    if re.search(rb"(^|[\s])error:|recursive dependency detected", config):
        raise ValueError("SDK configuration evidence contains an error")
    sdk = {"configurationLogSha256": hashlib.sha256(config).hexdigest(),
           "archiveSha256": args.sdk_archive_sha256, "openwrtVersion": args.openwrt_version}
    if not args.allow_missing_feeds:
        sdk["feeds"] = inspect_feeds(args.sdk_dir)
    build = {
        "profile": args.profile,
        "zig": {"version": actual, "optimize": args.optimize, "linkMode": args.link_mode},
        "defaultFeatures": True,
        "runtimeFeatures": ["bandit"] + (["wasm"] if args.profile == "zig+wasmtime" else []),
        "sourcePatches": [],
        "dependencies": {"thirdParty": [], "engine": "wasmtime-c-api" if args.profile == "zig+wasmtime" else None},
        "wasmEngine": engine_evidence(args, target),
        "payloadSource": payload,
    }
    record = {"schemaVersion": 2, "buildProfile": args.profile, "channel": args.channel,
              **{key: target[key] for key in ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")},
              **actual_package, "package": package, "upstream": upstream,
              "qualificationState": "PASS", "zigTarget": args.zig_target,
              "build": build, "sdk": sdk, "reproducibility": reproducibility}
    if args.output.parent:
        args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(record, indent=2) + "\n")
    return record
