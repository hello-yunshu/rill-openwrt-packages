include $(TOPDIR)/rules.mk

PKG_NAME:=rill-runtime
PKG_VERSION:=1.5.6
PKG_RELEASE:=0
PKG_LICENSE:=MIT
PKG_BUILD_DIR:=$(BUILD_DIR)/rill-zig-probe

include $(INCLUDE_DIR)/package.mk

# Probe-only: a real recipe would stage a pinned Zig toolchain under
# staging_dir/host (sha256-verified) instead of borrowing a host path.
ZIG?=/workspace/zigprobe/zigpkg/ziglang/zig
ZIG_TARGET:=x86_64-linux-musl

define Package/rill-runtime
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=Rill Runtime built with Zig (feasibility probe)
  DEPENDS:=+libc
  CONFLICTS:=rill-runtime-preview
endef

define Build/Prepare
	mkdir -p $(PKG_BUILD_DIR)
	$(CP) ./src/* $(PKG_BUILD_DIR)/
endef

define Build/Compile
	$(ZIG) build-exe $(PKG_BUILD_DIR)/runtime_probe.zig -target $(ZIG_TARGET) \
		--sysroot $(TOOLCHAIN_DIR) -dynamic -lc -O ReleaseSmall \
		-femit-bin=$(PKG_BUILD_DIR)/rill-runtime
endef

define Package/rill-runtime/install
	$(INSTALL_DIR) $(1)/usr/bin $(1)/usr/share/rill
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/rill-runtime $(1)/usr/bin/rill-runtime
	$(INSTALL_DATA) ./files/runtime-channel $(1)/usr/share/rill/runtime-channel
endef

define Package/rill-runtime/preinst
#!/bin/sh
# Preserve a Runtime binary unless the currently installed owner is Stable.
[ -n "$${IPKG_INSTROOT}" ] && exit 0
[ "$${PKG_UPGRADE:-0}" = 1 ] && exit 0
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

$(eval $(call BuildPackage,rill-runtime))
