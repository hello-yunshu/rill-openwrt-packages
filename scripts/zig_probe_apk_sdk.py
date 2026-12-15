#!/usr/bin/env python3
"""Print the official SDK coordinates needed for the apk tool.

The aggregate job has no SDK, and the SDK host tools are launcher scripts with
relative libraries, so copying just the script would be broken. It fetches the
same official SDK as the APK rows (verified against the published digest) and
uses its host apk tool. This helper keeps that selection out of inline shell
Python.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from .zig_probe_matrix import probe_matrix
except ImportError:
    from zig_probe_matrix import probe_matrix


def apk_sdk() -> dict:
    rows = [row for row in probe_matrix()["include"] if row["pkgtype"] == "apk"]
    if not rows:
        raise ValueError("the registry has no APK target")
    # Any APK target ships the same x86_64 host tool; prefer the generic
    # x86_64 one for a stable, predictable URL.
    row = next((item for item in rows if item["package_arch"] == "x86_64"), rows[0])
    result = {
        "release": str(row["release_version"]),
        "target": str(row["openwrt_target"]),
        "subtarget": str(row["openwrt_subtarget"]),
        "prefix": str(row["sdk_prefix"]),
    }
    for value in result.values():
        if not value or any(character in value for character in " '\"\n;`$"):
            raise ValueError("SDK coordinate is not shell safe")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shell", action="store_true", help="print NAME=value lines")
    args = parser.parse_args()
    try:
        values = apk_sdk()
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    if args.shell:
        print(f"release={values['release']}")
        print(f"target={values['target']}")
        print(f"subtarget={values['subtarget']}")
        print(f"prefix={values['prefix']}")
    else:
        print(json.dumps(values, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
