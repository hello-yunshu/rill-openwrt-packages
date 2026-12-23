# Rill OpenWrt Packages

[简体中文](README.md) · **English**

Shared Rill Runtime packaging for OpenWrt, with pinned RillML sources and per-target build evidence.

[Releases](https://github.com/hello-yunshu/rill-openwrt-packages/releases) · [Qualification](https://github.com/hello-yunshu/rill-openwrt-packages/actions/workflows/qualify.yml)

## Install

Configure the [signed Yun feed](https://github.com/hello-yunshu/yun-openwrt-packages/blob/main/docs/INSTALL.md). Use `opkg install rill-runtime` on OpenWrt 24.10.8 or `apk add rill-runtime` on 25.12.6. Run `/usr/bin/rill-runtime --version` to verify the installation. Migrate consumers before removing any existing `rill-runtime-preview` package.

## Source and verification

The source pin is RillML `1.5.6` at `a2fb93a46938cbce05696c113876ab00d5c80702`, packaged as `1.5.6-r10`. Check the [target registry](metadata/openwrt-targets.json) and verify `qualification.json`, `SHA256SUMS`, and package bytes from the same successful run.

[Packaging reference (Chinese)](docs/REFERENCE.md) · [Signing keys](keys/README.md) · [MIT license](LICENSE)
