"""Shared synthetic records/evidence for the experimental Zig probe tests.

Nothing here is a build artifact: the digests that describe *committed* inputs
(build parameters, recipe, payload sources, formal Runtime pin) are real, while
package/ELF digests are synthetic. The verifier is expected to accept this only
as experimental evidence and to reject every attempt to make it release
eligible.
"""
import hashlib
from pathlib import Path

from scripts.openwrt_targets import entries
from scripts.zig_probe_profile import (
    PARAMS_PATH,
    PROBE_RUNTIME_FEATURES,
    RECIPE_PATH,
    identity,
    load_params,
    probe_mode,
    sha256_bytes,
    sha256_file,
    source_closure,
)

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")
COMMIT = "f" * 40
MODE = {"x86_64": "native", "aarch64_generic": "qemu-aarch64",
        "arm_cortex-a7_neon-vfpv4": "qemu-arm"}
LOADER = {"x86_64": "/lib/ld-musl-x86_64.so.1", "arm_cortex-a7_neon-vfpv4": "/lib/ld-musl-armhf.so.1"}


def loader_for(arch):
    return LOADER.get(arch, "/lib/ld-musl-aarch64.so.1")



def registry_identities():
    return [tuple(str(row[key]) for key in IDENTITY) for row in entries()]


def payload_sources():
    item = identity(ROOT)
    return [{"path": str(path.relative_to(ROOT)), "sha256": sha256_file(path)}
            for path in source_closure(ROOT / "docs/zig-feasibility/probe", item["entry"])]


def formal_runtime():
    import json
    runtime_path = ROOT / "metadata/rill-runtime.json"
    runtime = json.loads(runtime_path.read_text())
    return {
        "metadata": {"path": "metadata/rill-runtime.json", "sha256": sha256_file(runtime_path)},
        "upstreamCommit": runtime["upstream"]["commit"],
        "versionFile": {"path": "VERSION", "value": (ROOT / "VERSION").read_text().strip()},
        "packageVersion": runtime["package"]["version"],
        "packageRelease": runtime["package"]["release"],
    }


def build_identity():
    import json
    item = identity(ROOT)
    meta = json.loads((ROOT / "metadata/zig-toolchain.json").read_text())
    archive = meta["toolchain"]["archives"]["x86_64-linux"]
    return {
        "profile": "zig",
        "zig": {"version": meta["toolchain"]["version"], "archiveSha256": archive["sha256"],
                "compilerSha256": "c" * 64},
        "defaultFeatures": False,
        "runtimeFeatures": list(PROBE_RUNTIME_FEATURES),
        "sourcePatches": [],
        "dependencies": {"thirdParty": [], "engine": None},
        "wasmEngine": None,
        "payloadSource": payload_sources(),
        "inputs": {
            "buildParams": {"path": PARAMS_PATH, "sha256": sha256_bytes((ROOT / PARAMS_PATH).read_bytes())},
            "recipe": {"path": RECIPE_PATH, "sha256": sha256_file(ROOT / RECIPE_PATH)},
            "renderedRecipeSha256": "d" * 64,
            "entry": item["entry"],
            "optimize": item["optimize"],
            "linkMode": item["linkMode"],
            "zigArgs": list(item["zigArgs"]),
            "linkedLibraries": ["libc"],
        },
    }


def package_identity():
    item = identity(ROOT)
    return {"name": item["name"], "recipe": item["recipe"], "binary": item["binary"],
            "version": item["version"], "release": item["release"],
            "payloadSource": payload_sources()}


def target_row(index, row):
    import json
    item = identity(ROOT)
    arch = row["packageArch"]
    digest = "a" * 64
    meta = json.loads((ROOT / "metadata/zig-toolchain.json").read_text())
    return {
        **{key: row[key] for key in IDENTITY},
        "artifact": f"{item['name']}_{item['version']}-r{item['release']}_{arch}.{row['pkgtype']}"
                    if row["pkgtype"] == "ipk" else f"{item['name']}-{item['version']}-r{item['release']}.apk",
        "sha256": "b" * 64,
        "binary": item["binary"],
        "binarySha256": digest,
        "binarySize": 190000 + index,
        "qualificationState": "PASS",
        "renderedRecipeSha256": "d" * 64,
        "zigTarget": meta["targets"][row["rustTarget"]],
        "interpreter": row.get("elfInterpreter") or loader_for(arch),
        "elfClass": row.get("elfClass", "ELF64"),
        "elfMachine": row["elfMachine"],
        **({"elfABI": row["elfABI"]} if row.get("elfABI") else {}),
        "endianness": "little",
        "sdk": {
            "openwrtVersion": row["openwrtVersion"],
            "archiveSha256": "e" * 64,
            "configurationLogSha256": "f" * 64,
            "sysroot": {"toolchain": f"toolchain-{arch}", "identityFile": "lib/libc.so",
                        "identitySha256": "9" * 64},
            "feeds": {"base": {"commit": "1" * 40, "source": "feeds.conf"},
                      "packages": {"commit": "2" * 40, "source": "feeds.conf"}},
        },
        "packageMetadata": {"name": item["name"], "version": f"{item['version']}-r{item['release']}",
                            "architecture": arch, "conflicts": []},
        "reproducibility": {"checked": True, "runs": 2, "byteIdentical": True,
                            "shippedBinarySha256": digest, "rebuiltBinarySha256": digest},
        "probeRun": {"mode": probe_mode(arch), "binarySha256": digest, "version": item["version"],
                     "selfTest": True, "hashPassed": True,
                     "missingFileExitCode": 1, "unknownCommandExitCode": 1},
    }


def evidence_doc(architectures=None, full=False):
    rows = entries() if full else [row for row in entries()
                                   if row["pkgtype"] == "ipk" and row["packageArch"] in
                                   (architectures or ("x86_64", "aarch64_generic"))]
    targets = [target_row(index, row) for index, row in enumerate(rows)]
    declared = [{key: row[key] for key in IDENTITY} for row in targets]
    return {
        "schemaVersion": 5,
        "evidenceKind": "zig-probe",
        "buildProfile": "zig",
        "qualificationState": "experimental-probe",
        "releaseEligible": False,
        "packageCommit": COMMIT,
        "runId": 7,
        "runAttempt": 1,
        "run": {"workflow": ".github/workflows/zig-probe.yml",
                "registry": "metadata/openwrt-targets.json", "profile": "zig",
                "commit": COMMIT, "runId": 7, "runAttempt": 1},
        "package": package_identity(),
        "formalRuntime": formal_runtime(),
        "matrix": {"registry": "metadata/openwrt-targets.json",
                   "scope": "full" if full else "poc", "targets": declared},
        "build": build_identity(),
        "targets": targets,
    }


def build_records(count, commit=COMMIT):
    """One collector-shaped record per registry row (first ``count`` rows)."""
    records = []
    for index, row in enumerate(entries()[:count]):
        target = target_row(index, row)
        records.append({
            "schemaVersion": 2,
            "buildProfile": "zig",
            "channel": "experimental",
            "packageCommit": commit,
            "workflow": ".github/workflows/zig-probe.yml",
            **{key: target[key] for key in IDENTITY},
            **{key: value for key, value in target.items() if key not in IDENTITY},
            "build": build_identity(),
            "package": package_identity(),
            "formalRuntime": formal_runtime(),
            "sdk": target["sdk"],
            "reproducibility": target["reproducibility"],
            "probeRun": target["probeRun"],
        })
    return records
