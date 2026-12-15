#!/usr/bin/env python3
"""Emit the CI matrix for the experimental Zig probe gate.

The target list comes from metadata/openwrt-targets.json; only the Zig triple
is added, from metadata/zig-toolchain.json. There is no second platform list.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

try:
    from .openwrt_targets import matrix
    from .zig_probe_profile import load_params
except ImportError:
    from openwrt_targets import matrix
    from zig_probe_profile import load_params

ROOT = Path(__file__).resolve().parents[1]


def probe_matrix(root: Path = ROOT) -> dict:
    mapping = json.loads((root / "metadata/zig-toolchain.json").read_text(encoding="utf-8"))["targets"]
    rows = matrix()
    for row in rows:
        triple = mapping.get(str(row["rust_target"]))
        if not triple:
            raise ValueError(f"no pinned Zig triple for {row['rust_target']}")
        row["zig_target"] = triple
    return {"include": rows}


def main() -> int:
    try:
        load_params(ROOT)
        print(json.dumps(probe_matrix(), separators=(",", ":")))
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
