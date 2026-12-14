# Zig 资格矩阵覆盖与合并准备（2026-12-15 第二轮）

> 分支 `trae/zig-feasibility`。本轮只做"覆盖 + 对比 + 合并准备"，未发布、未打 Tag、未触发下游。
> 所有数字来自本机真实 SDK 产物与真实执行，标注"未验证"的项没有可用证据，不做推断。

## 1. 覆盖率

### 1.1 官方 SDK（全部按官方 sha256sums 校验）

| release | target/subtarget | 归档 sha256 |
| --- | --- | --- |
| 24.10.8 | x86/64 | `ac4a0405d2eea821b06f93c14ba13ffa90ad0457648903df7dde02570027ab21` |
| 24.10.8 | armsr/armv8 | `5f430f5b30c9ea6dc472710356c139abf916b7ebd5de14e108e9cc204f40a2a4` |
| 24.10.8 | mediatek/filogic | `d9fd074f281823a3023e8f6a73aaac598018c898ec9ac4d1c507b596930d7482` |
| 24.10.8 | bcm27xx/bcm2711 | `d97df62039b38cfea152de7c4c8981178dd3d078187f0cb00f95c0e86fb07ea0` |
| 24.10.8 | bcm27xx/bcm2712 | `7b5fd1f72047c09986c1c24191971bb7caebf276406c7ea6281d62a1931593c1` |
| 24.10.8 | ipq40xx/generic | `b1b6a4a0d18305431c005af5b3750bedcdc4f5578eb757c53a4ce5956337f9f2` |
| 25.12.6 | x86/64 | `1864152619092e781fa36a401960c8e9ae42d6a364c44ee5f0b197ca5f3c0fcc` |
| 25.12.6 | armsr/armv8 | `cbf3343bc3d6dc6180fc84077b966c13596a79904adaadbfe68409d563b0b596` |
| 25.12.6 | mediatek/filogic | `1c04ac47bdfc361d6aab299eb520d570e368013dedcb8d29cf39dc7168ae642e` |
| 25.12.6 | bcm27xx/bcm2711 | `d5faf36e92bc7311f138607606e8dd9fc4a6bda3fcf5277b0a5647515758df8e` |
| 25.12.6 | bcm27xx/bcm2712 | `9edc70b7bd3714ec31512af91c0152be40f029e7ea3ef626eef26d42433bd1ce` |
| 25.12.6 | ipq40xx/generic | `72b2a064190a46b8026e192e29b8ff357dc040850eb3309573124509acbb8a05` |

### 1.2 纯 Zig profile：registry 12/12 全部真实通过

`docs/zig-feasibility/evidence/qualification-zig.json`（schema 5，`matrix.scope=full`，已签名，`keySource=local-test`）。

| 目标 | pkgtype | payload 字节 | payload sha256 | 两次重建逐字节一致 | ELF 契约 |
| --- | --- | --- | --- | --- | --- |
| 24.10.8 x86_64 | ipk | 193,344 | `9cae7a89b6cc…` | PASS | ELF64 / `/lib/ld-musl-x86_64.so.1` |
| 24.10.8 aarch64_generic | ipk | 183,808 | `3503a55c2a94…` | PASS | ELF64 / `/lib/ld-musl-aarch64.so.1` |
| 24.10.8 aarch64_cortex-a53 | ipk | 183,808 | `3503a55c2a94…` | PASS | 同上 |
| 24.10.8 aarch64_cortex-a72 | ipk | 183,808 | `3503a55c2a94…` | PASS | 同上 |
| 24.10.8 aarch64_cortex-a76 | ipk | 183,808 | `3503a55c2a94…` | PASS | 同上 |
| 24.10.8 arm_cortex-a7_neon-vfpv4 | ipk | 215,028 | `9058f287f7cb…` | PASS | ELF32 / EABI5 hard-float / `/lib/ld-musl-armhf.so.1` |
| 25.12.6 x86_64 | apk | 193,344 | `9cae7a89b6cc…` | PASS | 同 x86_64 |
| 25.12.6 aarch64_generic | apk | 183,808 | `3503a55c2a94…` | PASS | 同 aarch64 |
| 25.12.6 aarch64_cortex-a53 | apk | 183,808 | `3503a55c2a94…` | PASS | 同上 |
| 25.12.6 aarch64_cortex-a72 | apk | 183,808 | `3503a55c2a94…` | PASS | 同上 |
| 25.12.6 aarch64_cortex-a76 | apk | 183,808 | `3503a55c2a94…` | PASS | 同上 |
| 25.12.6 arm_cortex-a7_neon-vfpv4 | apk | 215,028 | `9058f287f7cb…` | PASS | 同 armv7 |

