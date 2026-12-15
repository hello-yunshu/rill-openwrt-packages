#!/usr/bin/env python3
"""Run the experimental Zig probe binary taken from the real package.

Checking that a package merely unpacks is not execution evidence. This script
extracts the payload from the built IPK/APK, runs it under the host or under
QEMU with the SDK's own musl loader, and requires the real stdout, exit codes
and a negative case to match. A probe that keeps going after a failure would
be caught here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from .inspect_zig_probe_package import apk_identity, ipk
    from .zig_probe_profile import identity
except ImportError:
    from inspect_zig_probe_package import apk_identity, ipk
    from zig_probe_profile import identity

QEMU = {
    "x86_64": None,
    "aarch64_generic": "qemu-aarch64",
    "arm_cortex-a7_neon-vfpv4": "qemu-arm",
}
KNOWN_SHA256 = hashlib.sha256(b"rill-model-pack:v1").hexdigest()


def payload_binary(package: Path, pkgtype: str, apk_tool: str, destination: Path) -> bytes:
    item = identity()
    if pkgtype == "ipk":
        _, payload = ipk(package.read_bytes())
    elif pkgtype == "apk":
        _, payload = apk_identity(package, apk_tool, item["name"])
    else:
        raise ValueError("unsupported package type")
    binary = payload.get(item["binary"].lstrip("/"))
    if binary is None:
        raise ValueError("package payload is missing the probe binary")
    destination.write_bytes(binary)
    destination.chmod(0o755)
    return binary


def run(binary: Path, args: list[str], mode: str, qemu: Path | None, sysroot: Path | None,
        loader: Path | None = None) -> subprocess.CompletedProcess:
    command = [str(binary), *args]
    if mode != "native":
        if qemu is None or not qemu.is_file():
            raise ValueError(f"{mode} needs a qemu interpreter")
        command = [str(qemu)]
        if sysroot is not None:
            command += ["-L", str(sysroot)]
        command += [str(binary), *args]
    elif loader is not None:
        # The runner is glibc but the probe links against the SDK's musl, so it
        # is started through the very loader it was linked for.
        if not loader.is_file():
            raise ValueError("the SDK musl loader is missing")
        command = [str(loader), "--library-path", str(loader.parent), str(binary), *args]
    return subprocess.run(command, capture_output=True, text=True, timeout=120)


def execute(package: Path, arch: str, pkgtype: str, mode: str, qemu: Path | None,
            sysroot: Path | None, apk_tool: str, loader: Path | None = None) -> dict:
    item = identity()
    expected_mode = QEMU.get(arch)
    if expected_mode is None and mode != "native":
        raise ValueError(f"{arch} must run natively")
    if expected_mode is not None and mode != expected_mode:
        raise ValueError(f"{arch} needs {expected_mode}, not {mode}")
    with tempfile.TemporaryDirectory(prefix="rill-zig-probe-run-") as directory:
        binary = Path(directory) / "runtime-probe"
        payload_binary(package, pkgtype, apk_tool, binary)
        binary_sha = hashlib.sha256(binary.read_bytes()).hexdigest()

        version = run(binary, ["--version"], mode, qemu, sysroot, loader)
        wanted = f"rill-zig-probe {item['version']}\n"
        if version.returncode != 0 or version.stdout != wanted:
            raise ValueError(f"probe --version output mismatch: {version.stdout!r} {version.stderr!r}")

        self_test = run(binary, ["--self-test"], mode, qemu, sysroot, loader)
        if self_test.returncode != 0:
            raise ValueError(f"probe --self-test failed: {self_test.stderr!r}")
        try:
            report = json.loads(self_test.stdout)
        except json.JSONDecodeError as error:
            raise ValueError(f"probe --self-test returned invalid JSON: {error}") from error
        if report.get("ok") is not True or report.get("sha256") != KNOWN_SHA256:
            raise ValueError(f"probe --self-test reported a wrong result: {report!r}")

        fixture = Path(directory) / "hash-fixture.bin"
        fixture.write_bytes(b"rill-openwrt-zig-probe\n")
        digest = run(binary, ["--hash", str(fixture)], mode, qemu, sysroot, loader)
        wanted_sha = hashlib.sha256(fixture.read_bytes()).hexdigest()
        if digest.returncode != 0:
            raise ValueError(f"probe --hash failed: {digest.stderr!r}")
        if json.loads(digest.stdout).get("sha256") != wanted_sha:
            raise ValueError("probe --hash reported a wrong digest")

        missing = run(binary, ["--hash", str(Path(directory) / "absent.bin")], mode, qemu, sysroot, loader)
        if missing.returncode == 0:
            raise ValueError("probe must fail when the requested file cannot be read")
        unknown = run(binary, ["--not-a-command"], mode, qemu, sysroot, loader)
        if unknown.returncode == 0:
            raise ValueError("probe must fail on an unknown command")

        return {
            "mode": mode,
            "interpreter": loader.name if loader is not None else (None if qemu is None else qemu.name),
            "binarySha256": binary_sha,
            "version": item["version"],
            "selfTest": True,
            "hashPassed": True,
            "missingFileExitCode": missing.returncode,
            "unknownCommandExitCode": unknown.returncode,
            "stdoutSha256": hashlib.sha256(version.stdout.encode()).hexdigest(),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--pkgtype", choices=("ipk", "apk"), required=True)
    parser.add_argument("--architecture", required=True)
    parser.add_argument("--mode", choices=("native", "qemu-aarch64", "qemu-arm"), required=True)
    parser.add_argument("--qemu", type=Path)
    parser.add_argument("--loader", type=Path)
    parser.add_argument("--sysroot", type=Path)
    parser.add_argument("--apk", default="apk")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = execute(args.package, args.architecture, args.pkgtype, args.mode,
                         args.qemu, args.sysroot, args.apk, args.loader)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
