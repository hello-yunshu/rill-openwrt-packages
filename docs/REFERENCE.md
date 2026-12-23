# Rill Runtime 打包与分发参考

[返回项目首页](../README.md)

## 快速开始

### 在 OpenWrt SDK 中构建

请使用与目标 OpenWrt 版本匹配的 SDK，并先安装 Rust feed：

    ./scripts/feeds update packages
    ./scripts/feeds install rust
    cp -a /path/to/rill-openwrt-packages/package/rill-runtime package/rill-runtime
    echo 'CONFIG_PACKAGE_rill-runtime=y' >> .config
    make defconfig
    make package/rill-runtime/compile V=s

生成的 IPK 或 APK 位于 SDK 的 <code>bin/</code> 目录下。Release 发布后，实际生产使用时
应以本仓库的 immutable Release 及其中同一 qualification run 的
<code>qualification.json</code> 和 <code>SHA256SUMS</code> 为准；Actions artifact
不是长期软件源。


### 历史 Preview 包迁移

历史版本曾单独发布 <code>rill-runtime-preview</code>，并与 <code>rill-runtime</code>
共享二进制路径，因此两者互斥。当前已取消 Preview 包发布，唯一新包名是
<code>rill-runtime</code>。设备上若仍安装旧 Preview 包，manager 会显示 `legacy-runtime-migration-required` 并拒绝
自动替换；先显式卸载旧包，再安装 Stable。包管理器不会同时安装两个都声明拥有
<code>/usr/bin/rill-runtime</code> 的包。

Runtime 与 PM/CFI 消费包继续从已配置并验证的 Yun 统一 feed 安装或更新。

## 版本与来源完整性

版本真相位于：

- <code>package/rill-runtime/Makefile</code>：包版本、release、固定上游 Git commit；
- <code>metadata/rill-runtime.json</code>：上游 immutable commit、来源类型和包身份；
- <code>scripts/check_upstream_version.py</code>：检查本仓库是否跟随已发布 Stable；
- <code>scripts/update_rill_version.py</code>：用于历史 tag 版本同步；当前上游提交由自动更新流程提出并验证。

本仓库不把动态 qualification 状态写进长期 metadata。qualification 状态属于
具体的 GitHub Actions run 和 artifact，避免“旧 metadata 看起来仍然通过”。

本地检查当前 pin 是否仍为上游 main：

    python3 scripts/check_upstream_version.py --json

来源检查会将 metadata 中固定的 commit 与当前 upstream main 对比。上游 main 前进时，
需要审阅精确 commit、包修订号和 qualification 后再更新 pin。

架构能力与证据分层记录在 <code>metadata/architecture-capability.json</code>：package
保留 OpenWrt/Rust helper 的构建能力；<code>metadata/openwrt-targets.json</code> 中的
12 个 release/architecture 组合是自动资格矩阵，不代表单凭列入 registry 就已有可发布
包。Release 资格要求唯一 Stable 包的每一项实际 SDK 包构建、ELF/ABI、元数据和
来源证据全部通过；设备运行资格仍单独记录。下游应使用
<code>scripts/verify_qualification.py</code> 校验 schema v4 的单 Stable 逐目标证据、实际包
字节和 release eligibility。

## Qualification 做什么

<code>.github/workflows/qualify.yml</code> 会：

1. 校验 metadata 固定的 upstream main commit；
2. 按 registry 为 OpenWrt 24.10.8 与 25.12.6 的每个 target 下载对应官方 SDK；24.10
   构建 IPK，25.12 构建 APK；
3. 通过显式、可缓存且版本固定的 qualification toolchain contract（包括
   rustup-init SHA-256）准备 Rust host 工具链，不改变默认 Runtime feature；
4. 保留 OpenWrt <code>rust-package.mk</code> 的交叉编译、链接器和 staging 规则；
5. 检查包元数据、ELF class/machine/ABI、musl interpreter、版本和最终 payload；
6. 确认 payload 包含 <code>/usr/bin/rill-runtime</code>，且不包含 <code>rill-pack</code>；
7. 上传带包 SHA-256、上游 commit 和 run ID 的证据；成功的
   qualification run 随后由独立 promotion workflow 原样提升为 package Release。

工作流会按 OpenWrt SDK 分支缓存可复用的下载内容、Cargo/Rust 输入以及安全范围内的
Rust target 编译结果，并通过 OpenWrt jobserver 以 <code>-j4</code> 运行包构建。cache
和并行编译只用于加速，不构成发布身份或 qualification 证据。cache miss、queued run
或 in-progress run 都不能被当作通过。

