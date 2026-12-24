# Rill OpenWrt Packages

This repository packages the generic [RillML](https://github.com/hello-yunshu/rill-ml) Runtime for OpenWrt. The Chinese [README](README.md) is the primary documentation.

## Scope

The only current package channel is Stable `rill-runtime`, which installs `/usr/bin/rill-runtime`. It does not install `rill-pack`, UCI/ubus/procd integration, product configuration, firewall helpers, or host-mutation logic.

| Field | Value |
| --- | --- |
| Pinned upstream commit | `f5fddba9144e9e5d1d8939dc4848f75c4851bc01` |
| Rust toolchain | `1.96.0` |

<!-- release-version:start -->
Current version: [v1.10.0-r5](https://github.com/hello-yunshu/rill-openwrt-packages/releases/tag/v1.10.0-r5)
<!-- release-version:end -->

Older devices may still have the retired `rill-runtime-preview` package installed. It shares the Runtime binary path and conflicts with `rill-runtime`; the Runtime manager detects it as a legacy migration state. New qualification, feed, and Release artifacts contain only `rill-runtime`.

## Qualification

The canonical target matrix comes from [`metadata/openwrt-targets.json`](metadata/openwrt-targets.json). Every enabled entry is built and qualified for its registered package format and architecture. The `Watch OpenWrt stable releases` workflow checks the official OpenWrt release index daily, admits new point releases in an already registered series through a pull request, and keeps them blocked unless the full qualification matrix passes. A registry entry is a required build target, not a claim that an untested device architecture is supported.

Build with a matching OpenWrt SDK and Rust feed:

    ./scripts/feeds update packages
    ./scripts/feeds install rust
    cp /path/to/rill-openwrt-packages/VERSION VERSION
    cp /path/to/rill-openwrt-packages/package-version.mk package-version.mk
    cp -a /path/to/rill-openwrt-packages/package/rill-runtime package/rill-runtime
    cp -a /path/to/rill-openwrt-packages/package/rill-runtime-manager package/rill-runtime-manager
    echo 'CONFIG_PACKAGE_rill-runtime=y' >> .config
    echo 'CONFIG_PACKAGE_rill-runtime-manager=y' >> .config
    make defconfig
    make package/rill-runtime/compile V=s
    make package/rill-runtime-manager/compile V=s

The `VERSION` and `package-version.mk` entries inside both package directories are
relative symlinks into the SDK root. Copy the repository root `VERSION` and
`package-version.mk` into the SDK root first as shown above; otherwise the
`include $(PKG_MAKEFILE_DIR)package-version.mk` rule fails on a dangling link.

Runtime takes its version from the repository root `VERSION`. The manager
uses `package/rill-runtime-manager/VERSION` for its independent version.
Each recipe still declares its OpenWrt package revision in `PKG_RELEASE`.

Qualification evidence uses schema 4 and contains one `package`, top-level `upstream` and `build` provenance, and top-level `targets`. Release qualification builds and inspects only the canonical Stable package.

Check whether the exact pinned source commit still matches upstream main:

    python3 scripts/check_upstream_version.py --json

If upstream main advances, the `Auto-pin upstream rill-ml` workflow opens (or reuses) a pin pull request that moves the exact commit, increments the package release, and generates the versioned release notes; it merges once the required checks pass, and the `main` qualification and promotion workflows then publish the package. You can also trigger it manually with `workflow_dispatch`.

## Installation

<!-- release-download:start -->
- [Release page](https://github.com/hello-yunshu/rill-openwrt-packages/releases/tag/v1.10.0-r5)
- IPK: [rill-runtime-v24.10.8-aarch64_cortex-a53.ipk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v24.10.8-aarch64_cortex-a53.ipk)
- IPK: [rill-runtime-v24.10.8-aarch64_cortex-a72.ipk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v24.10.8-aarch64_cortex-a72.ipk)
- IPK: [rill-runtime-v24.10.8-aarch64_cortex-a76.ipk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v24.10.8-aarch64_cortex-a76.ipk)
- IPK: [rill-runtime-v24.10.8-aarch64_generic.ipk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v24.10.8-aarch64_generic.ipk)
- IPK: [rill-runtime-v24.10.8-arm_cortex-a7_neon-vfpv4.ipk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v24.10.8-arm_cortex-a7_neon-vfpv4.ipk)
- IPK: [rill-runtime-v24.10.8-x86_64.ipk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v24.10.8-x86_64.ipk)
- APK: [rill-runtime-v25.12.6-aarch64_cortex-a53.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.6-aarch64_cortex-a53.apk)
- APK: [rill-runtime-v25.12.6-aarch64_cortex-a72.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.6-aarch64_cortex-a72.apk)
- APK: [rill-runtime-v25.12.6-aarch64_cortex-a76.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.6-aarch64_cortex-a76.apk)
- APK: [rill-runtime-v25.12.6-aarch64_generic.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.6-aarch64_generic.apk)
- APK: [rill-runtime-v25.12.6-arm_cortex-a7_neon-vfpv4.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.6-arm_cortex-a7_neon-vfpv4.apk)
- APK: [rill-runtime-v25.12.6-x86_64.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.6-x86_64.apk)
- APK: [rill-runtime-v25.12.7-aarch64_cortex-a53.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.7-aarch64_cortex-a53.apk)
- APK: [rill-runtime-v25.12.7-aarch64_cortex-a72.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.7-aarch64_cortex-a72.apk)
- APK: [rill-runtime-v25.12.7-aarch64_cortex-a76.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.7-aarch64_cortex-a76.apk)
- APK: [rill-runtime-v25.12.7-aarch64_generic.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.7-aarch64_generic.apk)
- APK: [rill-runtime-v25.12.7-arm_cortex-a7_neon-vfpv4.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.7-arm_cortex-a7_neon-vfpv4.apk)
- APK: [rill-runtime-v25.12.7-x86_64.apk](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/rill-runtime-v25.12.7-x86_64.apk)
- Checksums: [SHA256SUMS](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/SHA256SUMS)
- Qualification: [qualification.json](https://github.com/hello-yunshu/rill-openwrt-packages/releases/download/v1.10.0-r5/qualification.json)
<!-- release-download:end -->

New installations should use the signed unified Yun feed at:

    https://hello-yunshu.github.io/yun-openwrt-packages/<openwrt-version>/<package-arch>/

For example, with the feed and trust key already configured:

    opkg install rill-runtime
    # or on APK-based OpenWrt:
    apk add rill-runtime

The Runtime manager does not add feed sources, download keys, or bypass signature checks. Remove retired Rill `/feed/` or `/preview/` repository entries before managing packages through the unified source.

## License

Package recipes, scripts, and workflows are licensed under [MIT](LICENSE). Upstream RillML source and dependencies retain their own license terms.