同架构不同 OpenWrt 目标得到相同 payload 哈希，是预期结果：Zig 目标是 `aarch64-linux-musl`（基线），与 `aarch64_cortex-a53/a72/a76` 的差异体现在包 `Architecture` 与 ELF 契约，而非指令集。按 CPU 调优（`-mcpu`）尚未纳入证据，见 §5。

### 1.3 Zig + Wasmtime：x86_64 与 aarch64 各一份真实通过

| 目标 | payload 字节 | 引擎 | 逐字节一致 |
| --- | --- | --- | --- |
| 24.10.8 x86_64 | 15,867,120 | wasmtime v49.0.6 `x86_64-musl-c-api`（`08a2e0b9…`） | PASS |
| 24.10.8 aarch64_generic | 12,385,296 | wasmtime v49.0.6 `aarch64-musl-c-api`（`5b26d0ee…`） | PASS |

证据：`evidence/qualification-zig-wasm-x86_64.json`、`evidence/qualification-zig-wasm-aarch64_generic.json`。

两份而不是一份，是因为 schema 5 的 `build.wasmEngine.asset` 只有一处，而官方预编译资产的 URL/sha256 天生按架构不同；`assemble_zig` 要求所有记录的 `build` 完全一致，因此跨架构的 WASM 证据目前无法合成一份。这是 schema 缺口，不是数据缺失；修法是把引擎资产下放到每行，见 §5。

### 1.4 本轮修掉的三个真实缺陷

1. **armv7 target triple 写错**：Zig 0.17.1 拒绝 `armv7-linux-musleabihf`（`error: unknown architecture: 'armv7'`）。Zig 的 32 位 ARM 架构名是 `arm`，CPU 档位属于 `-mcpu` 而非 triple。已改为 `arm-linux-musleabihf` 并同步 `metadata/zig-toolchain.json`、`verify_qualification.zig_target()` 与两条单测；产出的 ELF 为 ELF32/ARM/EABI5 hard-float/`/lib/ld-musl-armhf.so.1`，与 registry 契约一致。
2. **APK 里没有冲突声明**：OpenWrt 25.12 的 apk packer 完全不读 `CONTROL` 的 `Conflicts:`（`include/package-pack.mk` 只写 depends/provides），所以 `CONFLICTS:=rill-runtime-preview` 在 apk 中失效，`inspect_runtime_package` 会以 `conflicts=[]` 拒绝。Rust 配方早已用 `EXTRA_DEPENDS:=$(if $(CONFIG_USE_APK),!rill-runtime-preview (>=0))` 处理，Zig 配方此前漏了，已补齐（并加 `PROVIDES:=rill-runtime`、`PKG_MAINTAINER`）。
3. **`build_zig_payload.sh` 输出相对路径**：`find bin/packages` 相对 SDK 当前目录打印，调用方在别的 cwd 下 `cp` 会失败；CI job 也从未真正跑过这条路。已改为 `find "$sdk/bin/packages"` 绝对路径，并同时匹配 `.apk` 命名（`rill-runtime-1.5.6-r11.apk`）。

### 1.5 APK 逐字节重建比对（本轮新增）

`collect_zig_qualification.shipped_binary()` 原先只支持 ipk，现已支持 apk：用 SDK 自带 `apk --allow-untrusted extract` 解出**设备实际安装的那份字节**，而不是本地猜的 tar 布局。两个 apk 目标都是 `reproducibility.byteIdentical=true`（两次独立重建 + 与包内二进制一致）。

### 1.6 `feeds update` 后的采证

