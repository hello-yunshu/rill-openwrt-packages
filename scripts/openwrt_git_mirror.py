#!/usr/bin/env python3
"""Reproduce OpenWrt's normalized git source archive and hash it."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def _run(args: list[str], cwd: Path) -> None:
    subprocess.run(args, cwd=cwd, check=True)


def _force_root_longlink_headers(tar_data: bytes) -> bytes:
    """Apply OpenWrt tools/tar's reproducibility patch to GNU long-name headers."""
    output = bytearray()
    pos = 0
    while pos + 512 <= len(tar_data):
        block = bytearray(tar_data[pos:pos + 512])
        if not any(block):
            output.extend(tar_data[pos:])
            return bytes(output)
        size_field = bytes(block[124:136]).split(b"\0", 1)[0].strip() or b"0"
        try:
            size = int(size_field, 8)
        except ValueError as error:
            raise RuntimeError(f"invalid tar size header at offset {pos}") from error
        if block[156:157] in (b"L", b"K"):
            block[265:297] = b"root\0" + bytes(27)
            block[297:329] = b"root\0" + bytes(27)
            block[148:156] = b"        "
            block[148:156] = f"{sum(block):06o}\0 ".encode()
        output.extend(block)
        pos += 512
        data_size = (size + 511) // 512 * 512
        output.extend(tar_data[pos:pos + data_size])
        pos += data_size
    raise RuntimeError("truncated tar archive")


def mirror_sha256(repo_url: str, commit: str, subdir: str) -> str:
    """Return the SHA-256 of the .tar.zst archive OpenWrt would cache.

    This intentionally mirrors include/download.mk's rawgit fallback: git
    archive first (so export-ignore rules apply), materialize submodules,
    remove repository metadata, then create a sorted, owner-normalized tar
    compressed with zstd's ultra-20 settings.
    """
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise RuntimeError(f"invalid immutable git commit: {commit}")
    if not subdir or Path(subdir).name != subdir:
        raise RuntimeError(f"invalid source subdirectory: {subdir}")
    missing = [tool for tool in ("git", "tar", "zstd") if shutil.which(tool) is None]
    if missing:
        raise RuntimeError("missing required archive tools: " + ", ".join(missing))

    with tempfile.TemporaryDirectory(prefix="rill-openwrt-git-") as tmp_name:
        tmp = Path(tmp_name)
        checkout = tmp / subdir
        git_archive = tmp / f"{subdir}.tar.git"
        output = tmp / f"{subdir}.tar.zst"

        _run(["git", "clone", "--filter=blob:none", repo_url, subdir], tmp)
        _run(["git", "checkout", commit], checkout)
        timestamp = subprocess.check_output(
            ["git", "log", "-1", "--no-show-signature", "--format=@%ct"],
            cwd=checkout,
            text=True,
        ).strip()
        _run(["git", "config", "core.abbrev", "8"], checkout)
        _run(
            ["git", "archive", "--format=tar", "HEAD", f"--output=../{subdir}.tar.git"],
            checkout,
        )
        subprocess.run(
            [
                "tar",
                "--numeric-owner",
                "--owner=0",
                "--group=0",
                "--ignore-failed-read",
                "-C",
                subdir,
                "-f",
                f"{subdir}.tar.git",
                "-r",
                ".git",
                ".gitmodules",
            ],
            cwd=tmp,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        shutil.rmtree(checkout)
        checkout.mkdir()
        _run(["tar", "-C", subdir, "-xf", f"{subdir}.tar.git"], tmp)
        _run(["git", "submodule", "update", "--init", "--recursive", "--"], checkout)
        shutil.rmtree(checkout / ".git", ignore_errors=True)
        (checkout / ".gitmodules").unlink(missing_ok=True)

        tar_command = [
            "tar",
            "--numeric-owner",
            "--owner=0",
            "--group=0",
            "--mode=a-s",
            "--sort=name",
            f"--mtime={timestamp}",
            "-c",
            subdir,
        ]
        zstd_command = ["zstd", "-T0", "--ultra", "-20", "-c"]
        tar_result = subprocess.run(
            tar_command,
            cwd=tmp,
            stdout=subprocess.PIPE,
            check=True,
        )
        normalized_tar = _force_root_longlink_headers(tar_result.stdout)
        with output.open("wb") as destination:
            subprocess.run(
                zstd_command,
                cwd=tmp,
                input=normalized_tar,
                stdout=destination,
                check=True,
            )

        digest = hashlib.sha256()
        with output.open("rb") as archive:
            while chunk := archive.read(1024 * 1024):
                digest.update(chunk)
        return digest.hexdigest()
