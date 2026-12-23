# Rill OpenWrt Packages

**简体中文** · [English](README.en.md)

为 OpenWrt 构建和发布共享的 Rill Runtime。软件包固定到 RillML 的 Git 提交，并附带目标架构、来源和包校验信息。

[发布版本](https://github.com/hello-yunshu/rill-openwrt-packages/releases) · [构建验证](https://github.com/hello-yunshu/rill-openwrt-packages/actions/workflows/qualify.yml)

## 安装

按 [Yun 软件源安装说明](https://github.com/hello-yunshu/yun-openwrt-packages/blob/main/docs/INSTALL.md)配置签名软件源，再安装 Stable 包 `rill-runtime`。

| OpenWrt | 包格式 | 安装 |
| --- | --- | --- |
| 24.10.8 | IPK | `opkg install rill-runtime` |
| 25.12.6 | APK | `apk add rill-runtime` |

安装后运行 `/usr/bin/rill-runtime --version`。若已有 `rill-runtime-preview`，请先确认依赖它的插件已迁移，再通过包管理器移除旧包。现有 Rill 专属软件源的迁移说明见[打包与分发参考](docs/REFERENCE.md)。

## 构建与验证

- **当前打包来源**：RillML `1.5.6`，固定提交 `a2fb93a46938cbce05696c113876ab00d5c80702`，包版本 `1.5.6-r10`。机器可读记录见 [rill-runtime.json](metadata/rill-runtime.json)。
- **构建目标**：两个 OpenWrt 版本各覆盖六种包架构，详见[目标清单](metadata/openwrt-targets.json)。实机运行须另行验证。
- **下游集成**：固定本仓库的完整提交 SHA，校验同一次成功构建的 `qualification.json`、`SHA256SUMS` 和包字节，再交由宿主插件验证服务、权限与回滚。Runtime 包提供 `/usr/bin/rill-runtime`。LuCI 的共享管理组件由此仓库提供配方，通过 Yun 软件源分发。

## 文档

[打包与分发参考](docs/REFERENCE.md) · [签名公钥](keys/README.md) · [RillML 上游](https://github.com/hello-yunshu/rill-ml)

## 许可证

打包配方、脚本及工作流使用 [MIT](LICENSE) 许可证。上游源码和依赖适用各自的许可证。
