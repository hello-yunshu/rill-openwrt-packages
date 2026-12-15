#!/usr/bin/env python3
"""Validate the downloaded probe evidence tree before assembly.

Each registered target must upload exactly one package and one record, in its
own directory, from the current commit, with the isolated probe identity. A
missing row, a duplicated row, a same-named APK overwriting another target or
a record from another commit all fail here rather than in the verifier.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from .openwrt_targets import entries
    from .zig_probe_profile import PROBE_QUALIFICATION_STATE, expected_artifact, row_directory
except ImportError:
    from openwrt_targets import entries
    from zig_probe_profile import PROBE_QUALIFICATION_STATE, expected_artifact, row_directory

IDENTITY = ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")


def check(directory: Path, head: str) -> dict:
    expected = {row_directory(row): row for row in entries()}
    actual = {path.name: path for path in Path(directory).iterdir() if path.is_dir()}
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    if missing or extra:
        raise ValueError(f"row set mismatch; missing={missing} extra={extra}")
    packages = 0
    for name, row in expected.items():
        files = sorted(path.name for path in actual[name].iterdir() if path.is_file())
        found = [item for item in files if item.endswith("." + row["pkgtype"])]
        records = [item for item in files if item.startswith("target-qualification-") and item.endswith(".json")]
        if len(found) != 1 or len(records) != 1:
            raise ValueError(f"{name}: expected exactly one package and one record, got {files}")
        if not expected_artifact(row["packageArch"], row["pkgtype"]).match(found[0]):
            raise ValueError(f"{name}: package {found[0]} is not the isolated probe package")
        data = json.loads((actual[name] / records[0]).read_text(encoding="utf-8"))
        if data.get("packageCommit") != head:
            raise ValueError(f"{name}: record belongs to another commit")
        if data.get("channel") != "experimental":
            raise ValueError(f"{name}: record is not experimental")
        if data.get("buildProfile") != "zig":
            raise ValueError(f"{name}: record is not the zig probe profile")
        for key in IDENTITY:
            if data.get(key) != row[key]:
                raise ValueError(f"{name}: record identity differs for {key}")
        packages += 1
    return {"targets": packages, "directory": str(directory)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--head", required=True)
    args = parser.parse_args()
    try:
        result = check(args.directory, args.head)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
