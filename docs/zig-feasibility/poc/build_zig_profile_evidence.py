#!/usr/bin/env python3
"""POC-only assembler for schema 5 Zig profile qualification evidence.

This mirrors what a production `build_zig_profile_qualification.py` would do:
inspect real SDK-built IPKs, attach Zig/engine provenance and the exact source
files that were compiled, then let `scripts/verify_qualification.py` decide.

It is intentionally not wired into CI: the POC payload is a probe binary, not a
shippable Runtime, and the evidence is therefore never release eligible.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))

from inspect_runtime_package import inspect  # noqa: E402
from openwrt_targets import entries  # noqa: E402
from verify_qualification import zig_target  # noqa: E402

IDENTITY = ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_pairs(values, what):
    result = {}
    for value in values or []:
        key, _, item = value.partition("=")
        if not key or not item:
            raise SystemExit(f"{what} expects KEY=VALUE, got {value!r}")
        result[key] = item
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("zig", "zig+wasmtime"), required=True)
    parser.add_argument("--artifact", action="append", required=True, metavar="ARCH=PATH")
    parser.add_argument("--sdk-archive-sha256", action="append", required=True, metavar="ARCH=SHA256")
    parser.add_argument("--config-log", action="append", required=True, metavar="ARCH=PATH")
    parser.add_argument("--openwrt-version", required=True)
    parser.add_argument("--pkgtype", default="ipk")
    parser.add_argument("--zig-version", default="0.17.1")
    parser.add_argument("--optimize", default="ReleaseSmall")
    parser.add_argument("--link-mode", default="dynamic-musl")
    parser.add_argument("--package-commit", required=True)
    parser.add_argument("--payload-source", action="append", required=True, metavar="RELPATH")
    parser.add_argument("--engine-version")
    parser.add_argument("--engine-source", choices=("cargo-build", "prebuilt-release"))
    parser.add_argument("--engine-asset-url")
    parser.add_argument("--engine-asset-sha256")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    artifacts = parse_pairs(args.artifact, "--artifact")
    archives = parse_pairs(args.sdk_archive_sha256, "--sdk-archive-sha256")
    logs = parse_pairs(args.config_log, "--config-log")
    registry = {item["packageArch"]: item for item in entries()
                if item["openwrtVersion"] == args.openwrt_version and item["pkgtype"] == args.pkgtype}
    payload = [{"path": path, "sha256": sha256(ROOT / path)} for path in args.payload_source]

    rows = []
    for arch, path_text in artifacts.items():
        item = registry[arch]
        path = Path(path_text)
        inspected = inspect(path, "rill-runtime", arch, f"1.5.6-r1")
        version = hashlib.sha256(Path(logs[arch]).read_bytes()).hexdigest()
        row = {key: item[key] for key in IDENTITY}
        row.update({
            "zigTarget": zig_target(item["rustTarget"]),
            "artifact": path.name,
            "sha256": inspected["sha256"],
            "binarySha256": inspected["binarySha256"],
            "binarySize": inspected["binarySize"],
            "interpreter": inspected["interpreter"],
            "elfClass": inspected["elfClass"],
            "elfMachine": inspected["elfMachine"],
            "endianness": inspected["endianness"],
            "packageMetadata": inspected["packageMetadata"],
            "qualificationState": "PASS",
            "binary": "/usr/bin/rill-runtime",
            "sdk": {"openwrtVersion": item["openwrtVersion"],
                    "archiveSha256": archives[arch],
                    "configurationLogSha256": version},
        })
        if "elfABI" in inspected:
            row["elfABI"] = inspected["elfABI"]
        rows.append(row)

    build = {
        "profile": args.profile,
        "zig": {"version": args.zig_version, "optimize": args.optimize, "linkMode": args.link_mode},
        "defaultFeatures": True,
        "runtimeFeatures": ["bandit"] + (["wasm"] if args.profile == "zig+wasmtime" else []),
        "sourcePatches": [],
        "dependencies": {"thirdParty": [], "engine": "wasmtime-c-api" if args.profile == "zig+wasmtime" else None},
        "wasmEngine": None,
    }
    if args.profile == "zig+wasmtime":
        engine = {"engine": f"wasmtime v{args.engine_version}", "features": ["component-model", "runtime", "cranelift"],
                  "source": args.engine_source}
        if args.engine_source == "prebuilt-release":
            engine["asset"] = {"url": args.engine_asset_url, "sha256": args.engine_asset_sha256}
        build["wasmEngine"] = engine

    upstream = json.loads((ROOT / "metadata/rill-runtime.json").read_text())["upstream"]
    result = {
        "schemaVersion": 5,
        "buildProfile": args.profile,
        "qualificationState": "profile-poc",
        "releaseEligible": False,
        "packageCommit": args.package_commit,
        "runId": None,
        "runAttempt": None,
        "package": {"name": "rill-runtime", "recipe": "docs/zig-feasibility/probe/sdk-package.Makefile",
                    "binary": "/usr/bin/rill-runtime", "version": "1.5.6", "release": 1,
                    "payloadSource": payload},
        "upstream": {key: upstream[key] for key in ("repository", "version", "commit", "tag", "sourceType")}
        | {"sourcePatches": [], "repository": "hello-yunshu/rill-ml"},
        "matrix": {"registry": "metadata/openwrt-targets.json", "scope": "poc",
                   "targets": [{key: row[key] for key in IDENTITY} for row in rows]},
        "build": build,
        "targets": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