- `git.openwrt.org` 在本沙箱不可达（`fetch-pack: unexpected disconnect`），`./scripts/feeds update base` 失败。
- 改用 GitHub 同 commit 镜像重建 feed 工作树，`scripts/verify_sdk_feeds.py` 通过，身份与 `feeds.conf.default` 的 pin 完全一致：
  - base：`https://git.openwrt.org/openwrt/openwrt.git;v24.10.8` → `0b795ce79e23b553aa184080c390f9ce92a2b6d4`
  - packages：`…packages.git^23abaa6f3b0fdfd76b570031107e5718476ff0c8` → `23abaa6f3b0fdfd76b570031107e5718476ff0c8`
- 在该 SDK 上重新采证 24.10.8 x86_64，记录里带 `sdk.feeds`（`--allow-missing-feeds` 不再需要）。其余 11 行仍在无 feed 身份的 SDK 上采集，记录中不含 `feeds` 字段，校验端据此区分。
- 注意：本轮 feed 字节来自镜像而非 `git.openwrt.org`；commit 相同故内容等价，但"直连 feed 更新"这条路径本身仍未被验证。

## 2. 对比（真实数据）

### 2.1 payload 与包体积

| 架构 | Rust 二进制 | Zig 二进制 | 倍数 | Rust 包 | Zig 包 | 倍数 |
| --- | --- | --- | --- | --- | --- | --- |
| x86_64 | 7,748,267 | 193,344 | 40.1× | ipk 3,276,910 / apk 3,270,339 | ipk 86,290 / apk 86,185 | 38.0× |
| aarch64_generic | 5,835,379 | 183,808 | 31.7× | ipk 2,925,235 | apk 89,919 | 32.5× |
| arm_cortex-a7 | 5,506,620 | 215,028 | 25.6× | ipk 2,607,783 | — | — |

Rust 侧是 Release `v1.5.6-r11` 的真实资产（含 WASM 默认特性），Zig 侧是本轮探针 payload（无 WASM）。体积差主要来自"是否把 Wasmtime 静态链进二进制"，不是 Zig 比 Rust 省 40 倍；带 WASM 的 Zig 是 15.9 MB，反而比 Rust 大。**因此体积数据只能说明"去掉 WASM 引擎后有 25–40 倍差距"，不能当成 Zig vs Rust 的通用结论。**

### 2.2 启动（x86_64，40 次，同一 OpenWrt musl loader，热缓存）

| 二进制 | 中位数 | 最小值 | p90 |
| --- | --- | --- | --- |
| Zig 探针 | 1.121 ms | 1.047 ms | 1.190 ms |
| Rust Runtime | 4.572 ms | 4.219 ms | 6.520 ms |

口径：`--version` 路径，只覆盖进程启动 + 动态加载，不代表 WASM 执行性能。aarch64/armv7 未测：本机无 qemu-user（`apt` 仓库没有 `qemu-user-static`/`qemu-user`，非 root 也无法装），**未验证**。

### 2.3 构建耗时

| 项 | 实测 |
| --- | --- |
| `zig build-exe` 单次（x86_64 探针） | 128 / 132 / 145 ms |
| `make package/rill-runtime/compile` 冷启动整包 | 19.6 s（含 SDK 的 defconfig/prepare/stamp 开销） |
| Rust 整包构建 | **未验证**：本机没有 rill-ml 上游源码检出与 CI 缓存，不能编造 |

### 2.4 qualification v4 与 v5 的字段/校验差异

