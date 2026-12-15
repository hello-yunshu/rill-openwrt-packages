#!/usr/bin/env python3
"""Collect one SDK target record for the experimental Zig probe.

A record binds four things together:

* the committed build inputs (build parameters, recipe template, Zig source
  closure) by path *and* SHA-256, recomputed here;
* the pinned Zig compiler (version and archive digest from
  metadata/zig-toolchain.json, plus the compiler binary digest);
* the real package the SDK produced, read from its own bytes;
* two independent rebuilds in isolated caches whose bytes must equal the
  payload shipped inside that package.

It never claims Runtime capability: the probe implements a CLI, a file
SHA-256 and an Ed25519 self test, so ``defaultFeatures`` stays false and the
feature list stays at what the binary actually does. The WASM engine profile
is refused outright (see ``engine`` handling).
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

try:
    from .inspect_zig_probe_package import inspect as inspect_probe
    from .verify_sdk_feeds import inspect as inspect_feeds
    from .zig_probe_profile import (
        PARAMS_PATH, PROBE_RUNTIME_FEATURES, RECIPE_PATH, identity, load_params,
        sha256_bytes, sha256_file, source_closure,
    )
except ImportError:
    from inspect_zig_probe_package import inspect as inspect_probe
    from verify_sdk_feeds import inspect as inspect_feeds
    from zig_probe_profile import (
        PARAMS_PATH, PROBE_RUNTIME_FEATURES, RECIPE_PATH, identity, load_params,
        sha256_bytes, sha256_file, source_closure,
    )

ROOT = Path(__file__).resolve().parents[1]
SHA1 = re.compile(r"[a-f0-9]{40}")
SHA256 = re.compile(r"[a-f0-9]{64}")
ENGINE_REFUSED = (
    "the Zig + Wasmtime engine profile is not qualified in this repository: its Cargo "
    "dependency graph carries advisories that cannot be resolved without changing the "
    "upstream pin, and no verified armv7-musl C API asset exists. Evidence claiming a "
    "WASM capability is refused instead of being recorded as a pass"
)


def toolchain() -> dict:
    return json.loads((ROOT / "metadata/zig-toolchain.json").read_text(encoding="utf-8"))


def git_head(repo: Path) -> str:
    try:
        value = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(f"evidence requires a git checkout to bind packageCommit: {error}") from error
    if not SHA1.fullmatch(value):
        raise ValueError("git HEAD is not a SHA-1")
    return value


def sysroot(toolchain_dir: Path) -> dict:
    """Identify the SDK sysroot the payload is linked against."""
    for candidate in ("lib/libc.so", "usr/lib/libc.a", "lib/ld-musl-armhf.so.1"):
        path = toolchain_dir / candidate
        if path.is_file():
            return {"toolchain": toolchain_dir.name, "identityFile": candidate,
                    "identitySha256": sha256_file(path)}
    raise ValueError("SDK toolchain sysroot has no identifiable libc")


def build_payload(args, item: dict, sources: list[Path], toolchain_dir: Path,
                  work: Path, binary: Path) -> str:
    # Rebuild from the same relative entry name the recipe compiles, so an
    # absolute path cannot leak into the binary and make an honest rebuild look
    # different from the packaged payload.
    for path in sources:
        (work / path.name).write_bytes(path.read_bytes())
    command = [args.zig, "build-exe", item["entry"],
               "-target", args.zig_target, "--sysroot", str(toolchain_dir),
               "-O", item["optimize"]]
    if item["linkMode"] == "dynamic-musl":
        command += ["-dynamic", "-lc"]
    # A private cache per run keeps the two rebuilds independent instead of
    # letting one reuse the other's compiled objects.
    cache = work / "zig-cache"
    global_cache = work / "zig-global-cache"
    command += item["zigArgs"] + ["--cache-dir", str(cache), "--global-cache-dir", str(global_cache),
                                  f"-femit-bin={binary}"]
    completed = subprocess.run(command, capture_output=True, cwd=str(work))
    if completed.returncode:
        raise ValueError("payload rebuild failed: " + completed.stderr.decode(errors="replace")[-400:])
    return sha256_file(binary)


def engine_refusal(args) -> None:
    if args.profile != "zig":
        raise ValueError(ENGINE_REFUSED)
    if getattr(args, "engine_source", None) or getattr(args, "engine_version", None):
        raise ValueError(ENGINE_REFUSED)


def probe_run_evidence(path: Path, shipped: str) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("probe run evidence is not an object")
    for key in ("mode", "binarySha256", "version"):
        if not data.get(key):
            raise ValueError(f"probe run evidence is missing {key}")
    if data["binarySha256"] != shipped:
        raise ValueError("probe run evidence was produced from a different binary")
    if data.get("selfTest") is not True or data.get("hashPassed") is not True:
        raise ValueError("probe run did not pass its own positive checks")
    for key in ("missingFileExitCode", "unknownCommandExitCode"):
        if type(data.get(key)) is not int or data[key] == 0:
            raise ValueError("probe error paths must exit non-zero")
    return data


def collect(args) -> dict:
    engine_refusal(args)
    repo = Path(getattr(args, "checkout", None) or ROOT).resolve()
    head = git_head(repo)
    if getattr(args, "package_commit", None) and args.package_commit != head:
        raise ValueError("requested packageCommit differs from the checked out candidate")
    params = load_params(repo)
    item = identity(repo)
    if getattr(args, "payload_entry", None) and args.payload_entry != params["entry"]:
        raise ValueError("requested entry point differs from the committed build parameters")
    meta = toolchain()
    actual_zig = subprocess.check_output([args.zig, "version"], text=True).strip()
    if actual_zig != meta["toolchain"]["version"]:
        raise ValueError("actual Zig compiler differs from the pinned toolchain")

    rows = [row for row in json.loads((repo / "metadata/openwrt-targets.json").read_text())["targets"]
            if row["openwrtVersion"] == args.openwrt_version and row["packageArch"] == args.architecture
            and row["pkgtype"] == args.pkgtype]
    if len(rows) != 1:
        raise ValueError("SDK target must resolve uniquely from registry")
    target = rows[0]
    if args.zig_target != meta["targets"].get(target["rustTarget"]):
        raise ValueError("Zig target triple differs from the pinned mapping")

    package = Path(args.package).resolve()
    if not package.is_file():
        raise ValueError("the built probe package is missing")
    inspected = inspect_probe(package, args.architecture, args.pkgtype, args.apk)
    if inspected["artifact"] != package.name:
        raise ValueError("inspected artifact name differs from the requested package")
    if item["entry"] != params["entry"]:
        raise ValueError("probe entry differs from the committed parameters")

    payload_dir = Path(args.payload_dir).resolve()
    if payload_dir != (repo / "docs/zig-feasibility/probe").resolve():
        raise ValueError("probe sources must come from the committed probe directory")
    sources = source_closure(payload_dir, params["entry"])
    payload_sources = [{"path": str(path.relative_to(repo)),
                        "sha256": sha256_file(path)} for path in sources]
    recipe = repo / RECIPE_PATH
    if not recipe.is_file():
        raise ValueError("probe recipe template is missing")
    recipe_dir = Path(args.sdk_dir) / "package" / item["name"] / "Makefile"
    if not recipe_dir.is_file():
        raise ValueError("the SDK does not contain the rendered probe recipe")
    if recipe_dir.stat().st_mtime > package.stat().st_mtime:
        raise ValueError("the selected package predates the rendered probe recipe")

    toolchains = sorted((Path(args.sdk_dir) / "staging_dir").glob("toolchain-*"))
    if len(toolchains) != 1:
        raise ValueError("SDK toolchain directory is ambiguous")
    rebuilds: list[str] = []
    if not getattr(args, "skip_rebuild", False):
        with tempfile.TemporaryDirectory(prefix="rill-zig-rebuild-a-") as first, \
                tempfile.TemporaryDirectory(prefix="rill-zig-rebuild-b-") as second:
            rebuilds = [
                build_payload(args, item, sources, toolchains[0], Path(directory), Path(directory) / "runtime-probe")
                for directory in (first, second)
            ]
        if rebuilds[0] != rebuilds[1] or rebuilds[0] != inspected["binarySha256"]:
            raise ValueError("payload rebuild is not byte-identical to the shipped package")

    run_evidence = None
    if getattr(args, "probe_run", None):
        run_evidence = probe_run_evidence(Path(args.probe_run), inspected["binarySha256"])

    sdk_archive_sha = str(args.sdk_archive_sha256)
    if not SHA256.fullmatch(sdk_archive_sha):
        raise ValueError("missing SDK archive identity")
    config = Path(args.config_log).read_bytes()
    if re.search(rb"(^|[\s])error:|recursive dependency detected", config):
        raise ValueError("SDK configuration evidence contains an error")
    sdk = {"configurationLogSha256": sha256_bytes(config),
           "archiveSha256": sdk_archive_sha, "openwrtVersion": args.openwrt_version,
           "sysroot": sysroot(toolchains[0])}
    if not getattr(args, "allow_missing_feeds", False):
        sdk["feeds"] = inspect_feeds(Path(args.sdk_dir))

    runtime_metadata = repo / "metadata/rill-runtime.json"
    runtime = json.loads(runtime_metadata.read_text(encoding="utf-8"))
    formal = {
        "metadata": {"path": "metadata/rill-runtime.json", "sha256": sha256_file(runtime_metadata)},
        "upstreamCommit": runtime["upstream"]["commit"],
        "versionFile": {"path": "VERSION", "value": (repo / "VERSION").read_text(encoding="utf-8").strip()},
        "packageVersion": runtime["package"]["version"],
        "packageRelease": runtime["package"]["release"],
    }
    compiler_asset = meta["toolchain"]["archives"]["x86_64-linux"]
    build = {
        "profile": "zig",
        "zig": {"version": actual_zig, "archiveSha256": compiler_asset["sha256"],
                "compilerSha256": sha256_file(Path(args.zig))},
        "defaultFeatures": False,
        "runtimeFeatures": list(PROBE_RUNTIME_FEATURES),
        "sourcePatches": [],
        "dependencies": {"thirdParty": [], "engine": None},
        "wasmEngine": None,
        "payloadSource": payload_sources,
        "inputs": {
            "buildParams": {"path": PARAMS_PATH, "sha256": sha256_bytes((repo / PARAMS_PATH).read_bytes())},
            "recipe": {"path": RECIPE_PATH, "sha256": sha256_file(recipe)},
            "renderedRecipeSha256": sha256_file(recipe_dir),
            "entry": params["entry"],
            "optimize": item["optimize"],
            "linkMode": item["linkMode"],
            "zigArgs": list(item["zigArgs"]),
            "linkedLibraries": ["libc"],
            "sysroot": sdk["sysroot"],
        },
    }
    reproducibility = {
        "checked": bool(rebuilds),
        "runs": len(rebuilds),
        "byteIdentical": bool(rebuilds) and rebuilds[0] == rebuilds[1] == inspected["binarySha256"],
        "shippedBinarySha256": inspected["binarySha256"],
        "rebuiltBinarySha256": rebuilds[0] if rebuilds else None,
    }
    package_identity = {
        "name": item["name"],
        "recipe": RECIPE_PATH,
        "binary": item["binary"],
        "version": item["version"],
        "release": item["release"],
    }
    record = {
        "schemaVersion": 2,
        "buildProfile": "zig",
        "channel": params["channel"],
        "packageCommit": head,
        "workflow": getattr(args, "workflow", None),
        **{key: target[key] for key in ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")},
        **{key: value for key, value in inspected.items() if key != "artifact"},
        "artifact": inspected["artifact"],
        "qualificationState": "PASS",
        "zigTarget": args.zig_target,
        "build": build,
        "package": package_identity,
        "formalRuntime": formal,
        "sdk": sdk,
        "reproducibility": reproducibility,
        "probeRun": run_evidence,
    }
    if args.output.parent:
        args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(record, indent=2) + "\n")
    return record
