#!/usr/bin/env python3
"""Download an official artifact with bounded retries and digest verification.

The experimental Zig gate fetches the Zig archive, the SDK checksum list, the
SDK tarball and (in the aggregate job) the SDK that carries the apk tool. The
OpenWrt CDN occasionally answers HTTP/2 with PROTOCOL_ERROR (curl 92), which is
a transport failure, not a reason to weaken verification.

Policy enforced here:

* bounded attempts (default 5), exponential backoff capped at 30 seconds;
* a connect timeout and a per-attempt total timeout;
* sticky HTTP/1.1 fallback after a curl 92 transport error;
* HTTPS only, never ``--insecure``, no digest bypass;
* partial files are deleted on failure, and the target path is only created by
  an atomic rename after the SHA-256 check succeeds.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HTTP2_PROTOCOL_ERROR = 92
BACKOFF_CAP_SECONDS = 30


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run_curl(url: str, output: Path, connect_timeout: int, max_time: int, http1: bool) -> int:
    command = [
        "curl", "--fail", "--location", "--silent", "--show-error",
        "--retry", "0",
        "--connect-timeout", str(connect_timeout),
        "--max-time", str(max_time),
        # Official artifacts are HTTPS only; this also blocks a redirect that
        # would silently downgrade the transport.
        "--proto", "=https", "--tlsv1.2",
    ]
    if http1:
        command.append("--http1.1")
    command += ["--output", str(output), url]
    return subprocess.run(command).returncode


def _sleep(seconds: int) -> None:
    time.sleep(seconds)


def fetch(url: str, output: Path, sha256: str | None = None, attempts: int = 5,
          connect_timeout: int = 20, max_time: int = 900, max_size: int | None = None,
          http1: bool = False, label: str | None = None) -> dict:
    if not re.fullmatch(r"https://[^\s]+", url):
        raise ValueError("only absolute https URLs are accepted")
    if attempts < 1 or attempts > 10:
        raise ValueError("attempts must be between 1 and 10")
    if sha256 is not None and not re.fullmatch(r"[a-f0-9]{64}", sha256):
        raise ValueError("expected sha256 must be 64 lowercase hex characters")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(output.name + ".part")
    name = label or output.name
    last_error = "no attempt was made"
    for attempt in range(1, attempts + 1):
        partial.unlink(missing_ok=True)
        code = _run_curl(url, partial, connect_timeout, max_time, http1)
        if code == 0 and partial.is_file():
            size = partial.stat().st_size
            if size == 0:
                last_error = "downloaded file is empty"
            elif max_size is not None and size > max_size:
                partial.unlink(missing_ok=True)
                raise ValueError(f"{name} is {size} bytes, above the {max_size} byte limit")
            elif sha256 is not None and sha256_file(partial) != sha256:
                last_error = "SHA-256 does not match the expected digest"
            else:
                os.replace(partial, output)
                print(f"{name}: fetched on attempt {attempt} ({size} bytes)")
                return {"attempts": attempt, "size": size, "http1": http1}
        elif code == HTTP2_PROTOCOL_ERROR and not http1:
            # Transport-level HTTP/2 breakage: retry the same source over
            # HTTP/1.1 and stay there for the remaining attempts.
            http1 = True
            last_error = "HTTP/2 PROTOCOL_ERROR (curl 92); retrying over HTTP/1.1"
        else:
            last_error = f"curl exited with {code}"
        partial.unlink(missing_ok=True)
        if attempt < attempts:
            delay = min(BACKOFF_CAP_SECONDS, 2 ** attempt)
            print(f"{name}: attempt {attempt} failed ({last_error}); retrying in {delay}s", file=sys.stderr)
            _sleep(delay)
    raise RuntimeError(f"{name}: giving up after {attempts} attempts; last error: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sha256")
    parser.add_argument("--attempts", type=int, default=5)
    parser.add_argument("--connect-timeout", type=int, default=20)
    parser.add_argument("--max-time", type=int, default=900)
    parser.add_argument("--max-size", type=int)
    parser.add_argument("--http1.1", dest="http1", action="store_true")
    parser.add_argument("--label")
    args = parser.parse_args()
    try:
        fetch(args.url, args.output, args.sha256, args.attempts, args.connect_timeout,
              args.max_time, args.max_size, args.http1, args.label)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
