#!/usr/bin/env python3
"""Inspect the bytes of an experimental Zig probe package.

The Stable inspector is bound to the Runtime's ownership contract
(``usr/bin/rill-runtime`` plus the Stable channel marker). The probe owns a
different path and marker, so it gets its own strict reader instead of
loosening the Runtime one. Anything that looks like the Stable package is
rejected outright.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

try:
    from .inspect_runtime_package import LIMIT, elf_identity, sha, tar_members
    from .zig_probe_profile import identity
except ImportError:
    from inspect_runtime_package import LIMIT, elf_identity, sha, tar_members
    from zig_probe_profile import identity


def ipk(raw: bytes) -> tuple[dict, dict[str, bytes]]:
    if raw.startswith(b"!<arch>\n"):
        members: dict[str, bytes] = {}
        offset = 8
        while offset < len(raw):
            header = raw[offset:offset + 60]
            if len(header) != 60 or header[58:] != b"`\n":
                raise ValueError("invalid ar header")
            name = header[:16].decode().strip().rstrip("/")
            size = int(header[48:58])
            offset += 60
            if size < 0 or name in members or offset + size > len(raw):
                raise ValueError("invalid ar member")
            members[name] = raw[offset:offset + size]
            offset += size + (size % 2)
    else:
        members = tar_members(raw)
    selected = []
    for kind in ("control", "data"):
        matches = [content for name, content in members.items() if name.startswith(kind + ".tar")]
        if len(matches) != 1:
            raise ValueError("expected exactly one " + kind + " archive")
        selected.append(tar_members(matches[0]))
    controls, payload = selected
    if set(controls) - {"control", "conffiles", "postinst", "prerm", "postrm", "preinst"}:
        raise ValueError("unexpected control member")
    fields = {}
    for line in controls["control"].decode().splitlines():
        if not line or line[0].isspace():
            continue
        key, separator, value = line.partition(":")
        if not separator or key in fields:
            raise ValueError("invalid/duplicate package metadata")
        fields[key] = value.strip()
    conflicts = sorted(filter(None, re.split(r"[\s,]+", fields.get("Conflicts", "").strip())))
    metadata = {
        "name": fields["Package"],
        "version": fields["Version"],
        "architecture": fields["Architecture"],
        "conflicts": conflicts,
    }
    return metadata, payload


def apk_identity(path: Path, tool: str, expected_name: str) -> tuple[dict, dict[str, bytes]]:
    record = json.loads(subprocess.check_output(
        [tool, "--allow-untrusted", "adbdump", "--format", "json", str(path)], text=True))
    found = []

    def visit(value):
        if isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            if value.get("name") == expected_name and "version" in value and (
                    "arch" in value or "architecture" in value):
                depends = value.get("depends", value.get("dependencies", []))
                if isinstance(depends, str):
                    depends = [depends]
                conflicts = []
                for dependency in depends if isinstance(depends, list) else []:
                    if isinstance(dependency, str) and dependency.startswith("!"):
                        conflicts.append(re.split(r"[<=>~]", dependency[1:], maxsplit=1)[0])
                found.append({
                    "name": expected_name,
                    "version": value["version"],
                    "architecture": value.get("architecture", value.get("arch")),
                    "conflicts": sorted(set(filter(None, conflicts))),
                })
            for item in value.values():
                visit(item)

    visit(record)
    if len(found) != 1:
        raise ValueError("expected exactly one APK package identity")
    with tempfile.TemporaryDirectory() as directory:
        subprocess.run([tool, "--allow-untrusted", "extract", "--destination", directory, str(path)],
                       check=True, capture_output=True)
        payload = {}
        for file in Path(directory).rglob("*"):
            if file.is_symlink():
                raise ValueError("APK payload cannot contain symlinks")
            if file.is_dir():
                continue
            if not file.is_file() or file.stat().st_size > LIMIT:
                raise ValueError("invalid APK payload")
            payload[str(file.relative_to(directory))] = file.read_bytes()
    return found[0], payload


def probe_payload(payload: dict[str, bytes], item: dict, pkgtype: str) -> bytes:
    binary_path = item["binary"].lstrip("/")
    marker_path = f"usr/share/{item['name']}/channel"
    marker = payload.get(marker_path)
    if marker != (item["channel"] + "\n").encode():
        raise ValueError("probe channel marker missing or mismatched")
    metadata_files: list[str] = []
    if pkgtype == "apk":
        owner_list = f"lib/apk/packages/{item['name']}.list"
        if owner_list not in payload:
            raise ValueError("APK ownership list missing")
        expected = {b"/" + binary_path.encode(), b"/" + marker_path.encode()}
        if set(payload[owner_list].splitlines()) != expected:
            raise ValueError("APK ownership list differs from the probe payload")
        metadata_files.append(owner_list)
    expected_files = {binary_path, marker_path, *metadata_files}
    if set(payload) != expected_files:
        raise ValueError("probe package must own only its binary and channel marker")
    binary = payload[binary_path]
    if any(name == "usr/bin/rill-runtime" for name in payload):
        raise ValueError("probe package must not install the Stable binary path")
    return binary


def inspect(path: Path, arch: str, pkgtype: str, apk_tool: str = "apk") -> dict:
    item = identity()
    if path.suffix.removeprefix(".") != pkgtype:
        raise ValueError("package suffix differs from the declared package type")
    if path.stat().st_size > LIMIT:
        raise ValueError("package exceeds inspection limit")
    raw = path.read_bytes()
    metadata, payload = ipk(raw) if pkgtype == "ipk" else apk_identity(path.resolve(), apk_tool, item["name"])
    expected_conflicts = []
    if metadata != {
        "name": item["name"],
        "version": f"{item['version']}-r{item['release']}",
        "architecture": arch,
        "conflicts": expected_conflicts,
    }:
        raise ValueError("real package metadata mismatch: " + repr(metadata))
    binary = probe_payload(payload, item, pkgtype)
    return {
        "artifact": path.name,
        "sha256": sha(raw),
        "binary": item["binary"],
        "binarySha256": sha(binary),
        "binarySize": len(binary),
        "packageMetadata": metadata,
        **elf_identity(binary, arch),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--architecture", required=True)
    parser.add_argument("--pkgtype", choices=("ipk", "apk"), required=True)
    parser.add_argument("--apk", default="apk")
    args = parser.parse_args()
    print(json.dumps(inspect(args.package, args.architecture, args.pkgtype, args.apk), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
