# Zig 资格 profile 与整仓 Zig 化的收益评估（2026-12-14 续）

> 承接 [2026-12-14-zig-feasibility.md](2026-12-14-zig-feasibility.md)。本轮做了两件事：
> 1）在保留现有 Rust profile 的前提下，新增 Zig 资格 profile 并**生成、校验了真实 POC 证据**；
> 2）逐层量化"整仓 Zig 重写"的收益与代价。
>
> 工具链已固定：**Zig 0.17.1**（2026-12-14 官方 latest stable，`master` 为 0.18.0-dev），PyPI wheel `ziglang-0.17.1`，sha256 `ea6cc5d87b033cf0aedfbc8f9549a908cae6c50ac31f1698188fa48a74524b54`；SDK 为 24.10.8（x86-64 `ac4a0405…`、armsr-armv8 `5f430f5b…`，均按官方 sha256sums 校验）。所有 IPK 都在真实 SDK 里用 OpenWrt 打包链产出，没有手搓包。

## 问题 1：资格层能否从 Rust 改成 Zig

### 1.1 先拆成三层，结论完全不同

| 层 | 是不是 Rust 绑定 | 证据 |
| --- | --- | --- |
| **产物契约**（包名/版本/ELF class·machine/`/lib/ld-musl-*.so.1`/0755/payload 白名单） | **否**，语言无关 | 上一轮 Zig payload IPK 通过 `inspect_runtime_package.py`；本轮两个 Zig IPK 再次通过（见 `evidence/qualification-zig-profile.json` 的 `binarySha256`/`interpreter`） |
| **校验器**（`verify_qualification.py`） | **名义绑定，实际可被满足** | 把官方 `qualification.json` 的 `build.rustToolchain` 改成 `0.17.1`、`resolvedWasmtime` 改成 `wasmtime v49.0.6` 后，**未改动的校验器直接 PASS**（`evidence/verify-evidence.txt` 第 6 段）。也就是说，它校验的是"证据形状"，不是"谁编译的" |
| **产出器**（`collect_target_qualification.py` + 工作流） | **是硬绑定** | 它要求活体 `rustc --version`、`cargo tree -p rill-runtime`、`cargo metadata`、`Cargo.lock` 摘要与 `cargo-audit` 结果；没有 Rust 工具链就无法产出证据 |

这个发现改变了结论的落点：**不是"校验器拒绝 Zig"，而是"产出器只会写 Rust 证据"**。因此 Zig 化的关键是新增一个**显式 profile**，而不是伪造 v4 字段——因为伪造的 v4 恰恰能混过现有校验器（这本身就是现有校验链的一个缺口，见 1.5）。

### 1.2 新增的 Zig profile（schemaVersion 5）字段设计

