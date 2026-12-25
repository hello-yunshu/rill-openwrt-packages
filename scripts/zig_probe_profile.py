#!/usr/bin/env python3
"""Single source of truth for the experimental Zig Runtime probe.

The probe exists to answer packaging questions (can Zig produce a real OpenWrt
IPK/APK for every registry target with reproducible bytes?), not to replace the
Rust Runtime. It therefore owns a private identity: package name, executable
path, version namespace, channel marker and output directory all differ from
the Stable ``rill-runtime`` package, and no code path in this module can
produce release-eligible evidence.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE_DIR = "docs/zig-feasibility/probe"
PARAMS_PATH = f"{PROBE_DIR}/build-params.json"
RECIPE_PATH = f"{PROBE_DIR}/sdk-package.Makefile"
PROBE_QUALIFICATION_STATE = "experimental-probe"
STABLE_PACKAGE_NAME = "rill-runtime"
STABLE_BINARY = "/usr/bin/rill-runtime"
WORKFLOW_PATH = ".github/workflows/zig-probe.yml"
REGISTRY_PATH = "metadata/openwrt-targets.json"
# A probe build proves exactly these behaviours. Anything else (the Runtime's
# default feature set, the WASM sandbox, Bandit) is explicitly not claimed.
PROBE_RUNTIME_FEATURES = ("cli-version", "pack-file-sha256", "ed25519-trust-key")
ALLOWED_OPTIMIZE = ("Debug", "ReleaseSafe", "ReleaseFast", "ReleaseSmall")
ALLOWED_LINK_MODES = ("dynamic-musl", "static")


def _fail(message: str) -> None:
    raise ValueError(message)


def load_params(root: Path = ROOT) -> dict:
    """Load and strictly validate the committed probe build parameters."""
    path = root / PARAMS_PATH
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schemaVersion") != 1:
        _fail("probe build parameters have an unsupported schema")
    package = data.get("package")
    if not isinstance(package, dict):
        _fail("probe build parameters are missing the package identity")
    name = str(package.get("name", ""))
    binary = str(package.get("binary", ""))
    version = str(package.get("version", ""))
    release = package.get("release")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) or name == STABLE_PACKAGE_NAME:
        _fail("probe package name must be an isolated, non-Stable identifier")
    if binary == STABLE_BINARY or not binary.startswith("/usr/libexec/"):
        _fail("probe binary must live outside the Stable /usr/bin path")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version) or version == "1.5.6":
        _fail("probe version must be its own namespace, not the Runtime version")
    if type(release) is not int or release <= 0:
        _fail("probe package release must be a positive integer")
    if data.get("channel") != "experimental":
        _fail("probe channel marker must be experimental")
    if data.get("optimize") not in ALLOWED_OPTIMIZE:
        _fail("probe optimize mode is not a Zig optimize mode")
    if data.get("linkMode") not in ALLOWED_LINK_MODES:
        _fail("probe link mode is not supported")
    entry = str(data.get("entry", ""))
    if not entry.endswith(".zig") or "/" in entry or "\\" in entry:
        _fail("probe entry must be a single Zig file in the probe directory")
    zig_args = data.get("zigArgs", [])
    if not isinstance(zig_args, list) or any(not isinstance(item, str) or not item for item in zig_args):
        _fail("probe zigArgs must be a list of non-empty flags")
    return data


def params_bytes(root: Path = ROOT) -> bytes:
    return (root / PARAMS_PATH).read_bytes()


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def identity(root: Path = ROOT) -> dict:
    params = load_params(root)
    package = params["package"]
    return {
        "name": package["name"],
        "version": package["version"],
        "release": package["release"],
        "binary": package["binary"],
        "recipe": package.get("recipe", RECIPE_PATH),
        "channel": params["channel"],
        "entry": params["entry"],
        "optimize": params["optimize"],
        "linkMode": params["linkMode"],
        "zigArgs": list(params.get("zigArgs", [])),
    }


def expected_artifact(arch: str, pkgtype: str, root: Path = ROOT) -> re.Pattern[str]:
    """Return the only acceptable file name for this target's package."""
    item = identity(root)
    stem = f"{item['name']}-{item['version']}-r{item['release']}"
    if pkgtype == "ipk":
        return re.compile(rf"^{re.escape(item['name'])}_{re.escape(item['version'])}-r{item['release']}_{re.escape(arch)}\.ipk$")
    if pkgtype == "apk":
        return re.compile(rf"^{re.escape(stem)}\.apk$")
    _fail(f"unsupported package type {pkgtype!r}")


def source_closure(directory: Path, entry: str) -> list[Path]:
    """Resolve the entry point's ``@import`` graph inside the probe directory.

    Only relative imports that stay inside the directory are allowed, so a
    probe build cannot silently pull in files from elsewhere in the tree.
    """
    base = directory.resolve()
    pending = [entry]
    seen: list[Path] = []
    while pending:
        name = pending.pop()
        if not name or name.startswith("/") or ".." in Path(name).parts:
            _fail(f"probe import escapes the payload directory: {name}")
        path = (base / name).resolve()
        if base not in path.parents:
            _fail(f"probe import escapes the payload directory: {name}")
        if path in seen:
            continue
        if not path.is_file():
            _fail(f"probe source is missing: {name}")
        seen.append(path)
        pending.extend(re.findall(r'@import\("([^"]+\.zig)"\)', path.read_text(encoding="utf-8")))
    return sorted(seen)


