#!/usr/bin/env python3
"""Ed25519 attestation over qualification evidence, plus its trust policy.

A signature only proves that *some* key signed the bytes. It does not prove
that the key belongs to the project. The public key and the reported key
source therefore are never trusted on their own: external attestations have to
match a key pinned in metadata/qualification-trust.json, and local test keys
are only accepted in explicitly experimental runs.

Mirrors the repository's feed-signing convention: usign is preferred, openssl
is the documented fallback. Only those two tools are admitted.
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
EXTERNAL_KEY_SOURCE = "external"
TOOL_ALLOWLIST = ("usign", "openssl")
TRUST_STORE = "metadata/qualification-trust.json"
ROOT = Path(__file__).resolve().parents[1]


def canonical_bytes(data: dict) -> bytes:
    payload = {key: value for key, value in data.items() if key != "attestation"}
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def detect_tool(preferred: str | None = None) -> str:
    for candidate in ([preferred] if preferred else []) + list(TOOL_ALLOWLIST):
        if not candidate:
            continue
        if candidate not in TOOL_ALLOWLIST:
            raise ValueError(f"signing tool {candidate!r} is not allowlisted")
        if shutil.which(candidate):
            return candidate
    raise ValueError("no allowlisted Ed25519 signing tool found (need usign or openssl)")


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
    if key_source not in (None, LOCAL_KEY_SOURCE, EXTERNAL_KEY_SOURCE):
        raise ValueError(f"unsupported key source {key_source!r}")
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
        "keySource": key_source or EXTERNAL_KEY_SOURCE,
        "signature": signature,
    }


def load_trust_store(path: Path | None = None, root: Path = ROOT) -> dict:
    """Load the independent trust root; an absent file is an unconfigured root."""
    target = Path(path) if path else root / TRUST_STORE
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schemaVersion") != 1:
        raise ValueError("qualification trust store has an unsupported schema")
    production = data.get("production")
    if not isinstance(production, dict):
        raise ValueError("qualification trust store is missing the production policy")
    if not isinstance(production.get("configured"), bool):
        raise ValueError("qualification trust store production.configured must be a boolean")
    keys = production.get("keys", [])
    if not isinstance(keys, list):
        raise ValueError("qualification trust store production.keys must be a list")
    if production["configured"] and not keys:
        raise ValueError("production trust is enabled but no key is pinned")
    if not production["configured"] and keys:
        raise ValueError("pinned production keys contradict configured=false")
    for key in keys:
        if not isinstance(key, dict) or key.get("tool") not in TOOL_ALLOWLIST:
            raise ValueError("trusted qualification key uses a tool outside the allowlist")
        if not isinstance(key.get("publicKeySha256"), str) or len(key["publicKeySha256"]) != 64:
            raise ValueError("trusted qualification key has an invalid fingerprint")
    return data


def verify(data: dict, attestation: dict, tool: str | None = None) -> list[str]:
    """Verify the signature mathematics only; trust is a separate decision."""
    errors: list[str] = []
    if not isinstance(attestation, dict):
        return ["attestation block missing"]
    if attestation.get("algorithm") != "ed25519":
        errors.append("attestation algorithm is not ed25519")
    if attestation.get("canonicalization") != CANONICALIZATION:
        errors.append("attestation canonicalization changed")
    if attestation.get("tool") not in TOOL_ALLOWLIST:
        errors.append("attestation signing tool is not allowlisted")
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


def trust_errors(attestation: dict, store: dict, allow_local_test_key: bool) -> list[str]:
    """Decide whether the signing key is trusted, independent of the evidence.

    ``keySource`` inside the evidence is the signer's own claim, so it selects
    a policy but never grants trust by itself: an ``external`` claim has to be
    backed by a pinned fingerprint, and ``local-test`` has to be admitted by the
    caller for experimental evidence.
    """
    errors: list[str] = []
    source = attestation.get("keySource")
    fingerprint = attestation.get("publicKeySha256")
    if source == LOCAL_KEY_SOURCE:
        if not allow_local_test_key:
            errors.append("local test signing key is not a trusted qualification key")
        return errors
    if source != EXTERNAL_KEY_SOURCE:
        return errors + [f"unsupported attestation keySource {source!r}"]
    production = store.get("production", {})
    if not production.get("configured"):
        return errors + ["no trusted production qualification key is configured; external attestation is untrusted"]
    for key in production.get("keys", []):
        if key.get("publicKeySha256") == fingerprint and key.get("tool") == attestation.get("tool"):
            return errors
    return errors + ["attestation public key is not in the production trust store"]
