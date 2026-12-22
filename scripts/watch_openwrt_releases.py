#!/usr/bin/env python3
"""Repository adapter for rill-openwrt-packages OpenWrt release admission.

The shared workflow reads the official OpenWrt versions index. A new
stable/oldstable point release in an already registered release series inherits
that series' verified target rows, bumps the runtime package release and adds
release notes for the qualification pull request. A new release series is
reported for manual target review instead of being guessed.

All runtime metadata, Makefile, README and release-note updates remain local to
this adapter; nothing here is hardcoded in the shared implementation.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

try:  # executed as a script
    from atomic_update import replace_files
except ImportError:  # imported as scripts.watch_openwrt_releases from tests
    from scripts.atomic_update import replace_files

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = Path("metadata/openwrt-targets.json")
RUNTIME_METADATA = Path("metadata/rill-runtime.json")
RUNTIME_RECIPE = Path("package/rill-runtime/Makefile")
MANAGER_RECIPE = Path("package/rill-runtime-manager/Makefile")
MANAGER_VERSION_FILE = Path("package/rill-runtime-manager/VERSION")
VERSION_FILE = Path("VERSION")
READMES = (Path("README.md"), Path("README.en.md"))
RELEASE_NOTES = Path("docs/release-notes")

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
TARGET_ORDER = ("target", "subtarget", "packageArch")


def version_key(version: str) -> tuple[int, int, int]:
    match = SEMVER.fullmatch(version)
    if not match:
        raise RuntimeError(f"not a stable OpenWrt version: {version!r}")
    return tuple(int(part) for part in match.groups())


def series(version: str) -> str:
    return ".".join(version.split(".")[:2])


def stable_versions(index: dict[str, object]) -> list[str]:
    result: list[str] = []
    for key in ("stable_version", "oldstable_version"):
        value = index.get(key)
        if not isinstance(value, str) or not SEMVER.fullmatch(value):
            continue
        if value not in result:
            result.append(value)
    return result


def load_registry(root: Path) -> dict[str, object]:
    data = json.loads((root / REGISTRY).read_text(encoding="utf-8"))
    if data.get("schemaVersion") != 1 or not isinstance(data.get("targets"), list):
        raise RuntimeError("invalid OpenWrt target registry")
    return data


def pkgtype_for(version: str) -> str:
    major, minor, _ = version_key(version)
    return "apk" if (major, minor) >= (25, 12) else "ipk"


def plan(root: Path, index: dict[str, object]) -> dict[str, object]:
    registry = load_registry(root)
    targets = registry["targets"]
    assert isinstance(targets, list)
    known = sorted({str(item["openwrtVersion"]) for item in targets}, key=version_key)
    by_series: dict[str, list[str]] = {}
    for version in known:
        by_series.setdefault(series(version), []).append(version)

    additions: list[dict[str, object]] = []
    manual: list[dict[str, object]] = []
    for version in stable_versions(index):
        if version in known:
            continue
        registered_versions = by_series.get(series(version), [])
        if not registered_versions:
            manual.append(
                {
                    "version": version,
                    "pkgtype": pkgtype_for(version),
                    "reason": "new OpenWrt release series requires manual target review",
                }
            )
            continue
        template_version = sorted(registered_versions, key=version_key)[-1]
        template_rows = [
            item for item in targets if str(item["openwrtVersion"]) == template_version
        ]
        copied = []
        for item in sorted(
            template_rows,
            key=lambda row: tuple(str(row.get(field, "")) for field in TARGET_ORDER),
        ):
            row = dict(item)
            row["openwrtVersion"] = version
            copied.append(row)
        additions.append(
            {
                "version": version,
                "pkgtype": pkgtype_for(version),
                "templateVersion": template_version,
                "targets": copied,
            }
        )

    additions.sort(key=lambda item: version_key(str(item["version"])))
    manual.sort(key=lambda item: version_key(str(item["version"])))
    return {
        "changed": bool(additions),
        "add": additions,
        "manualReview": manual,
        "known": known,
    }


def _format_registry(rows: list[dict[str, object]]) -> str:
    lines = ['{', '  "schemaVersion": 1,', '  "targets": [']
    for position, row in enumerate(rows):
        suffix = "," if position < len(rows) - 1 else ""
        lines.append(
            "    " + json.dumps(row, separators=(",", ":"), ensure_ascii=False) + suffix
        )
    lines.extend(["  ]", "}", ""])
    return "\n".join(lines)


def apply(root: Path, change: dict[str, object]) -> list[str]:
    """Write the candidate matrix rows, release bump and notes in place."""
    additions = change.get("add")
    if not isinstance(additions, list) or not additions:
        return []
    registry = load_registry(root)
    targets = registry["targets"]
    assert isinstance(targets, list)
    for addition in additions:
        rows = addition.get("targets")
        assert isinstance(rows, list)
        targets.extend(rows)

    metadata = json.loads((root / RUNTIME_METADATA).read_text(encoding="utf-8"))
    package = metadata["package"]
    assert isinstance(package, dict)
    runtime_version = str(package["version"])
    previous_release = int(str(package["release"]))
    release = previous_release + 1
    package["release"] = release

    recipe = (root / RUNTIME_RECIPE).read_text(encoding="utf-8")
    recipe, count = re.subn(
        r"^PKG_RELEASE:=.*$", f"PKG_RELEASE:={release}", recipe, count=1, flags=re.MULTILINE
    )
    if count != 1:
        raise RuntimeError(f"{RUNTIME_RECIPE}: expected exactly one PKG_RELEASE line")

    manager_version = (root / MANAGER_VERSION_FILE).read_text(encoding="utf-8").strip()
    manager_recipe = (root / MANAGER_RECIPE).read_text(encoding="utf-8")
    manager_release_match = re.search(r"(?m)^PKG_RELEASE:=(\d+)$", manager_recipe)
    if not manager_release_match:
        raise RuntimeError(f"{MANAGER_RECIPE}: missing PKG_RELEASE")
    manager_release = manager_release_match.group(1)

    added_versions = [str(item["version"]) for item in additions]
    added_label = "、".join(added_versions)
    notes_path = root / RELEASE_NOTES / f"v{runtime_version}-r{release}.md"
    notes = (
        "### 本次补丁内容\n\n"
        f"- `rill-runtime-manager` {manager_version}-r{manager_release}（noarch）："
        "保持既有 repair、refresh、compatible 判定不变。\n"
        f"- `rill-runtime` {runtime_version}-r{release}：运行时源码与上游 commit 保持不变；"
        f"本修订自动把 OpenWrt {added_label} 纳入 qualification 目标并触发 Yun 统一源刷新。\n"
    )

    updates = {
        root / REGISTRY: _format_registry(targets).encode(),
        root / RUNTIME_RECIPE: recipe.encode(),
        root / RUNTIME_METADATA: (json.dumps(metadata, indent=2, ensure_ascii=False) + "\n").encode(),
    }

    old_package = f"{runtime_version}-r{previous_release}"
    new_package = f"{runtime_version}-r{release}"
    old_filename = f"rill-runtime_{runtime_version}-{previous_release}_"
    new_filename = f"rill-runtime_{runtime_version}-{release}_"
    for readme in READMES:
        path = root / readme
        text = path.read_text(encoding="utf-8")
        updated = text.replace(
            f"<code>{old_package}</code>", f"<code>{new_package}</code>"
        ).replace(old_filename, new_filename)
        if updated != text:
            updates[path] = updated.encode()
    replace_files(updates)
    notes_path.write_text(notes, encoding="utf-8")
    return [str(path.relative_to(root)) for path in [*updates, notes_path]]


def detect(root: Path, index: dict) -> dict:
    change = plan(root, index)
    additions = change["add"]
    manual = change["manualReview"]
    assert isinstance(additions, list) and isinstance(manual, list)
    versions = [str(item["version"]) for item in additions]
    manual_versions = [str(item["version"]) for item in manual]
    messages: list[str] = []
    if not versions and not manual_versions:
        messages.append("OpenWrt stable releases already covered: " + ", ".join(change["known"]))
    for item in additions:
        rows = item["targets"]
        assert isinstance(rows, list)
        messages.append(
            f"candidate OpenWrt {item['version']} ({item['pkgtype']}): "
            f"{len(rows)} targets inherited from {item['templateVersion']}"
        )
    for item in manual:
        messages.append(f"manual review required for OpenWrt {item['version']}: {item['reason']}")
    return {
        "changed": bool(versions),
        "versions": versions,
        "manual": manual_versions,
        "messages": messages,
        "state": change,
    }


def write(root: Path, detection: dict) -> list[str]:
    versions = detection["versions"]
    if not versions:
        return []
    return apply(root, detection["state"])