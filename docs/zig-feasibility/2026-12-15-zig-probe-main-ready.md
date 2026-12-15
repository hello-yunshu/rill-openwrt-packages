# Zig 探针：main 合并资格与永久实验隔离（2026-12-15）

> 状态：**EXPERIMENTAL / NOT RELEASE ELIGIBLE**。本文件描述候选分支
> `trae/zig-main-ready-2026-12-15` 上的研究基础设施，它**可以合并源码**，但它产生的探针
> 永远不能取得正式 Runtime 发布资格。正式 Runtime 仍是 Cargo 构建的 Rust 实现
> （`package/rill-runtime/Makefile`），schema 4 Stable 资格、upstream pin 与 Runtime Manager
> 契约均未改动。

## 1. 为什么保留，为什么隔离

可行性评估（[2026-12-14-zig-feasibility.md](2026-12-14-zig-feasibility.md)）的结论是：Zig 不能承接
`rill-runtime` 的 WASM/Bandit 语义。保留探针的价值只在于回答打包问题：Zig 能否为 registry
里每个目标产出真实 IPK/APK，且字节可复现、可执行、可审计。它**不是**第二套 Runtime：

| 维度 | 正式 Runtime | Zig 探针 |
| --- | --- | --- |
| 包名 | `rill-runtime` | `rill-runtime-zig-probe` |
| 可执行路径 | `/usr/bin/rill-runtime` | `/usr/libexec/rill-zig-probe/runtime-probe` |
| 版本命名空间 | `1.5.6-r12`（来自单一版本解析） | `0.0.0-r1`（`build-params.json`） |
| channel marker | `/usr/share/rill/runtime-channel` = `stable` | `/usr/share/rill-runtime-zig-probe/channel` = `experimental` |
| 功能声明 | `defaultFeatures=true`，含 `wasm` | `defaultFeatures=false`，仅 `cli-version`、`pack-file-sha256`、`ed25519-trust-key` |
| 资格状态 | schema 4，可 release eligible | schema 5，`qualificationState=experimental-probe`，`releaseEligible=false` |
| 输出 | Release / feed | CI 测试 artifact，独立目录与唯一命名 |

`scripts/zig_probe_profile.py` 是这套身份的唯一来源；`docs/zig-feasibility/probe/build-params.json`
是唯一构建参数来源。收集器、校验器、CI 都读同一份文件，不接受调用方覆盖。

## 2. OW-A：独立信任根与 fail-closed

`scripts/qualification_attestation.py` + `metadata/qualification-trust.json`：

- 签名数学与信任是两件事。`attestation.publicKey` 与 `keySource` 由待验证 JSON 自报，**不作为信任根**。
- `keySource=external` 必须命中 `metadata/qualification-trust.json` 里 pin 的指纹与工具，否则
  "no trusted production qualification key is configured" / "not in the production trust store" 直接拒绝。
- 当前 `production.configured=false`、`keys=[]`，因此任何 `external` 声明都会被拒绝；本轮不需要、
  也不申请生产签名密钥。
- `keySource=local-test` 只在调用方显式 `--allow-local-test-key` 且证据本身是 experimental 时可用；
  它不产生任何发布资格。
- 工具 allowlist 只有 `usign`/`openssl`；未知工具、非 ed25519 算法、畸形 base64、canonicalization
  变化、公钥指纹不一致、重复 JSON key 全部拒绝。

负向测试见 `tests/test_zig_qualification_profile.py`（AttestationTrustTests）。

## 3. OW-B：探针与正式资格/产物永久隔离

- schema 5 校验器（`scripts/verify_qualification.py:verify_zig_v5`）拒绝 `releaseEligible=true`、
  拒绝 `qualificationState!=experimental-probe`、拒绝 `rill-runtime` 包名与 `/usr/bin/rill-runtime`、拒绝
  `defaultFeatures=true`、拒绝 `bandit`/`wasm` 特性、拒绝任何 `wasmEngine` 声明。
- 正式消费者严格 schema 4：`scripts/qualified_runtime_artifacts.py` 已恢复为只接受 4；
  `release.yml`、`build_feed_manifest.py`、`verify_feed.py` 未改动。
- 探针包不写 Stable channel marker、不 `PROVIDES`、不装 `/usr/bin`，输出到 `output/`/`evidence/`
  下按 target 唯一命名的目录，Stable artifact finder 不会匹配。

## 4. OW-C：证据绑定真实构建输入

每条 target record 记录并交叉验证：

- `packageCommit` 与 `git rev-parse HEAD`（收集时 `--checkout` 校验，校验时 `--checkout` 再校验）。
- `formalRuntime`：`metadata/rill-runtime.json` 的 sha256、upstream commit、版本与 `VERSION` 内容，
  证明正式 pin 与单一版本解析未被改动。
- `build.inputs`：`build-params.json` 与 `sdk-package.Makefile` 的路径+sha256、entry、optimize、
  linkMode、zigArgs、sysroot 身份文件 sha256。
- `package.payloadSource`：真实 `@import` 闭包（当前只有 `runtime_probe.zig`），路径与 sha256 均重算，
  多一个或少一个文件都会失败。
- `build.zig`：pin 版本、官方 archive sha256、编译器二进制 sha256。
- `sdk`：官方 archive sha256、defconfig 日志 sha256、base/packages feed commit。
- `reproducibility`：两次独立重建（各自独立 `--cache-dir`/`--global-cache-dir`）必须与包内二进制逐字节一致，
  且 `shipped/rebuilt` 摘要必须等于该行 `binarySha256`。