本轮实现（[verify_qualification.py](file:///workspace/rill-openwrt-packages-gj31u4o2/scripts/verify_qualification.py#L172-L446)）：

```json
{
  "schemaVersion": 5,
  "buildProfile": "zig" | "zig+wasmtime",
  "qualificationState": "profile-poc" | "automated-qualification",
  "releaseEligible": false,
  "package": { "name": "rill-runtime", "recipe": "...", "binary": "/usr/bin/rill-runtime",
               "version": "1.5.6", "release": 1,
               "payloadSource": [{"path": "docs/.../runtime_probe.zig", "sha256": "…"}] },
  "matrix": { "registry": "metadata/openwrt-targets.json", "scope": "poc" | "full",
              "targets": [ /* 5 元身份：openwrtVersion,target,subtarget,packageArch,pkgtype */ ] },
  "build": {
    "profile": "zig",
    "zig": { "version": "0.17.1", "optimize": "ReleaseSmall", "linkMode": "dynamic-musl" },
    "defaultFeatures": true,
    "runtimeFeatures": ["bandit"],
    "dependencies": { "thirdParty": [], "engine": null },
    "wasmEngine": null
  },
  "targets": [ /* 每行：zigTarget、IPK sha256、binarySha256、ELF/loader、sdk 身份、包元数据 */ ]
}
```

Zig 侧替换掉的 Rust 证据：

| Rust profile 证据 | Zig profile 对应物 |
| --- | --- |
| `rustc --version` | `build.zig.version`（3 段 semver，固定 0.17.1） |
| 编译/优化参数 | `build.zig.optimize` ∈ {Debug,ReleaseSafe,ReleaseFast,ReleaseSmall} |
| 链接方式 | `build.zig.linkMode` ∈ {static, dynamic-musl} |
| `rustTarget`（来自 `rust-values.mk`） | 由注册表 `rustTarget` 推导 Zig triple（`zig_target()`，[L175](file:///workspace/rill-openwrt-packages-gj31u4o2/scripts/verify_qualification.py#L175)），逐行比对 |
| `Cargo.lock` + `cargo-audit` | `build.dependencies.thirdParty`（POC 为 `[]`，即零第三方依赖）+ `package.payloadSource` 文件哈希（校验器会真的去读仓库文件重算哈希） |
| `resolvedWasmtime`（每行） | `build.wasmEngine`（构建级，见 1.3） |

保留的、与语言无关的检查：包身份、上游不可变 commit/tag 派生、ELF class/machine/ABI/loader、payload 白名单、SDK 归档与配置日志哈希、`--artifacts-dir` 时对真实 IPK 字节复检。

### 1.3 关键判断：保留 WASM 时，Rust 证据必须保留

Wasmtime 仍然由 Cargo 构建（`crates/rill-runtime/Cargo.toml` 的 wasmtime 49.0.6，feature 含 `pulley/component-model/runtime/parallel-compilation`），所以 Zig 只是**宿主语言**，引擎的供应链证据不能省。新 profile 强制：

- `zig+wasmtime` ⇒ `runtimeFeatures` 必须含 `wasm`，且必须给出 `build.wasmEngine`；
- 引擎 `features` 必须覆盖 `{component-model, runtime, cranelift}` 且**不得**出现 `component-model-async`（与 Rust profile 的边界一致）；
- 引擎来源二选一，各自带完整证据：
  - `cargo-build`：`rust.toolchain`、`rust.lockSha256`、`rust.audit.database{last-commit,last-updated}`、`vulnerabilityCount=0`、`warnings={}`、`ignoredAdvisories=[]`；
  - `prebuilt-release`：官方 `https://github.com/bytecodealliance/wasmtime/releases/download/…` URL + `asset.sha256`，且引擎版本必须出现在 URL 里。
- 纯 Zig（无 WASM）profile 才允许 `dependencies.thirdParty=[]` 且 `wasmEngine=null`；声明 `wasm` 却不给引擎来源会被拒绝。

实测（`evidence/verify-tamper.txt`）：把 POC 引擎改成 `cargo-build` 但抽掉 Rust 字段，校验器同时报 4 条错——`Rust toolchain identity` / `dependency lock digest` / `advisory database identity` / `audit is unresolved`。这正面回答"是否仍必须保留 Rust 证据"：**是，且必须精确到引擎版本、feature 边界、锁文件与漏洞库快照**。

补充一条实测限制：Wasmtime C API 只把版本暴露为编译期宏 `WASMTIME_VERSION`，**没有运行时版本查询函数**；POC 二进制因此只能通过编译时头文件自报 `"engine":"wasmtime v49.0.6"`（本轮实际运行输出，见下）。所以引擎身份只能是"构建输入事实"，不可能靠运行时探测补齐——这进一步说明 provenance 必须落盘。

### 1.4 与 Rust profile 并存

- 分发按 `schemaVersion`：4 → `verify_v3`（原样未动），5 → `verify_zig_v5`（[L446](file:///workspace/rill-openwrt-packages-gj31u4o2/scripts/verify_qualification.py#L446)）。
- 消费侧安全阀：`releaseEligible=false` 的证据必须显式 `--allow-profile-poc` 才可读，默认拒绝（日志第 5 段）。
- 矩阵作用域：`scope=full` 必须覆盖注册表全集；`scope=poc` 只能是子集，且**禁止** `releaseEligible=true`（日志 `release-eligible-poc` 用例）。
- 回归：Rust 发布证据仍 PASS（日志第 1 段）；`python3 -m unittest discover -s tests` 共 107 项全过（原有 90 + 新增 17）。

### 1.5 POC 实际跑通的东西

真实 SDK 构建（`build_pkg.sh` → SDK `make package/rill-runtime/compile`）：

| profile | 产物 | IPK 字节 | payload 字节 | payload sha256（前 12） |
| --- | --- | --- | --- | --- |
| zig（x86_64） | `rill-runtime_1.5.6-r1_x86_64.ipk` | 86,276 | 193,344 | `9cae7a89b6cc` |
| zig（aarch64_generic） | `rill-runtime_1.5.6-r1_aarch64_generic.ipk` | 90,082 | 183,808 | `3503a55c2a94` |
| zig+wasmtime（x86_64） | `rill-runtime_1.5.6-r1_x86_64.ipk`（POC 单独存放） | 5,710,242 | 15,867,120 | `65e6ac15f6f4` |

- 两个纯 Zig payload 的 sha256 与**上一轮沙箱重建前完全一致**（`9cae7a89…`、`3503a55c…`），说明 Zig 侧构建可复现，这对资格证据是好消息。
- zig+wasmtime 二进制实际运行输出：`{"component":true,"zig_wasmtime":"ok","engine":"wasmtime v49.0.6"}`（用 SDK musl loader 原生执行）。
- 校验命令与结果（`evidence/verify-evidence.txt`）：
  ```bash
  python3 scripts/verify_qualification.py docs/zig-feasibility/evidence/qualification-zig-profile.json \
    --allow-profile-poc --artifacts-dir <真实 IPK 目录>     # PASS，含字节复检
  ```
- 未打补丁时的行为：`unsupported schemaVersion=5`（日志第 2 段）——所以"跑现有流程"在结构层面必然失败，必须显式加 profile。
- 篡改检测：改 payload 源文件哈希、改 triple、删引擎、改引擎来源、翻转 IPK 字节，全部被拒（`evidence/verify-tamper.txt`）。

生成器是 [build_zig_profile_evidence.py](file:///workspace/rill-openwrt-packages-gj31u4o2/docs/zig-feasibility/poc/build_zig_profile_evidence.py)：它调用仓库自己的 `inspect_runtime_package.inspect()` 和 `openwrt_targets.entries()`，所以证据里的 ELF/包元数据不是手抄的。

### 1.6 1.5 暴露的既有缺口（需要决策）

现有 v4 校验器**无法区分**"Rust 构建"与"把 Rust 字段填成 Zig 值"的证据（日志第 6 段 PASS）。这意味着：

- 今天的安全性来自"产出器在 CI 里跑且只有它能写证据"，而不是校验器；
- 若引入 Zig profile，建议同时加**证据签名/证明**（对 `qualification.json` 做 ed25519 签名，或在 CI 产出 in-toto/SLSA 证明），否则 profile 只是把"可伪造"从一种形状扩成两种；
- POC 已用 `payloadSource` 把"编译输入"绑到仓库文件哈希，但它只证明"文件没变"，不证明"确实是 Zig 编的"。

### 1.7 生产化还差哪些改动（按文件）

| 文件 | 改动 | 量级 |
| --- | --- | --- |
| `scripts/verify_qualification.py` | 已加：v5 分发、`zig_target`、`verify_zig_v5`、`--allow-profile-poc` | +150 行（本轮已完成） |
| `tests/test_zig_qualification_profile.py` | 已加：17 个用例（并存、POC 门禁、引擎证据、篡改） | 207 行（本轮已完成） |
| `metadata/zig-toolchain.json`（新） | 固定 Zig 版本、wheel/tarball sha256、许可 | ~15 行 |
| `scripts/collect_target_qualification.py` | 按 profile 分支：Zig 侧改为"两次构建比对哈希 + 源文件哈希 + ELF 检查"，Rust 侧保留 | ~80–120 行 |
| `scripts/build_qualification.py` | 聚合函数支持 `buildProfile` 与 POC/full 两种作用域 | ~40 行 |
| `scripts/qualified_runtime_artifacts.py` | 产物命名/序列化支持 profile 字段 | ~20 行 |
| `.github/workflows/qualify.yml` | 安装并缓存 Zig（sha256 校验）、按 profile 选择矩阵、上传证据 | ~40 行 |
| `metadata/architecture-capability.json` | 增加 Zig target 映射（或明确以 `zig_target()` 为唯一映射） | ~12 行 |
| `scripts/inspect_runtime_package.py` | **无需改动**（语言无关，已用 Zig IPK 验证） | 0 |

风险与取舍：
- 证据 schema 一旦跨 profile，消费方（更新脚本、feed 构建）都要理解"两种证据"，否则会出现"Zig 证据被当成 Rust 证据"的误用；
- `pulley` 只在 ARM32/mips/OHOS 需要（`backend.rs:71-77`）；POC 未覆盖这些 target，v5 目前只强制三个核心 feature，**ARM32 行应额外要求 pulley**，这条还没实现；
- 若引擎改用 `prebuilt-release`，就偏离了现有"从固定 commit 源码构建"的 provenance 规则；本 POC 用它只是为了在没有 Rust 工具链的沙箱里验证校验逻辑，不代表建议。

## 问题 2：整仓 Zig 重写有没有收益

### 2.1 逐层看

| 层 | 现有实现 | 语言相关吗 | Zig 重写收益 | 结论 |
| --- | --- | --- | --- | --- |
| 产物契约（ELF/loader/包元数据/payload） | `inspect_runtime_package.py`（207 行 Python，调 tar/apk） | 否 | 无 | 保持 |
| 包配方 | 2 个 Makefile 共 108 行 + 外部 `rust-package.mk`/`rust-values.mk` | 仅 `Build/Compile` 相关 | 无（Zig 也要 20–60 行配方 + 自建 host 工具链 staging） | Zig 化只对"宿主语言换成 Zig"有意义 |
| feed 签名 | `sign_feed.py`/`verify_feed.py`（450 行）通过 `subprocess` 调 `usign`/`apk`（[sign_feed.py:28-32](file:///workspace/rill-openwrt-packages-gj31u4o2/scripts/sign_feed.py#L28-L32)） | 否（C 工具做事，Python 只编排） | 无 | 保持；重写反而增加签名路径风险 |
| 资格脚本 | `collect/build/verify/qualified_runtime_artifacts/...` 共 19 文件 2,923 行（含 5 个 shell） | 逻辑相关，Rust 只在"证据内容"层 | 无（Zig 版仍要写同样的 JSON/子进程/哈希逻辑，且失去可读审计） | 保持 Python |
| 包管理逻辑 | `rill-runtime-manager` 613 行 shell + 39 行 rpcd 适配 | 是（shell 语义/转义） | 有（去 jshn/jsonfilter、类型安全、启动 1.3ms） | 唯一值得考虑的设备侧候选 |
| 测试与 CI | 1,962 行 unittest + 1,213 行 workflow | Python 生态绑定 | 无（要用 Zig 重写测试运行器/断言，CI 还要装 Zig） | 保持 |
| 密钥/签名资产、发布流程 | shell + usign/apk + GitHub Actions | 否 | 无 | 保持 |

### 2.2 量化成本

- 需要重写的"基础设施代码"：`scripts/*` 2,923 行 + `tests/*` 1,962 行 ≈ **4,885 行**（Python/shell），外加 1,213 行 YAML 不变但仍要适配；
- 现有门禁会全部失效或需重写：`python3 -m py_compile scripts/*.py`、`python3 -m unittest discover -s tests -v`（[repository-contract.yml:35-36](file:///workspace/rill-openwrt-packages-gj31u4o2/.github/workflows/repository-contract.yml#L35-L36)）、`qualify.yml:36-37` 的单测清单；
- CI 每个 runner 需额外固定 Zig 版本（本机验证过：Zig 0.17 移除了 `@cImport`，`std.Io`/`main` 签名与 0.14 前差异大；不锁版本会直接编译失败）；
- 收益侧：**0 个用户可见变化**（包格式、feed 签名、ELF 契约都由外部工具与 ABI 决定，与脚本语言无关）；维护成本从"读 Python"变成"读 Zig + 维护 Zig 工具链 + 重写测试基建"。

### 2.3 结论

- **整仓 Zig 化没有收益**：语言无关的层（产物契约、feed 签名、包格式）换了等于没换；语言相关的层（资格产出逻辑、测试基建）换成 Zig 只是换实现，还丢掉可审计性与现成测试生态。
- 唯一有实际收益的落点是**设备侧运行时管理器的 Zig 重写**（体积/启动/依赖），但它需要：12 条 target 的构建、`errorCode` 逐字对拍、`apk list` 解析、测试重写；属于"独立包 + 独立 profile"的局部改造，而不是整仓换语言。
- 如果坚持推进，建议的最小路径：先只做**资格 profile 并存**（本轮 POC 已验证可行），再把 manager 作为独立 Zig 包接入该 profile；`rill-runtime` 本体仍保持 Rust 构建，引擎证据继续由 Cargo 产出。

## 未验证项

1. 未在真实 OpenWrt rootfs 安装运行；x86_64 用 SDK loader 原生执行、aarch64 未在本轮重跑（上一轮 qemu 结论仍然有效，但本轮无新增执行证据）。
2. 未覆盖 25.12 APK、ARM32/mips、`pulley` 行；v5 的 pulley 强制规则尚未实现。
3. 未在 CI 里跑新 profile；`collect_target_qualification.py` 的 Zig 分支未实现（本轮只做了校验侧 + 组装器）。
4. 引擎用官方预编译 C API 而非固定 commit 源码构建；`features` 列表来自构建方式推断 + 组件编译行为验证，未从二进制反查。
5. 未做证据签名/attestation；1.6 的缺口仍在。
6. POC payload 是探针程序（`runtime_probe.zig`/`wasmtime_probe.zig`），不是可发布的 Runtime；`releaseEligible=false` 是刻意设置。

## 复现

```bash
# 固定工具链
python3 -m pip download --no-deps ziglang==0.17.1 -i https://pypi.tuna.tsinghua.edu.cn/simple
# 在真实 SDK 内构建（两个架构 / 含引擎版本）
./build_pkg.sh <sdk> x86_64-linux-musl docs/zig-feasibility/probe/runtime_probe.zig -dynamic -lc
# 生成并校验 Zig profile 证据
python3 docs/zig-feasibility/poc/build_zig_profile_evidence.py --profile zig ... \
  --output docs/zig-feasibility/evidence/qualification-zig-profile.json
python3 scripts/verify_qualification.py docs/zig-feasibility/evidence/qualification-zig-profile.json \
  --allow-profile-poc --artifacts-dir <真实 IPK 目录>
# Rust profile 回归
python3 -m unittest discover -s tests
```

改动均在分支 `trae/zig-feasibility`，未 push、未动 `main`。