| 维度 | v4（Rust profile） | v5（Zig profile） |
| --- | --- | --- |
| 编译器身份 | `build.rustToolchain` + `sourceLockSha256` + `cargo tree` 图 + `cargo-audit` 0 漏洞 | `build.zig{version,optimize,linkMode}`，活体 `zig version` 必须等于 pin；**两次独立重建 + 与包内二进制逐字节比对** |
| 源码身份 | `verifiedSource{baseCommit,gitTree,patchedTreeSha256}` + `sourcePatches` | `package.payloadSource[]`（entry 及其 `@import` 闭包，逐文件 sha256，校验端会重算） |
| 目标身份 | 6 元组（含 `rustTarget`） | 5 元组 + `zigTarget`（由 registry 的 rustTarget 派生，不新增第二份 registry） |
| 矩阵 | 必须**恰好等于** registry（缺一行即失败） | `matrix.scope=full/poc`；`poc` 明文禁止 `releaseEligible` |
| WASM 引擎 | `resolvedWasmtime` + feature 集 | `build.wasmEngine`：`cargo-build`（lock 摘要 + 审计快照 + 0 漏洞）或 `prebuilt-release`（官方 URL + asset sha256，且 URL 必须含版本号） |
| 32 位目标 | 无额外要求 | 矩阵含 ELF32 行时 **engine features 必须含 `pulley`**（本轮新增绑定） |
| 完整性 | 无签名，字段可被"填值"伪装 | 强制 `attestation`（Ed25519，覆盖除 attestation 外全部字段），篡改/去签名/本地密钥均拒绝 |
| 产物定位 | 平铺 `artifacts_dir/<artifact>` | 平铺或 `artifacts_dir/<packageArch>/<artifact>`（APK 跨架构同名，见 §1.3 同类问题） |
| 一致性 | 单一 `releaseEligible` 推导 | `full && !local` 才为 true；本轮因本地密钥恒为 false |

`pulley` 绑定的实现：registry 里 `elfClass=ELF32` 的行（armv7）要求引擎 feature 含 `pulley`；collect 侧对 32 位目标强制 `--engine-pulley`，verify 侧对含 32 位行的矩阵强制 `pulley`。原因：pinned 的 Wasmtime 发布资产里 **没有 armv7-musl C API**（只有 `armv7-linux`，glibc），32 位目标要么降级到便携解释器，要么 cargo 自建，不能假装有原生后端。

## 3. `cargo-build` 引擎分支实测

- 工具链：rustup `1.96.0`（`rustc 1.96.0 (ac68faa20 2026-05-25)`），`x86_64-unknown-linux-musl` target，C 链接器用 Zig 0.17.1（wrapper 把 `--target=x86_64-unknown-linux-musl` 翻成 Zig 语法）。
- 源码：`bytecodealliance/wasmtime` `v49.0.6`（`4ba914db…`），`cargo build --release -p wasmtime-c-api` → `libwasmtime.a` 155,965,346 B，**45 s**（依赖已有缓存）。
- 审计：按 Rust 路径同样的"只审计 shipped 子集"口径，从 `Cargo.lock` 生成 224 包图 / 383 条记录的 lock 子集，`cargo audit 0.22.2` + `advisory-db`（`65a1036c…`，`2026-12-14T16:56:49+01:00`）：**8 个漏洞**（`rustls-webpki 0.103.15`、`serde_json 1.0.140`×3、`url 2.5.7`、`webpki-roots 1.0.7`、`zstd-safe 7.0.0`、`zstd-sys 2.0.9`）+ 2 unmaintained / 10 unsound / 2 yanked。
- 结果：`collect_zig_qualification` **拒绝**产出 cargo-build 证据（审计非 0 漏洞）。这是预期行为，也是这条门禁第一次跑真实数据。
- 结论：**当前 pinned 的 wasmtime v49.0.6 无法通过 cargo-build 证据门禁**；`prebuilt-release` 是唯一已通过真实校验的引擎来源（代价是证据里只有官方资产身份，没有依赖审计——这是一个真实缺口）。

## 4. 合并准备

- 分支：`trae/zig-feasibility`，基于 `main`（`78ba109`，`Share OpenWrt package version resolver (#27)`）。本轮新增 2 个 commit 之上的改动，未 push、未打 Tag、未触发任何发布 workflow。
- 自动发布触发面核对：发布由 tag/release 驱动，本分支只有源码与文档/证据改动，不含版本号、`VERSION`、`package-version.mk`、签名资产变更；`qualify.yml` 的 `zig-profile` job 仅在 `workflow_dispatch` 且 `inputs.zig_profile=true` 时运行，PR 上不会自动执行。
- 门禁：`python3 -m unittest discover -s tests` 121 项全过（新增 2 项：32 位矩阵强制 pulley、APK 同名产物按架构去重）；`py_compile`、`bash -n scripts/*.sh`、`git diff --check` 干净。
- 证据可复核：`verify_qualification.py` 对 12 行全矩阵证据与两份 WASM 证据均 PASS（`--allow-profile-poc --allow-local-key`），并且是**对着真实产物字节**校验（`--artifacts-dir`）。Rust v4 证据回归 PASS。

