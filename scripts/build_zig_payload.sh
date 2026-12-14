#!/usr/bin/env bash
# Build a Zig-profile Runtime package inside an official OpenWrt SDK.
#
# The Zig profile keeps the canonical package identity (name, payload layout,
# ELF loader contract) so the existing inspector and consumers stay unchanged.
# This helper only writes the recipe that maps the Zig compiler onto OpenWrt's
# package build; it never edits the Rust recipe.
#
# Usage: build_zig_payload.sh --sdk DIR --zig PATH --target TRIPLE \
#          --source-dir DIR --entry FILE [--engine-lib FILE] [--define K=V ...]
set -euo pipefail
sdk=""; zig=""; target=""; source_dir=""; entry=""; engine_lib=""
while [ $# -gt 0 ]; do
  case "$1" in
    --sdk) sdk="$2"; shift 2 ;;
    --zig) zig="$2"; shift 2 ;;
    --target) target="$2"; shift 2 ;;
    --source-dir) source_dir="$2"; shift 2 ;;
    --entry) entry="$2"; shift 2 ;;
    --engine-lib) engine_lib="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
for value in sdk zig target source_dir entry; do
  test -n "${!value}" || { echo "missing --${value//_/-}" >&2; exit 2; }
done
sdk=$(cd "$sdk" && pwd)
source_dir=$(cd "$source_dir" && pwd)
zig=$(cd "$(dirname "$zig")" && pwd)/$(basename "$zig")
test -d "$sdk" && test -x "$zig" && test -f "$source_dir/$entry"

zig_extra="-dynamic -lc"
if [ -n "$engine_lib" ]; then
  test -f "$engine_lib"
  # The C API static archive is Rust-built and needs the SDK unwinder.
  zig_extra="$zig_extra -L $(dirname "$engine_lib") -L \$(TOOLCHAIN_DIR)/lib -lgcc_s $engine_lib"
fi

recipe="$sdk/package/rill-runtime"
mkdir -p "$recipe/files"
printf 'stable\n' > "$recipe/files/runtime-channel"
cat > "$recipe/Makefile" <<EOF
include \$(TOPDIR)/rules.mk

PKG_NAME:=rill-runtime
PKG_VERSION:=1.5.6
PKG_RELEASE:=11
PKG_LICENSE:=MIT
PKG_MAINTAINER:=Rill OpenWrt Packages maintainers
PKG_BUILD_DIR:=\$(BUILD_DIR)/rill-runtime-zig
RILL_RUNTIME_LEGACY_PACKAGE:=rill-runtime-preview

include \$(INCLUDE_DIR)/package.mk

ZIG:=$zig
ZIG_TARGET:=$target
ZIG_EXTRA:=$zig_extra

define Package/rill-runtime
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=Rill Runtime (Zig profile)
  DEPENDS:=+libc
  CONFLICTS:=\$(RILL_RUNTIME_LEGACY_PACKAGE)
  # The apk packer ignores CONTROL Conflicts, so the canonical recipe states
  # the same ownership boundary as an apk dependency. Keeping both keeps the
  # package identity identical to the Rust recipe on either package format.
  EXTRA_DEPENDS:=\$(if \$(CONFIG_USE_APK),!\$(RILL_RUNTIME_LEGACY_PACKAGE) (>=0))
  PROVIDES:=rill-runtime
endef

define Build/Prepare
	mkdir -p \$(PKG_BUILD_DIR)
	\$(CP) $source_dir/*.zig \$(PKG_BUILD_DIR)/
endef

define Build/Compile
	\$(ZIG) build-exe \$(PKG_BUILD_DIR)/$entry -target \$(ZIG_TARGET) \\
		--sysroot \$(TOOLCHAIN_DIR) -O ReleaseSmall \$(ZIG_EXTRA) \\
		-femit-bin=\$(PKG_BUILD_DIR)/rill-runtime
endef

define Package/rill-runtime/install
	\$(INSTALL_DIR) \$(1)/usr/bin \$(1)/usr/share/rill
	\$(INSTALL_BIN) \$(PKG_BUILD_DIR)/rill-runtime \$(1)/usr/bin/rill-runtime
	\$(INSTALL_DATA) ./files/runtime-channel \$(1)/usr/share/rill/runtime-channel
endef

define Package/rill-runtime/preinst
#!/bin/sh
[ -n "\$\${IPKG_INSTROOT}" ] && exit 0
[ "\$\${PKG_UPGRADE:-0}" = 1 ] && exit 0
if [ -e /usr/bin/rill-runtime ] || [ -L /usr/bin/rill-runtime ]; then
	if command -v apk >/dev/null 2>&1; then
		apk info -e rill-runtime >/dev/null 2>&1 && exit 0
	elif command -v opkg >/dev/null 2>&1; then
		opkg status rill-runtime 2>/dev/null | grep -q '^Status:.*installed' && exit 0
	fi
	echo "rill-runtime: refusing to overwrite /usr/bin/rill-runtime with an unknown package owner" >&2
	exit 1
fi
exit 0
endef

\$(eval \$(call BuildPackage,rill-runtime))
EOF

cd "$sdk"
if [ ! -x scripts/config/conf ]; then
  make -C scripts/config conf
fi
grep -q '^CONFIG_PACKAGE_rill-runtime=y' .config 2>/dev/null || echo 'CONFIG_PACKAGE_rill-runtime=y' >> .config
make defconfig > "$sdk/../zig-defconfig.log" 2>&1
make package/rill-runtime/compile >/dev/null
find "$sdk/bin/packages" -type f \( -name "rill-runtime_*" -o -name "rill-runtime-[0-9]*.apk" \) \
  ! -name "rill-runtime-manager*" -print -quit