- `probeRun`：从包内取出的二进制在真实 loader（或 QEMU）下运行，`--version`/`--self-test`/`--hash`
  的 stdout 与退出码、以及"读不到文件"和"未知命令"必须非零退出。

## 5. OW-D：构建脚本与 SDK 工作区隔离

`scripts/build_zig_payload.sh`：

- 参数全部显式校验：`--sdk --zig --target --package-arch --source-dir --out-dir`，未知参数报错。
- Zig 版本与 target triple 必须命中 `metadata/zig-toolchain.json`；包类型与 SDK prefix 来自 registry。
- 只写 `$sdk/package/rill-runtime-zig-probe`（渲染后的独立配方），并在构建前后比对
  `$sdk/package/rill-runtime/Makefile` 的 sha256，确保正式配方零改动。
- 不复制任何硬编码 r11/r12 pin；探针版本只来自 `build-params.json`。
- 产物选择走 `zig_probe_profile.py --find-artifact`：文件名按包名+版本+release+arch 精确匹配，
  命中必须恰好 1 个；出现 `rill-runtime_*` 一律拒绝；包必须晚于渲染出的配方（拒绝陈旧产物）。
- 所有日志写入 out-dir，stdout 只输出最终包路径。

## 6. OW-E：完整 registry 的独立 CI Gate

`.github/workflows/zig-probe.yml`（非发布 gate）：

- 触发：PR / main push 命中 `docs/zig-feasibility/**`、`scripts/**`、`metadata/**`、`tests/**`、
  本 workflow；以及 `workflow_dispatch`。不再依赖"用户记得勾选"的 opt-in 输入。
- matrix 由 `scripts/zig_probe_matrix.py` 从 `metadata/openwrt-targets.json` + Zig pin 动态生成（12 行）。
- 每行：校验官方 SDK sha256、安装 pin 的 Zig、`feeds update base/packages` + `verify_sdk_feeds.py`、
  构建真实 IPK/APK、QEMU/本机执行包内二进制、收集 record，上传到
  `evidence/<release>-<target>-<subtarget>-<arch>-<pkgtype>/`（唯一目录，同名 APK 不互相覆盖）。
- 聚合：`scripts/check_zig_probe_rows.py` 校验行集合、重复/缺失、文件名与 commit；再用**在 job 内临时
  生成**的测试密钥签名、以 `--require-full-matrix --require-rebuild --require-execution --artifacts-dir`
  校验真实字节。**不读取任何生产签名 secret**。
- 产物名 `zig-probe-evidence-<run>-<attempt>`，明确实验用途，不是 Release 资产。

## 7. OW-F：Wasmtime 明确拒绝

- 不再提供 `zig+wasmtime` 构建 profile：收集器遇到即报错，校验器遇到 `wasmEngine`/`wasm` 即拒绝，
  汇编器遇到引擎身份即拒绝。
- 原因（可核查）：本仓库不持有引擎 Cargo 依赖图的审计证据（RillML 侧依赖图不在本仓审计范围内，
  旧分支也没有留下可复核的 advisory 名称/版本/影响路径）；公开引擎资产没有已验证的 `armv7-musl`
  C API 构建，ARM32 无可用引擎。旧分支的"pulley 字段"不是执行证据，不能当作资格依据。
- `docs/zig-feasibility/probe/wasmtime_probe.zig` 与 `wasmtime_c.zig` 仅作研究输入保留，不参与任何
  CI 构建，也不产生资格结论。

## 8. 权限、数据与清理边界

- 只读：不读取任何生产签名 secret；CI 的测试密钥在 `$RUNNER_TEMP` 内临时生成，随 job 销毁。
- 只写：研究目录 `docs/zig-feasibility/`、`scripts/`、`metadata/zig-toolchain.json`、
  `metadata/qualification-trust.json`、`.github/workflows/zig-probe.yml`、`tests/`；SDK 解包与
  `evidence/` 只存在于 runner 临时目录/工作区，不进入仓库。
- 不触碰：`upstream/`、`vendor/`、`third_party`、`src.lock`/`Cargo.lock`/`go.mod`、正式 recipe、
  Release/feed/签名字段；不更新下游仓库。
- 证据保留：GitHub Actions artifact 默认保留期，不是 Release 资产。

## 9. 未验证项与限制

- 本机（Debian trixie sandbox）缺少 `make`/`gcc` 且 apt 镜像不可达，**无法本地执行 SDK 构建**；
  真实 IPK/APK 构建与三架构执行以本 workflow 在 GitHub Actions 的结果为准。
- Zig 源码已用官方 0.17.1 编译器本地编译并通过 `--version`/`--self-test`/`--hash` 及错误路径检查。
- 不覆盖：正式 Runtime 的功能资格、Stable feed、Release、下游同步；这些保持原状。

## 10. 历史测量（非本 HEAD 证据）

旧分支 `trae/zig-qualification`（`356776c`）记录过纯 Zig 探针 12/12 构建与 193 KB（x86_64）/
183.8 KB（aarch64）/215 KB（armv7）的体积，以及 Zig+Wasmtime 15.87 MB 的对比。那些数字属于旧产物与
旧资格语义，仅作背景，不作为本候选的证据；本候选的证据只认本 workflow 在最终 HEAD 上的 run。