## 5. 仍阻塞合并 / 未完成事项

1. **生产签名密钥缺失**：所有 Zig 证据都是 `keySource=local-test`、`releaseEligible=false`。这类证据**不能**当作可发布证据；`QUALIFICATION_SIGNING_KEY` 未配置前，合并不等于可发布。
2. **CI 未实跑**：`zig-profile` job 的矩阵仍只有 24.10 的 x86_64/aarch64_generic 两个 ipk 目标，本轮 12 目标的验证全部在本地沙箱完成；runner 上的 SDK 下载/缓存/Zig 安装路径没有真实执行记录。
3. **schema 5 无法表达跨架构 WASM 证据**：`build.wasmEngine.asset` 是单值。建议把 asset（或整个 engine 块）下放到每行，`build.wasmEngine` 只保留"引擎标识 + feature 集合"这些真正共享的字段。
4. **`pulley` 只是绑定，未做真实 32 位 WASM 产物**：没有 armv7-musl 引擎资产，也没编出 ARM32 的 zig+wasmtime 包。
5. **`cargo-build` 分支被真实审计挡住**（见 §3）；要落地需要升级 wasmtime 或引入经批准的例外流程，不能靠放宽门禁。
6. **armv7 未做 `-mcpu` 特化**：Zig 目标是基线 `arm-linux-musleabihf`，`arm_cortex-a7_neon-vfpv4` 的 NEON/vfpv4 没有被利用；若要按 CPU 调优，需要在证据里显式记录 `-mcpu` 并纳入重建比对。
7. **11/12 行缺少 SDK feed 身份**：只有 24.10.8 x86_64 在 `feeds` 就位的 SDK 上采证；`git.openwrt.org` 直连路径未验证。
8. **aarch64/armv7 启动耗时未测**（无 qemu-user），Rust 构建耗时未测（无上游源码）。
9. **payload 仍是探针**：`runtime_probe.zig` / `wasmtime_probe.zig` 不是可发布 Runtime，`profile-poc` / `releaseEligible=false` 是刻意设置。

## 6. 复现（关键片段）

```bash
# 1) 官方 SDK 校验 + 解包（沙箱无 host gcc/make，用 pinned Zig 编 kconfig）
python3 - <<'PY'
# 按 downloads.openwrt.org 的 sha256sums 校验归档
PY
bash scripts/build_zig_payload.sh --sdk "$SDK" --zig "$ZIG" --target arm-linux-musleabihf \
  --source-dir docs/zig-feasibility/probe --entry runtime_probe.zig

# 2) 采证（含两次重建逐字节比对；apk 会自动走 SDK 的 apk extract）
python3 scripts/collect_target_qualification.py --profile zig --package <pkg> --channel stable \
  --openwrt-version 25.12.6 --architecture arm_cortex-a7_neon-vfpv4 --pkgtype apk \
  --source-dir "$PWD" --sdk-dir "$SDK" --sdk-archive-sha256 <sha> --config-log <log> \
  --apk "$SDK/staging_dir/host/bin/apk" --zig "$ZIG" --zig-target arm-linux-musleabihf \
  --payload-dir docs/zig-feasibility/probe --payload-entry runtime_probe.zig \
  --output records/target-qualification-zig-armv7.json

# 3) 组装（--local 表示本地密钥/非发布）+ 立即复核
python3 scripts/build_qualification.py --records <records> --package-commit "$(git rev-parse HEAD)" \
  --run-id 1 --run-attempt 1 --local --artifacts-dir <artifacts> --apk <apk> \
  --sign-private-key <key> --sign-public-key <pub> --sign-tool openssl --key-source local-test \
  --output qualification-zig.json
python3 scripts/verify_qualification.py qualification-zig.json --allow-profile-poc \
  --allow-local-key --artifacts-dir <artifacts> --apk <apk>
```
