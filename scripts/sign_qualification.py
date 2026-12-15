#!/usr/bin/env python3
"""Sign (or inspect) a qualification manifest with Ed25519.

Production keys follow the repository rule: they live outside the tree and are
never committed. When no production key is provisioned, use
`--generate-local-key DIR` and pass `--key-source local-test`; the verifier
rejects such evidence unless `--allow-local-test-key` is given explicitly.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qualification_attestation import LOCAL_KEY_SOURCE, generate_key, sign  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qualification", nargs="?", type=Path)
    parser.add_argument("--private-key", type=Path)
    parser.add_argument("--public-key", type=Path)
    parser.add_argument("--tool")
    parser.add_argument("--key-source", choices=("local-test", "external"), default="external")
    parser.add_argument("--generate-local-key", type=Path)
    args = parser.parse_args()
    if args.generate_local_key:
        keys = generate_key(args.generate_local_key, args.tool)
        print(json.dumps({key: str(value) for key, value in keys.items()}, indent=2))
        return 0
    if not args.qualification or not args.private_key or not args.public_key:
        parser.error("qualification, --private-key and --public-key are required")
    data = json.loads(args.qualification.read_text())
    data.pop("attestation", None)
    data["attestation"] = sign(data, args.private_key, args.public_key, args.tool, args.key_source)
    args.qualification.write_text(json.dumps(data, indent=2) + "\n")
    print(f"signed {args.qualification} with {data['attestation']['tool']} ({data['attestation']['publicKeySha256'][:16]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
