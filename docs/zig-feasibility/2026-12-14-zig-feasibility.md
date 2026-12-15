# Zig 引入 rill-openwrt-packages 的可行性评估（2026-12-14）

> 状态：历史研究记录，结论仍然有效（Zig 不承接 Runtime/WASM），但其中"资格 profile"的旧设想已被
> [2026-12-15-zig-probe-main-ready.md](2026-12-15-zig-probe-main-ready.md) 取代：当前候选只保留
> **永远 experimental、永不 release eligible** 的 Zig 探针。本文数字属于旧分支时点，不是当前 HEAD 的证据。
> 旧分支 `trae/zig-feasibility`（基于 `main` 78ba109）已推送但未合并。
> 所有"通过/失败"结论都来自当时真实执行；无法执行的部分在 [第 6 节](#6-未验证项与阻断原因) 单独列出，没有用模拟数据顶替。

## 0. 结论摘要

| 组成部分 | Zig 能否承接 | 依据 |
| --- | --- | --- |
| `rill-runtime`（含 WASM 沙箱） | **不能**（当前产品需求下） | 引擎是 Wasmtime/Cranelift；WIT component-model 绑定由 Rust `bindgen!` 生成；体积反而增大 2.0–2.1× |
| WASM handler / component model | **不能** | `crates/rill-runtime/src/handler/wasm.rs:38`、`stateful_wasm.rs:20` 的 `wasmtime::component::bindgen!` 无 Zig 等价物 |
| `rill-runtime-manager`（652 行 shell + rpcd） | **可以，收益有限** | 纯逻辑 + 子进程调用；Zig 版会从 noarch 变成按架构分发，且需重写测试与 12 个 target 的构建 |
| 资格/签名/host 工具（Python + shell） | **不建议** | 审计凭证是"可读的 Python + Cargo.lock + cargo-audit"；换语言只增加审计面，不产生交付价值 |
| 仓库内 `zig cc` 作为 host 交叉编译器 | **可行（已验证）** | 本次用它编出了 OpenWrt 的 `scripts/config/conf` 与全部探针 |
| `rill-xray-agent` / 其他 Rust 线仓库 | **未验证（阻断）** | 该仓库未挂载到本任务环境，无法读配方、无法构建 |

三个关键事实（都有实测支撑）：

1. **交付层不绑定语言**：用真实 SDK 打出的 Zig payload IPK 通过了仓库自带的 `scripts/inspect_runtime_package.py`（ELF class/machine/`/lib/ld-musl-*.so.1`/mode 0755/payload 白名单全部 PASS）。
2. **资格层硬绑定 Rust**：`collect_target_qualification.py` 要求 `rustc` 版本、`cargo tree` 的 wasmtime feature 集、`cargo metadata`、`Cargo.lock` 摘要与 `cargo-audit` 结果；`verify_qualification.py` 再校验 `build.rustToolchain`/`resolvedWasmtime`。共 60 处引用，分布在 11 个文件。
3. **体积不划算**：不含 WASM 的 Zig 版本 193 KB（Rust 7.75 MB），但一旦把 Wasmtime 静态链进来就是 **15.87 MB（x86_64）/ 12.39 MB（aarch64）**，比现有 Rust 产物分别大 **2.05× / 2.12×**。包体积几乎全部由引擎决定，与宿主语言无关。

## 1. 现有配方与产物盘点

### 1.1 只有两个包，配方很薄

- `package/rill-runtime/Makefile`（70 行）：固定 upstream commit（`PKG_SOURCE_VERSION`，`Makefile:11`），`include $(TOPDIR)/feeds/packages/lang/rust/rust-package.mk`（`Makefile:22`），构建只有一行：
  ```make
  $(call Build/Compile/Cargo,crates/rill-runtime,--bin rill-runtime)
  ```
- 真正的交叉编译规则在仓外 feed：`rust-package.mk`（63 行，`cargo install --locked --profile …`）与 `rust-values.mk`（138 行，提供 `RUSTC_TARGET_ARCH` 和各架构 CPU/ABI 映射）。`metadata/architecture-capability.json:21` 明确把能力来源写成 `OpenWrt feeds/packages lang/rust/rust-values.mk`。
- `package/rill-runtime-manager/Makefile`：`PKGARCH:=all`，`DEPENDS:=+libubox +jsonfilter +usign`，无编译步骤，只装 2 个 shell 脚本 + ACL/schema。

### 1.2 产物构成（以 Release v1.5.6-r11 实测解包为准）

| 目标 | 二进制 | IPK/APK | ELF | 依赖 |
| --- | --- | --- | --- | --- |
| 24.10.8 x86_64 | 7,748,267 B | 3,276,910 B | ELF64 / DYN(PIE) / `Advanced Micro Devices X86-64` / `/lib/ld-musl-x86_64.so.1` | `libgcc_s.so.1`, `libc.so` |
| 24.10.8 aarch64_generic | 5,835,379 B | 2,925,235 B | ELF64 / `AArch64` / `/lib/ld-musl-aarch64.so.1` | 同 |

资格矩阵为 `metadata/openwrt-targets.json` 的 12 条（24.10 IPK + 25.12 APK × 6 架构），每条都要求：SDK 源码构建、musl 解释器、版本/载荷/冲突关系、`Cargo.lock` 摘要与供应链审计。

### 1.3 重量在资格链，不在配方

`scripts/collect_target_qualification.py` 的核心断言（节选）：

- `:85-86` `rustc --version` 必须等于 `metadata/build-toolchain.json` 的 `rustToolchain`（当前 1.96.0）；
- `:88-102` `cargo tree -p rill-runtime --target <rustTarget>`，必须只解析出 1 个 wasmtime，且 feature 集含 `component-model/runtime/pulley/cranelift`、不含 `component-model-async`；
- `:105-107` `cargo metadata` 的 crate 版本必须等于包版本；
- `:108-144` `Cargo.lock` SHA-256 + `cargo-audit`（RustSec 库）对"shipped runtime 依赖闭包"零漏洞；
- `scripts/verify_qualification.py:67,69,114-116` 复核 `build.rustToolchain`、`defaultFeatures/wasm`、`resolvedWasmtime`；
- `scripts/build_toolchain.py:10-14` 拒绝 `runtimeFeatures` 里没有 `wasm` 的元数据。

这解释了为什么"换语言"不是只换一个 Makefile：**资格证据本身的 schema 就是以 Rust 输入定义的**。

## 2. 分项可行性

### 2.1 `rill-runtime` 本体 —— 不可行（现阶段）

事实：

- 宿主代码 8,115 行（`crates/rill-runtime/src`）+ 核心算法库 25,859 行（`src`，`rill-ml`）+ 协议 1,625 行 + handler WIT 契约；
- WASM 处理器用 `wasmtime::component::bindgen!` 在编译期生成 WIT 绑定（`handler/wasm.rs:38`、`stateful_wasm.rs:20`），并带 fuel/epoch/内存上限等沙箱策略（同文件 43-56 行）；
- `backend.rs:71-77` 在 ARM32/x86/mips 上切 `pulley32`、OHOS 上切 `pulley64`；
- 我实测 Zig 能通过 C API 驱动 Wasmtime（组件模型可编译），但 C API 只给"动态 component 反射"级别的接口，**没有** WIT 类型化绑定；要复刻 8 千行 Rust 行为等于重写运行时，同时保留 Rust 引擎。

结论：作为"替换 Rust"的收益为负；作为"Zig 外壳 + Rust 引擎"的混合方案，体积 +2.0×、仍依赖 Rust 工具链，唯一好处是宿主逻辑更小 —— 不值得。

### 2.2 WASM 沙箱 / component model —— 不可行

- Cranelift 是运行时编译器，天然是引擎的一部分；Zig 自己的编译器只在构建期产码，不能替代 JIT/AOT 编译 guest wasm。
- Pulley（可移植后端）在 C API 里可配置（`wasmtime/config.h:498 wasmtime_config_target`），所以"Zig 宿主 + pulley"技术可行 —— 但这也说明它只是引擎的一个配置项，不构成"用 Zig 取代引擎"的路径。

### 2.3 `rill-runtime-manager` —— 可行，但要接受三个代价

逻辑（613 行 shell + 39 行 rpcd 适配）全部是：读 `/etc/openwrt_release`、查 `apk/opkg` 状态、拼 JSON、feed/信任检查、目录锁、`opkg/apk` 子进程、semver 比较。

Zig 可实现（且能直接手写 JSON、省掉 `jshn/jsonfilter`），但要接受：

1. `PKGARCH:=all` → 变成按架构（12 个矩阵条目 × 2 格式），feed 文件数上升；
2. 现有测试 `tests/test_runtime_manager_package.py` 是驱动 shell 脚本的，需重写为 Zig 单测 + 端到端（rpcd `list`/`call` 协议不变）；
3. 语义风险集中区是版本比较、错误码/`errorCode` 逐字一致、`apk list` 输出解析 —— 必须逐条对拍。

### 2.4 host 工具 / 资格脚本 —— 不建议

`build_qualification.py`、`sign_feed.py`、`verify_*.py` 是"可读、可审计、无外部依赖"的 Python。改成 Zig 需要额外引入 Zig 工具链、重写 20 个测试，并让审计者读二进制构建逻辑，收益为 0。

### 2.5 `zig cc` 作为 host 编译器 —— 已验证可行

本次沙箱没有 `gcc`（SDK 里的 `host/bin/gcc` 是断链的 ccache 软链），我用 Zig 编出了 SDK 的 `scripts/config/conf`：

```
zig cc -O2 -DNDEBUG -fno-sanitize=undefined -c conf.c ...
```

注意：默认（Debug）编译会因 kconfig 源码里的空指针成员访问被 UB 检查拦截（`preprocess.c:336`），必须 `-O2 -fno-sanitize=undefined`。这说明 Zig 可以作为"救急 host 编译器"，但不建议进入正式构建链。

### 2.6 `rill-xray-agent` 及其他 Rust 线 —— 未验证

该仓库（以及 `mira-mouse`、`homebrew-mira` 等）未挂载到本任务工作区，无法读配方/构建，故不下结论。

### 2.7 新增"旁路"小组件 —— 可行（风险最低的落地位）

例如 `rill-runtime-probe`（诊断客户端）/ feed 探针：无 WASM、无 Rust，实测 193 KB、启动 1.1 ms，且能通过仓库现有载荷校验。若确需在设备侧引入 Zig，这是唯一"低风险、可回滚"的入口。

## 3. 实际验证证据

环境：Debian 13（无 root 包管理、apt 镜像不可达，故 `make`/`gawk`/`qemu-user` 均以解包 .deb 提供）；官方 SDK 24.10.8（x86-64 与 armsr-armv8，sha256 已校验，见 `evidence/measurements.json`）；Zig 0.17.1（PyPI 官方 wheel）。

| # | 实验 | 真实结果 |
| --- | --- | --- |
| E1 | `zig build-exe runtime_probe.zig -target x86_64-linux-musl -O ReleaseSmall` | 静态 musl **191,024 B**，本机直接运行，输出正确 SHA-256 |
| E2 | 加 `--sysroot <SDK toolchain-x86_64_gcc-13.3.0_musl> -dynamic -lc` | **193,344 B**；`PT_INTERP=/lib/ld-musl-x86_64.so.1`、`NEEDED libc.so`、ELF64/x86-64 —— 与资格合同的解释器/机器字段一致；用 SDK 的 musl loader 原生运行通过 |
| E3 | `-target aarch64-linux-musl` + armsr SDK sysroot | **183,808 B**、`/lib/ld-musl-aarch64.so.1`、`AArch64`；`qemu-aarch64 -L <sysroot>` 运行通过，SHA-256 与 x86_64 结果一致 |
| E4 | 在真实 SDK 内用 OpenWrt 打包机制产出 IPK（`docs/zig-feasibility/probe/sdk-package.Makefile`） | 产出 `rill-runtime_1.5.6-r0_x86_64.ipk`（**86,326 B**），仓库自带 `inspect_runtime_package.py` **PASS**（见 `evidence/zig-ipk-inspect.json`） |
| E5 | Zig + Wasmtime C API（`translate-c` 生成 4,134 行/817 个符号）静态链接 `libwasmtime.a` | x86_64 **15,867,056 B**，`{"component":true}`，解释器正确；aarch64 **12,385,248 B**，qemu 运行同样输出 `component:true` |
| E6 | 启动开销（同 loader、40-60 次采样） | Rust `--version` 4.7 ms / `diagnostics` 5.2 ms；Zig `--version` **1.3 ms**、哈希一个文件 2.4 ms；Zig+Wasmtime 编译空组件 6.0 ms |
| E7 | 用 `zig cc` 编 OpenWrt `scripts/config/conf` 并跑通 `make defconfig` | 成功（需 `-O2 -fno-sanitize=undefined`），随后 `make package/rill-runtime/compile` 完成打包 |

尺寸对照（同一 IPK 结构、同架构）：

| 形态 | x86_64 | aarch64 |
| --- | --- | --- |
| Rust 现有产物 | 7.75 MB（IPK 3.28 MB） | 5.84 MB（IPK 2.93 MB） |
| Zig（无 WASM） | 193 KB（IPK 86 KB） | 184 KB |
| Zig + Wasmtime 静态链接 | 15.87 MB（**2.05×**） | 12.39 MB（**2.12×**） |

复现命令（节选）：

```bash
# E2
zig build-exe runtime_probe.zig -target x86_64-linux-musl \
  --sysroot "$SDK/staging_dir/toolchain-x86_64_gcc-13.3.0_musl" \
  -dynamic -lc -O ReleaseSmall -femit-bin=probe-dyn
readelf -l probe-dyn | grep -A1 INTERP   # /lib/ld-musl-x86_64.so.1

# E4（在 SDK 内）
make package/rill-runtime/compile
python3 scripts/inspect_runtime_package.py <ipk> \
  --name rill-runtime --architecture x86_64 --version 1.5.6-r0

# E5
zig translate-c -target x86_64-linux-musl -I "$WM/include" \
  -I "$ZIG/lib/libc/include/generic-musl" -I "$ZIG/lib/libc/include/x86_64-linux-musl" \
  -I "$ZIG/lib/libc/include/any-linux-any" "$WM/include/wasmtime.h" > wasmtime_c.zig
zig build-exe wasmtime_probe.zig -target x86_64-linux-musl \
  --sysroot "$SDK/staging_dir/toolchain-x86_64_gcc-13.3.0_musl" -dynamic -lc \
  "$WM/lib/libwasmtime.a" -femit-bin=wm-probe-static
```

## 4. 硬绑定清单（逐条可查）

| 绑定 | 位置 | 性质 | Zig 侧影响 |
| --- | --- | --- | --- |
| `wasmtime` crate + feature 集 | `crates/rill-runtime/Cargo.toml`（49.0.6，`pulley/component-model/runtime/parallel-compilation`） | 运行时引擎 | Zig 只能通过 C API 调用，不能替代 |
| WIT → Rust 绑定生成 | `handler/wasm.rs:38`、`stateful_wasm.rs:20` | 编译期代码生成 | Zig 无对应 host 生成器 |
| Pulley 后端选择 | `backend.rs:71-77` | 引擎配置 | C API 有 `wasmtime_config_target`，可配置但不可替换 |
| 编译器版本门禁 | `collect_target_qualification.py:85-86`；`verify_qualification.py:67`；`qualify.yml:186-188` | 资格证据 | 需改 schema 才能容纳 Zig 版本 |
| 依赖图/引擎特征门禁 | `collect_target_qualification.py:88-102`；`verify_qualification.py:114-116` | 资格证据 | `cargo tree` 不存在对应物 |
| 供应链审计 | `collect_target_qualification.py:108-144`（Cargo.lock + cargo-audit） | 资格证据 | Zig 无 Cargo.lock；需另立依赖审计模型 |
| 交叉编译 ABI/CPU 映射 | `rust-values.mk`（仓外 feed，138 行）；`architecture-capability.json:21` | 构建规则 | Zig 自带走目标但需自维护 12 条 CPU/ABI 映射 |
| 包格式/载荷/解释器 | `inspect_runtime_package.py:132-193` | **语言无关** | Zig 产物本次实测 PASS |

## 5. 改造方案

### 方案 A（推荐，默认）：不引入 Zig 到交付链

- 改动量：0。
- 依据：交付层无语言诉求；资格层换语言需要重写 60 处断言；体积反而 +2×。

### 方案 B：Zig 承接 `rill-runtime-manager`（唯一现实的中期选项）

需要的改动（估算）：

| 项目 | 内容 | 量级 |
| --- | --- | --- |
| 新增 include | `include/zig-package.mk`（host Zig 下载 + sha256 + staging_dir/host 落地 + `Build/Compile/Zig`） | ~40-60 行 |
| 重写 manager | 状态/refresh/install/repair/update/uninstall、锁、feed/信任检查、版本比较、JSON 输出 | ~700-900 行 Zig |
| 包配方 | `PKGARCH:=all` → 按架构；`DEPENDS` 去掉 `jsonfilter`（保留 `libubox`，rpcd 需要） | ~15 行 |
| 测试 | `tests/test_runtime_manager_package.py` 重写；新增 rpcd `list`/`call` 协议对拍 | ~200-300 行 |
| 资格/工作流 | 新增 Zig 版本门禁与产物证据字段；cache key 覆盖 Zig 工具链 | ~30-60 行 + schema 变更 |
| 矩阵成本 | manager 从 1 个 noarch 包变成 12 条 target 构建 | 构建时间 ×12（脚本极小，可接受） |

收益：去掉 `jshn/jsonfilter` 依赖、消除 shell 转义/`awk` 解析问题、启动更快。
风险：`errorCode`/文案逐字兼容、`apk list` 输出解析、legacy 迁移语义；一旦不一致就是用户可见回归。

### 方案 C：Zig 承接 `rill-runtime`（明确不建议）

- 需重写 8,115 行宿主 + 复刻 WIT 绑定 + 保留 Rust 引擎（体积 +2×），或自研引擎（不可行）；
- 资格链需重写 `collect_target_qualification.py` 的引擎/依赖/审计部分，替换 Cargo.lock/cargo-audit 证据模型；
- 结论：投入产出比最差，且会削弱现有供应链证据强度。

### 方案 D：Zig 只做"旁路组件"（若确有设备侧需求）

新增独立包名（如 `rill-runtime-probe`），不复用 `rill-runtime` 名字、不进 canonical 资格矩阵；照本报告的 E2/E3/E4 流程即可产出可校验 IPK。

## 6. 未验证项与阻断原因

1. **未在真实 OpenWrt rootfs / 设备上安装运行**：环境无 root + 无 OpenWrt 镜像/VM；x86_64 用 SDK musl loader 直接执行，aarch64 用 `qemu-user`（`-L` 指向 SDK sysroot），均非 opkg/apk 安装后的运行态。
2. **未执行完整 `qualify.yml`**：环境无 `rustc`/`cargo`，apt 镜像不可达，无法安装 Rust 1.96 与 cargo-audit；因此没有生成新的 `qualification.json`，资格链结论来自代码审阅（含行号）而非重跑。
3. **WASM 处理器未做等价验证**：Zig 侧只编译了一个空 component，没有跑真实 handler pack、没有 WASI、没有 fuel/epoch/内存上限、没有 handler 信任链（Ed25519 密钥/签名包）。因此"Zig 能替代 handler 宿主"这一说法**不成立**，也不在建议之列。
4. **Wasmtime 用的是官方预编译 musl C API**，不是从 `metadata/rill-runtime.json` 固定 commit 源码构建；体积对比因此偏保守（预编译包含更多 feature）。若按现有 provenance 规则，预编译产物本身就不合规。
5. **ARM32（ipq40xx）/ mips / 25.12 APK 未构建**：只覆盖 x86_64 与 aarch64_generic 的 24.10 IPK；APK 打包、`packages.adb`、APK 签名均未触达。
6. **OpenWrt staging C 库链接未验证**：SDK 的 `staging_dir/target-*/usr/lib` 为空（未跑 feed），无法验证 Zig 链接 `libubox/libubus/json-c`；实际 SDK 全量构建时应可用，但本次未取到证据。
7. **未做可复现构建对比**：Zig 默认会带 build-id/时间相关字段，未与两次构建的字节一致性做校验。
8. **Zig 版本敏感**：0.17 移除了 `@cImport`（必须 `translate-c`），`std.Io`/`main` 签名与 0.14 之前差异大；若引入必须像 Rust 一样锁定版本并写入 `metadata/build-toolchain.json`。
9. **`rill-xray-agent` 未评估**：仓库不在本任务环境内。
10. **体积对比不含 strip 调优**：Zig 侧用 `-O ReleaseSmall`（默认 strip 策略），Rust 侧为现有 release profile（LTO/剥离）；未做"同等优化等级"的二次对齐实验。

## 7. 交付物

当时的分支产物（`evidence/*.json` 属于旧语义与旧 HEAD，已在本候选移除，避免被误认为当前证据）：

- `docs/zig-feasibility/probe/runtime_probe.zig` —— 无 WASM 的打包探针（CLI + 文件 SHA-256 + Ed25519 自检），
  当前候选已改为独立身份 `rill-runtime-zig-probe` 并强制错误路径非零退出
- `docs/zig-feasibility/probe/wasmtime_probe.zig` —— Zig 经 C API 驱动 Wasmtime（研究输入，当前拒绝资格）
- `docs/zig-feasibility/probe/sdk-package.Makefile` —— 在真实 SDK 中产出探针包的模板配方（非 canonical 配方）

当前的实现、证据边界与 CI 说明见
[2026-12-15-zig-probe-main-ready.md](2026-12-15-zig-probe-main-ready.md)。
