# Template for the isolated Zig Runtime probe package.
#
# scripts/zig_probe_profile.py substitutes every placeholder and writes the
# result into a private SDK package directory (package/rill-runtime-zig-probe).
# The probe deliberately owns a different package name, binary path, channel
# marker and version namespace than the Stable rill-runtime recipe, so it can
# never be installed or published as the Runtime.
include $(TOPDIR)/rules.mk

PKG_NAME:=@NAME@
PKG_VERSION:=@VERSION@
PKG_RELEASE:=@RELEASE@
PKG_LICENSE:=MIT
PKG_MAINTAINER:=Rill OpenWrt Packages maintainers
PKG_BUILD_DIR:=@PKG_BUILD_DIR@

include $(INCLUDE_DIR)/package.mk

ZIG:=@ZIG@
ZIG_TARGET:=@TARGET@
ZIG_OPTIMIZE:=@OPTIMIZE@
ZIG_EXTRA:=@LINK_ARGS@ @EXTRA_ARGS@ @ZIG_ARGS@

define Package/@NAME@
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=Rill Zig runtime probe (experimental; not the Runtime)
  DEPENDS:=@PKG_DEPENDS@
endef

define Package/@NAME@/description
 Packaging probe for the experimental Zig build profile. It implements a
 small CLI, a file SHA-256 path and an Ed25519 trust-key self test. It does
 not implement Bandit or the WASM host contract and is not release eligible.
endef

define Build/Prepare
	mkdir -p $(PKG_BUILD_DIR)
	$(CP) @SOURCES@ $(PKG_BUILD_DIR)/
endef

define Build/Compile
	cd $(PKG_BUILD_DIR) && $(ZIG) build-exe @ENTRY@ -target $(ZIG_TARGET) \
		--sysroot $(TOOLCHAIN_DIR) -O $(ZIG_OPTIMIZE) $(ZIG_EXTRA) \
		-femit-bin=$(PKG_BUILD_DIR)/@BINARY_NAME@
endef

define Package/@NAME@/install
	$(INSTALL_DIR) $(1)@BINARY_DIR@ $(1)@MARKER_DIR@
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/@BINARY_NAME@ $(1)@BINARY_DIR@/@BINARY_NAME@
	$(INSTALL_DATA) ./files/channel $(1)@MARKER_DIR@/channel
endef

# Keep the payload byte-stable: OpenWrt's directory strip would rewrite the
# ELF after compilation and make the packaged bytes differ from an independent
# rebuild of the same inputs. This probe is an experimental artifact, so the
# unstripped compiler output is the payload the evidence binds to.
RSTRIP:=:

$(eval $(call BuildPackage,@NAME@))
