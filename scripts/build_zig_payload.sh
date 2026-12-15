#!/usr/bin/env bash
# Build the experimental Zig Runtime probe inside an official OpenWrt SDK.
#
# The probe recipe is rendered from docs/zig-feasibility/probe/sdk-package.Makefile
# into a private SDK package directory (package/rill-runtime-zig-probe). The
# formal package/rill-runtime recipe is never read, copied over or edited, and
# the probe keeps its own package name, executable path, channel marker and
# version namespace.
#
# Usage: build_zig_payload.sh --sdk DIR --zig PATH --target TRIPLE \
#          --package-arch ARCH --pkgtype ipk|apk --source-dir DIR --out-dir DIR \
#          [--engine-lib FILE]
#
# Prints exactly one line on stdout: the absolute path of the built package.
# Everything else (make output, defconfig) is written under the output
# directory so callers can archive it as evidence.
set -euo pipefail
sdk=""; zig=""; target=""; source_dir=""; out_dir=""; package_arch=""; pkgtype=""; engine_lib=""
while [ $# -gt 0 ]; do
  case "$1" in
    --sdk) sdk="$2"; shift 2 ;;
    --zig) zig="$2"; shift 2 ;;
    --target) target="$2"; shift 2 ;;
    --package-arch) package_arch="$2"; shift 2 ;;
    --pkgtype) pkgtype="$2"; shift 2 ;;
    --source-dir) source_dir="$2"; shift 2 ;;
    --out-dir) out_dir="$2"; shift 2 ;;
    --engine-lib) engine_lib="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
for value in sdk zig target source_dir out_dir package_arch pkgtype; do
  test -n "${!value}" || { echo "missing --${value//_/-}" >&2; exit 2; }
done

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$here/.." && pwd)
sdk=$(cd "$sdk" && pwd)
source_dir=$(cd "$source_dir" && pwd)
zig=$(cd "$(dirname "$zig")" && pwd)/$(basename "$zig")
test -d "$sdk" && test -x "$zig" && test -d "$source_dir"
mkdir -p "$out_dir"
out_dir=$(cd "$out_dir" && pwd)

# The toolchain and target triple come from the committed pin, not from the
# caller's hope: an unpinned compiler or an unmapped triple is fatal.
python3 - "$repo" "$zig" "$target" <<'PY'
import json, subprocess, sys
from pathlib import Path
repo, zig, target = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
meta = json.loads((repo / "metadata/zig-toolchain.json").read_text())
actual = subprocess.check_output([zig, "version"], text=True).strip()
if actual != meta["toolchain"]["version"]:
    raise SystemExit(f"zig {actual} differs from the pinned {meta['toolchain']['version']}")
if target not in set(meta["targets"].values()):
    raise SystemExit(f"target {target} is not in the pinned Zig target mapping")
PY

identity_json=$(python3 "$here/zig_probe_profile.py" --identity)
name=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["name"])' "$identity_json")
entry=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["entry"])' "$identity_json")
binary=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["binary"])' "$identity_json")

case "$pkgtype" in
  ipk|apk) ;;
  *) echo "--pkgtype must be ipk or apk" >&2; exit 2 ;;
esac
python3 - "$repo" "$package_arch" "$pkgtype" <<'PYCHECK'
import json, sys
from pathlib import Path
repo, arch, kind = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
rows = [row for row in json.loads((repo / "metadata/openwrt-targets.json").read_text())["targets"]
        if row["packageArch"] == arch and row["pkgtype"] == kind]
if not rows:
    raise SystemExit(f"{arch}/{kind} is not in the target registry")
PYCHECK

# The formal recipe must not be touched by an experimental build.
formal_recipe="$sdk/package/rill-runtime/Makefile"
formal_before=""
if [ -f "$formal_recipe" ]; then
  formal_before=$(sha256sum "$formal_recipe" | awk '{print $1}')
fi

recipe_dir="$sdk/package/$name"
test "$recipe_dir" != "$sdk/package/rill-runtime"
rm -rf "$recipe_dir"
mkdir -p "$recipe_dir/files"
printf 'experimental\n' > "$recipe_dir/files/channel"
render_args=(--render --zig "$zig" --target "$target" --source-dir "$source_dir")
if [ -n "$engine_lib" ]; then
  test -f "$engine_lib"
  render_args+=(--engine-lib "$engine_lib")
fi
python3 "$here/zig_probe_profile.py" "${render_args[@]}" > "$recipe_dir/Makefile"
test -s "$recipe_dir/Makefile"
if [ -f "$formal_recipe" ]; then
  formal_after=$(sha256sum "$formal_recipe" | awk '{print $1}')
  test "$formal_before" = "$formal_after" || { echo "formal recipe changed during the probe build" >&2; exit 1; }
fi

cd "$sdk"
if [ ! -x scripts/config/conf ]; then
  make -C scripts/config conf > "$out_dir/sdk-config.log" 2>&1
fi
grep -qx "CONFIG_PACKAGE_$name=y" .config 2>/dev/null || echo "CONFIG_PACKAGE_$name=y" >> .config
make defconfig > "$out_dir/defconfig.log" 2>&1
if grep -qE '(^|\s)error:|recursive dependency detected' "$out_dir/defconfig.log"; then
  echo "SDK defconfig failed; see $out_dir/defconfig.log" >&2
  exit 1
fi
make "package/$name/compile" > "$out_dir/compile.log" 2>&1 || {
  tail -n 200 "$out_dir/compile.log" >&2
  exit 1
}
test -f "$recipe_dir/Makefile"

artifact=$(python3 "$here/zig_probe_profile.py" --find-artifact "$sdk/bin/packages" --arch "$package_arch" --pkgtype "$pkgtype")
test -f "$artifact"
test "$(python3 - "$artifact" "$recipe_dir/Makefile" <<'PY'
import sys
from pathlib import Path
package, recipe = Path(sys.argv[1]), Path(sys.argv[2])
print("fresh" if package.stat().st_mtime >= recipe.stat().st_mtime else "stale")
PY
)" = fresh || { echo "the selected package predates the probe recipe" >&2; exit 1; }
# Refuse to hand back anything that would be mistaken for the Stable Runtime.
case "$(basename "$artifact")" in
  rill-runtime_*|rill-runtime-[0-9]*) echo "probe build produced a Stable-looking package" >&2; exit 1 ;;
esac
cp -f "$artifact" "$out_dir/"
echo "$out_dir/$(basename "$artifact")"
