#!/usr/bin/env python3
"""Advance the canonical package pin to upstream rill-ml automatically.

The feed pins an immutable rill-ml commit instead of following main at build
time, so every upstream change needs a reviewed commit that moves the pin and
bumps the package release.  That review is mechanical: reuse the same
build-relevant classification as the drift guard, rewrite the recipe,
metadata and the two version tables, and let the normal qualification and
release pipeline publish the result.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:  # executed as a script
    from atomic_update import replace_files
    from check_upstream_version import (
        build_relevant_changes,
        changed_files,
        latest_main_commit,
        latest_release,
    )
    from openwrt_git_mirror import mirror_sha256
except ImportError:  # imported as scripts.pin_upstream from tests
    from scripts.atomic_update import replace_files
    from scripts.check_upstream_version import (
        build_relevant_changes,
        changed_files,
        latest_main_commit,
        latest_release,
    )
    from scripts.openwrt_git_mirror import mirror_sha256

ROOT = Path(__file__).resolve().parents[1]
METADATA = Path("metadata/rill-runtime.json")
RECIPE = Path("package/rill-runtime/Makefile")
VERSION_FILE = Path("VERSION")
READMES = (Path("README.md"), Path("README.en.md"))
MANAGER_RECIPE = Path("package/rill-runtime-manager/Makefile")
RELEASE_NOTES = Path("docs/release-notes")
# Owned by the Release README Sync workflow: these blocks must keep
# describing the latest *published* release, not the pending pin.
RELEASE_MARKERS = (
    ("<!-- release-version:start -->", "<!-- release-version:end -->"),
    ("<!-- release-download:start -->", "<!-- release-download:end -->"),
)


def read_metadata(root: Path) -> dict[str, object]:
    return json.loads((root / METADATA).read_text(encoding="utf-8"))


def plan(root: Path) -> dict[str, object]:
    metadata = read_metadata(root)
    upstream = metadata["upstream"]
    package = metadata["package"]
    assert isinstance(upstream, dict) and isinstance(package, dict)
    commit = latest_main_commit()
    drift = build_relevant_changes(changed_files(str(upstream["commit"]), commit))
    version = str(latest_release()["tag_name"]).lstrip("v")
    if not drift:
        return {"changed": False, "commit": commit, "version": version}
    current_version = str(package["version"])
    if version != current_version and _version_key(version) <= _version_key(current_version):
        raise RuntimeError(f"upstream Stable {version} does not advance {current_version}")
    release = 1 if version != current_version else int(str(package["release"])) + 1
    mirror_hash = mirror_sha256(str(upstream["repository"]), commit, f"rill-ml-{commit}")
    return {
        "changed": True,
        "commit": commit,
        "version": version,
        "release": release,
        "mirrorHash": mirror_hash,
        "drift": drift,
        "previousVersion": current_version,
        "previousRelease": int(str(package["release"])),
    }


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _split_release_blocks(path: Path, text: str) -> list[tuple[bool, str]]:
    """Split README text into (protected, segment) pairs around release markers."""
    spans: list[tuple[int, int]] = []
    for start, end in RELEASE_MARKERS:
        start_count = text.count(start)
        end_count = text.count(end)
        if start_count == 0 and end_count == 0:
            continue
        if start_count != 1 or end_count != 1:
            raise RuntimeError(
                f"{path}: release marker {start!r} must appear exactly once with its end marker"
            )
        begin = text.index(start)
        finish = text.index(end) + len(end)
        if finish <= begin:
            raise RuntimeError(f"{path}: release marker {end!r} appears before {start!r}")
        spans.append((begin, finish))
    spans.sort()
    segments: list[tuple[bool, str]] = []
    cursor = 0
    for begin, finish in spans:
        if begin < cursor:
            raise RuntimeError(f"{path}: release marker blocks must not overlap")
        if begin > cursor:
            segments.append((False, text[cursor:begin]))
        segments.append((True, text[begin:finish]))
        cursor = finish
    if cursor < len(text):
        segments.append((False, text[cursor:]))
    return segments


def _rewrite_readme(
    path: Path,
    text: str,
    *,
    old_package: str,
    new_package: str,
    previous_version: str,
    version: str,
    commit: str,
) -> str:
    rewritten: list[str] = []
    for protected, segment in _split_release_blocks(path, text):
        if protected:
            rewritten.append(segment)
            continue
        updated = segment.replace(old_package, new_package)
        if version != previous_version:
            updated = updated.replace(previous_version, version)
        # The READMEs quote the pinned commit in prose as well as in tables.
        # Rewrite any 40-hex SHA so the documentation cannot drift behind the
        # metadata (and heal a README that already drifted).
        updated = re.sub(r"\b[0-9a-f]{40}\b", commit, updated)
        rewritten.append(updated)
    return "".join(rewritten)


def _manager_release(root: Path) -> str:
    recipe = (root / MANAGER_RECIPE).read_text(encoding="utf-8")
    match = re.search(r"(?m)^PKG_RELEASE:=(\d+)$", recipe)
    if not match:
        raise RuntimeError(f"{MANAGER_RECIPE}: expected exactly one numeric PKG_RELEASE")
    return match.group(1)


def _render_release_notes(root: Path, change: dict[str, object]) -> str:
    version = str(change["version"])
    release = int(change["release"])
    commit = str(change["commit"])
    manager_release = _manager_release(root)
    drift = [str(path) for path in change.get("drift") or []]
    drift_note = (
        "（构建相关漂移：" + "、".join(f"`{path}`" for path in drift) + "）" if drift else ""
    )
    lines = [
        "### 本次补丁内容",
        "",
        f"- `rill-runtime-manager` 1.0.0-r{manager_release}（noarch）：保持既有 repair、refresh、compatible 判定不变。",
        f"- `rill-runtime` {version}-r{release}：运行时 pin 自动推进到上游 rill-ml `{commit}`{drift_note}；本修订触发 Yun 统一源刷新。",
        "",
    ]
    return "\n".join(lines)


def apply(root: Path, change: dict[str, object]) -> list[str]:
    """Rewrite recipe, metadata and README version tables in place."""
    version = str(change["version"])
    release = int(change["release"])
    commit = str(change["commit"])
    mirror_hash = str(change["mirrorHash"])
    if not re.fullmatch(r"[0-9a-f]{64}", mirror_hash):
        raise RuntimeError("mirrorHash is not a SHA-256 digest")
    previous_version = str(change["previousVersion"])
    previous_release = int(change["previousRelease"])

    recipe = (root / RECIPE).read_text(encoding="utf-8")
    replacements = {
        r"^PKG_RELEASE:=.*$": f"PKG_RELEASE:={release}",
        r"^PKG_SOURCE_VERSION:=.*$": f"PKG_SOURCE_VERSION:={commit}",
        r"^PKG_MIRROR_HASH:=.*$": f"PKG_MIRROR_HASH:={mirror_hash}",
    }
    for pattern, line in replacements.items():
        recipe, count = re.subn(pattern, line, recipe, count=1, flags=re.MULTILINE)
        if count != 1:
            raise RuntimeError(f"{RECIPE}: expected exactly one {pattern}")
    metadata = read_metadata(root)
    upstream = metadata["upstream"]
    package = metadata["package"]
    assert isinstance(upstream, dict) and isinstance(package, dict)
    upstream.update(
        {
            "tag": f"stable-main-{commit[:7]}",
            "version": version,
            "commit": commit,
            "releaseUrl": f"https://github.com/hello-yunshu/rill-ml/commit/{commit}",
            "archiveUrl": f"https://github.com/hello-yunshu/rill-ml/archive/{commit}.tar.gz",
            "mirrorSha256": mirror_hash,
        }
    )
    package.update({"version": version, "release": release})
    updates = {
        root / VERSION_FILE: f"{version}\n".encode(),
        root / RECIPE: recipe.encode(),
        root / METADATA: (json.dumps(metadata, indent=2, ensure_ascii=False) + "\n").encode(),
    }

    for readme in READMES:
        path = root / readme
        text = path.read_text(encoding="utf-8")
        updated = _rewrite_readme(
            path,
            text,
            old_package=f"{previous_version}-r{previous_release}",
            new_package=f"{version}-r{release}",
            previous_version=previous_version,
            version=version,
            commit=commit,
        )
        if updated != text:
            updates[path] = updated.encode()
    replace_files(updates)
    touched = [str(path.relative_to(root)) for path in updates]
    notes = root / RELEASE_NOTES / f"v{version}-r{release}.md"
    if not notes.exists():
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text(_render_release_notes(root, change), encoding="utf-8")
        touched.append(str(notes.relative_to(root)))
    return touched


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--github-output")
    args = parser.parse_args()

    change = plan(args.root)
    if not change["changed"]:
        print(f"upstream pin is current (build-relevant commit {change['commit']})")
    else:
        print(
            "advancing pin to "
            f"{change['previousVersion']}-r{change['previousRelease']} -> "
            f"{change['version']}-r{change['release']} at {change['commit']}"
        )
        for path in change["drift"]:
            print(f"  drift: {path}")
        if not args.dry_run:
            touched = apply(args.root, change)
            print("updated: " + ", ".join(touched))
        else:
            print("dry run: no files written")

    if args.github_output:
        lines = {
            "changed": str(change["changed"]).lower(),
            "version": change["version"],
            "release": change.get("release", ""),
            "commit": change["commit"],
        }
        with open(args.github_output, "a", encoding="utf-8") as output:
            for key, value in lines.items():
                output.write(f"{key}={value}\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(2)
