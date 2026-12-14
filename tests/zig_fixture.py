"""Shared synthetic records for Zig pipeline tests."""
import hashlib
from pathlib import Path

from scripts.openwrt_targets import entries

ROOT = Path(__file__).resolve().parents[1]
PROBE = "docs/zig-feasibility/probe/runtime_probe.zig"
IDENTITY = ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")


def registry_identities():
    return [tuple(str(row[key]) for key in IDENTITY) for row in entries()]


def build_records(count):
    rows = entries()[:count]
    digest = hashlib.sha256((ROOT / PROBE).read_bytes()).hexdigest()
    records = []
    for index, row in enumerate(rows):
        arch = row["packageArch"]
        records.append({
            "schemaVersion": 2, "buildProfile": "zig", "channel": "stable",
            **{key: row[key] for key in IDENTITY},
            "artifact": f"rill-runtime-{row['openwrtVersion']}-{arch}.{row['pkgtype']}",
            "sha256": "a" * 64, "binarySha256": "b" * 64, "binarySize": 190000 + index,
            "interpreter": row.get("elfInterpreter") or "/lib/ld-musl-x86_64.so.1",
            "elfClass": row.get("elfClass", "ELF64"), "elfMachine": row["elfMachine"],
            "endianness": "little",
            "packageMetadata": {"name": "rill-runtime", "version": "1.5.6-r11",
                                "architecture": arch, "conflicts": ["rill-runtime-preview"]},
            "qualificationState": "PASS", "binary": "/usr/bin/rill-runtime",
            "package": {"name": "rill-runtime", "recipe": "package/rill-runtime/Makefile",
                        "binary": "/usr/bin/rill-runtime", "version": "1.5.6", "release": 11},
            "upstream": {"repository": "hello-yunshu/rill-ml", "version": "1.5.6",
                         "commit": "a2fb93a46938cbce05696c113876ab00d5c80702",
                         "tag": "stable-main-a2fb93a", "sourceType": "immutable-git-commit",
                         "sourcePatches": []},
            "build": {"profile": "zig",
                      "zig": {"version": "0.17.1", "optimize": "ReleaseSmall", "linkMode": "dynamic-musl"},
                      "defaultFeatures": True, "runtimeFeatures": ["bandit"],
                      "sourcePatches": [], "dependencies": {"thirdParty": [], "engine": None},
                      "wasmEngine": None, "payloadSource": [{"path": PROBE, "sha256": digest}]},
            "sdk": {"openwrtVersion": row["openwrtVersion"], "archiveSha256": "c" * 64,
                    "configurationLogSha256": "d" * 64},
            "reproducibility": {"checked": True, "runs": 2, "rebuiltBinarySha256": "b" * 64,
                                "shippedBinarySha256": "b" * 64, "byteIdentical": True},
        })
    return records