## 下游消费约定

建议下游按以下顺序消费：

1. 固定 <code>rill-openwrt-packages</code> 的完整 commit SHA；
2. 检查该 commit 的 OpenWrt qualification workflow 为 <code>completed/success</code>；
3. 下载同一 run 的 <code>qualification-evidence</code>；
4. 校验 artifact 中的包 SHA-256、版本、release 和上游 commit；
5. 再将包放入下游 SDK、镜像或设备发布流程。

包本身只提供通用 Runtime。宿主产品仍需自行验证其 RPC/LuCI/服务生命周期、
权限 ACL、配置迁移、回滚和真实硬件行为。

## OpenWrt feed

兼容期内，<code>feed.yml</code> 仍将同一批已通过 qualification 的包发布到 Rill
旧 feed。这个 feed 不再是新安装的推荐入口：

    https://hello-yunshu.github.io/rill-openwrt-packages/feed/<openwrt-version>/<target>/<subtarget>/<package-arch>/

OpenWrt 24.10 IPK 可将对应目录加入 customfeeds.conf 后运行 opkg update；
OpenWrt 25.12 APK 可将对应目录加入 APK repositories 后运行 apk update。
Feed 采用 OpenWrt 原生签名格式：24.10 的 `Packages.sig` 使用 `usign`，25.12
的 `packages.adb` 使用 apk-tools v3 的 EC repository key。Production signing
已启用；当前 trust-root fingerprint 位于 `keys/README.md`，unsigned 或
development output 永远不会被提升为 production feed。

**新安装使用 Yun 统一源**，不再添加 Rill 专属 source：

    # OpenWrt 24.10 / IPK
    echo 'src/gz yun-openwrt https://hello-yunshu.github.io/yun-openwrt-packages/24.10.8/x86_64/' >> /etc/opkg/customfeeds.conf
    opkg update
    opkg install rill-runtime

    # OpenWrt 25.12 / APK
    echo 'https://hello-yunshu.github.io/yun-openwrt-packages/25.12.6/x86_64/packages.adb' > /etc/apk/repositories.d/yun-openwrt.list
    apk update
    apk add rill-runtime

按 Yun feed 的信任引导说明安装并核验公钥：24.10 的 usign key 以 key ID 命名，位于
`/etc/opkg/keys/e58db45ab792599d`，25.12 的 APK key 位于
`/etc/apk/keys/yun-feed.rsa.pub`。Runtime manager 不会自动下载公钥、添加源或绕过签名校验。
旧 Rill Pages 保留独立签名和 provenance，仅供迁移中的既有配置使用。

Feed 由同一 qualification run 的包构建，部署前执行目录、索引和哈希校验；
只包含 `metadata/openwrt-targets.json` 中当前启用且已验证的 target，不构成对
package 更广泛 OpenWrt/Rust 架构能力的收窄。

## 目录说明

    package/rill-runtime/             canonical OpenWrt package recipe
    metadata/rill-runtime.json       immutable upstream/package provenance
    scripts/check_upstream_version.py Stable drift guard
    scripts/update_rill_version.py   Stable version update helper
    scripts/verify_qualification.py consumer qualification evidence verifier
    tests/test_upstream_guard.py  Stable provenance mutation tests
    scripts/verify_feed.py         feed layout, semantic index and signature verifier
    scripts/build_feed_manifest.py durable feed provenance generator
    scripts/sign_feed.py            exact qualified-byte signing helper
    scripts/release_identity.py     immutable Release identity comparator
    keys/README.md                  key lifecycle and provisioning contract
    .github/workflows/qualify.yml    IPK/APK qualification and evidence
    .github/workflows/release.yml    exact-run Release promotion
    .github/workflows/feed.yml       GitHub Pages feed publication
    .github/workflows/repository-contract.yml
                                      lightweight repository contract checks
    .github/workflows/sync-rill-version.yml
                                      scheduled/manual Stable drift PR

## 参与贡献

提交包或工作流修改时，请：

    git diff --check
    actionlint .github/workflows/qualify.yml
    actionlint .github/workflows/sync-rill-version.yml
    for script in scripts/*.sh; do bash -n "$script" || exit; done
    python3 -m py_compile scripts/*.py
    python3 -m unittest discover -s tests -v

涉及包内容、版本来源或 qualification 的修改，应在 PR 描述中说明：

- 修改的 OpenWrt 版本和架构；
- 上游 RillML tag/commit；
- 是否改变了最终 payload；
- 对应的本地检查和 GitHub Actions run。
