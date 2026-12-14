#!/usr/bin/env python3
"""Ed25519 attestation over qualification evidence.

Mirrors the repository's feed-signing convention: usign is preferred, openssl
is the documented fallback for hosts without OpenWrt's signing tool. The
signature covers a canonical JSON rendering of every field except the
attestation block itself, so rewriting profile, payload hashes or engine
evidence invalidates it.
"""
from __future__ import annotations

import base64
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

CANONICALIZATION = "json-sorted-compact-utf8-excluding-attestation"
LOCAL_KEY_SOURCE = "local-test"


def canonical_bytes(data: dict) -> bytes:
    payload = {key: value for key, value in data.items() if key != "attestation"}
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def detect_tool(preferred: str | None = None) -> str:
    for candidate in ([preferred] if preferred else []) + ["usign", "openssl"]:
        if candidate and shutil.which(candidate):
            return candidate
    raise ValueError("no Ed25519 signing tool found (need usign or openssl)")


def generate_key(directory: Path, tool: str | None = None) -> dict:
    """Create a throwaway key pair; never commit the private half."""
    directory.mkdir(parents=True, exist_ok=True)
    tool = detect_tool(tool)
    private = directory / "qualification-signing.key"
    public = directory / "qualification-signing.pub"
    if tool == "usign":
        subprocess.run([tool, "-G", "-p", str(public), "-s", str(private)], check=True, capture_output=True)
    else:
        subprocess.run([tool, "genpkey", "-algorithm", "ED25519", "-out", str(private)], check=True, capture_output=True)
        subprocess.run([tool, "pkey", "-in", str(private), "-pubout", "-out", str(public)], check=True, capture_output=True)
    return {"tool": tool, "private": private, "public": public}


def _run_sign(tool: str, message: Path, private: Path, signature: Path) -> None:
    if tool == "usign":
        subprocess.run([tool, "-S", "-m", str(message), "-s", str(private), "-x", str(signature)], check=True, capture_output=True)
    else:
        subprocess.run([tool, "pkeyutl", "-sign", "-inkey", str(private), "-rawin", "-in", str(message), "-out", str(signature)], check=True, capture_output=True)


def _run_verify(tool: str, message: Path, public: Path, signature: Path) -> bool:
    if tool == "usign":
        completed = subprocess.run([tool, "-V", "-m", str(message), "-p", str(public), "-x", str(signature)], capture_output=True)
    else:
        completed = subprocess.run([tool, "pkeyutl", "-verify", "-pubin", "-inkey", str(public), "-rawin", "-in", str(message), "-sigfile", str(signature)], capture_output=True)
    return completed.returncode == 0


def sign(data: dict, private_key: Path, public_key: Path, tool: str | None = None, key_source: str | None = None) -> dict:
    tool = detect_tool(tool)
    message = canonical_bytes(data)
    with tempfile.TemporaryDirectory(prefix="rill-attestation-") as directory:
        message_path = Path(directory) / "message.json"
        message_path.write_bytes(message)
        signature_path = Path(directory) / "signature.bin"
        _run_sign(tool, message_path, private_key, signature_path)
        signature = base64.b64encode(signature_path.read_bytes()).decode("ascii")
    public = public_key.read_bytes()
    return {
        "algorithm": "ed25519",
        "tool": tool,
        "canonicalization": CANONICALIZATION,
        "publicKey": public.decode("utf-8"),
        "publicKeySha256": hashlib.sha256(public).hexdigest(),
        "keySource": key_source or "external",
        "signature": signature,
    }


def verify(data: dict, attestation: dict, tool: str | None = None) -> list[str]:
    errors: list[str] = []
    if not isinstance(attestation, dict):
        return ["attestation block missing"]
    if attestation.get("algorithm") != "ed25519":
        errors.append("attestation algorithm is not ed25519")
    if attestation.get("canonicalization") != CANONICALIZATION:
        errors.append("attestation canonicalization changed")
    public_text = attestation.get("publicKey")
    signature_text = attestation.get("signature")
    if not isinstance(public_text, str) or not isinstance(signature_text, str):
        return errors + ["attestation key or signature missing"]
    try:
        signature = base64.b64decode(signature_text, validate=True)
    except ValueError:
        return errors + ["attestation signature is not base64"]
    public_bytes = public_text.encode("utf-8")
    if hashlib.sha256(public_bytes).hexdigest() != attestation.get("publicKeySha256"):
        errors.append("attestation public key digest mismatch")
    try:
        selected = detect_tool(tool or attestation.get("tool"))
    except ValueError as error:
        return errors + [str(error)]
    with tempfile.TemporaryDirectory(prefix="rill-attestation-verify-") as directory:
        message_path = Path(directory) / "message.json"
        message_path.write_bytes(canonical_bytes(data))
        public_path = Path(directory) / "public.pem"
        public_path.write_bytes(public_bytes)
        signature_path = Path(directory) / "signature.bin"
        signature_path.write_bytes(signature)
        if not _run_verify(selected, message_path, public_path, signature_path):
            errors.append("attestation signature does not cover the current evidence")
    return errors