def render_recipe(zig: str, target: str, source_dir: Path, root: Path = ROOT,
                  engine_lib: Path | None = None) -> str:
    """Render the isolated probe recipe from the committed template."""
    item = identity(root)
    if not target:
        _fail("a Zig target triple is required")
    if engine_lib is not None and not engine_lib.is_file():
        _fail("engine library does not exist")
    directory = Path(source_dir).resolve()
    sources = source_closure(directory, item["entry"])
    copy = " \\\n\t\t".join(str(path) for path in sources)
    link = " -dynamic -lc" if item["linkMode"] == "dynamic-musl" else ""
    extra = ""
    depends = "+libc"
    if engine_lib is not None:
        extra = f" -L {Path(engine_lib).parent} -L $(TOOLCHAIN_DIR)/lib -lgcc_s {Path(engine_lib)}"
        depends += " +libgcc"
    values = {
        "@PKG_DEPENDS@": depends,
        "@NAME@": item["name"],
        "@VERSION@": item["version"],
        "@RELEASE@": str(item["release"]),
        "@BINARY_DIR@": str(Path(item["binary"]).parent),
        "@BINARY_NAME@": Path(item["binary"]).name,
        "@MARKER_DIR@": f"/usr/share/{item['name']}",
        "@ZIG@": zig,
        "@TARGET@": target,
        "@OPTIMIZE@": item["optimize"],
        "@LINK_ARGS@": link,
        "@EXTRA_ARGS@": extra,
        "@ENTRY@": item["entry"],
        "@ZIG_ARGS@": " ".join(item["zigArgs"]),
        "@PKG_BUILD_DIR@": f"$(BUILD_DIR)/{item['name']}-$(PKG_VERSION)-r$(PKG_RELEASE)",
        "@SOURCES@": copy,
    }
    text = (root / item["recipe"]).read_text(encoding="utf-8")
    for key, value in values.items():
        if key not in text:
            _fail(f"probe recipe template is missing {key}")
        text = text.replace(key, value)
    leftover = re.findall(r"@[A-Z_]+@", text)
    if leftover:
        _fail(f"probe recipe template has unsubstituted placeholders: {sorted(set(leftover))}")
    return text


def row_directory(row: dict) -> str:
    """Directory that holds one row's package and record without name clashes.

    OpenWrt APK names do not carry the architecture, so several targets can
    produce the same file name. Every row therefore uploads into its own
    directory, and the verifier looks there first.
    """
    keys = ("openwrtVersion", "target", "subtarget", "packageArch", "pkgtype")
    return "-".join(str(row[key]) for key in keys)


def probe_mode(arch: str) -> str:
    """How the probe binary for this package architecture has to be executed."""
    if arch == "x86_64":
        return "native"
    if arch.startswith("aarch64"):
        return "qemu-aarch64"
    if arch.startswith("arm_"):
        return "qemu-arm"
    _fail(f"package architecture {arch!r} has no probe execution mode")


def find_artifact(bin_dir: Path, arch: str, pkgtype: str, root: Path = ROOT) -> Path:
    """Select the single freshly built probe package for one target.

    OpenWrt's binary tree can hold many packages, and ``find -print -quit``
    would silently accept a stale one. The name is matched exactly and the
    count has to be one.
    """
    pattern = expected_artifact(arch, pkgtype, root)
    matches = sorted(path for path in Path(bin_dir).rglob("*") if path.is_file() and pattern.match(path.name))
    if not matches:
        _fail(f"no {pkgtype} probe package matching {pattern.pattern} under {bin_dir}")
    if len(matches) != 1:
        _fail(f"probe package for {arch}/{pkgtype} is ambiguous: {[str(path) for path in matches]}")
    return matches[0]


def assert_probe_package(package: dict, root: Path = ROOT) -> None:
    """Reject evidence that describes anything but the isolated probe."""
    item = identity(root)
    if package.get("name") != item["name"]:
        _fail("evidence package is not the isolated Zig probe")
    if package.get("binary") == STABLE_BINARY or package.get("binary") != item["binary"]:
        _fail("evidence probe binary path is not the isolated probe path")
    if package.get("recipe") != item["recipe"]:
        _fail("evidence probe recipe is not the committed probe recipe")
    if str(package.get("version")) != item["version"] or package.get("release") != item["release"]:
        _fail("evidence probe version namespace differs from the committed parameters")


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--identity", action="store_true")
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--zig")
    parser.add_argument("--target")
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("--engine-lib", type=Path)
    parser.add_argument("--find-artifact", type=Path)
    parser.add_argument("--arch")
    parser.add_argument("--pkgtype")
    args = parser.parse_args()
    if args.identity:
        print(json.dumps(identity(), indent=2))
    elif args.render:
        if not args.zig or not args.target or not args.source_dir:
            parser.error("--render requires --zig, --target and --source-dir")
        print(render_recipe(args.zig, args.target, args.source_dir, engine_lib=args.engine_lib), end="")
    elif args.find_artifact:
        if not args.arch or not args.pkgtype:
            parser.error("--find-artifact requires --arch and --pkgtype")
        print(find_artifact(args.find_artifact, args.arch, args.pkgtype))
    else:
        parser.print_help()
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
