# Zig profile 与资格证据签名：生产路径实现记录（2026-12-15）

> 范围：只落地"资格层 Zig profile + 证据签名"，不做整仓重写，`rill-runtime-manager` 留作后续。
> 分支 `trae/zig-feasibility`，未 push、未打 Tag、未改 `main`。
> 工具链固定 **Zig 0.17.1**（2026-11-02 发布）。POC 产物是探针 payload，因此证据一律 `releaseEligible=false`。
> **后续进展见 [`2026-12-15-zig-coverage-and-merge-readiness.md`](2026-12-15-zig-coverage-and-merge-readiness.md)**：§4 中第 2、3、4、5 项的当前状态已在那里更新（12/12 覆盖、APK 重建比对已实现、cargo-build 已实测、pulley 已绑定）。

## 1. 实现范围

| 文件 | 改动 | 说明 |
| --- | --- | --- |
| `metadata/zig-toolchain.json` | 新增 | 固定 Zig 0.17.1、官方 tarball 与 PyPI wheel 的 sha256、registry→Zig triple 映射、attestation 约定；生产密钥未配置项明确记录在文件内 |
| `scripts/collect_target_qualification.py` | 增量 | 新增 `--profile {rust,zig,zig+wasmtime}` 及 Zig 参数；`rust` 分支代码路径未改动，默认仍是 rust |
| `scripts/collect_zig_qualification.py` | 新增 | Zig 记录产出：校验活体 Zig 版本等于 pin、校验 triple 映射、**两次重建并与包内二进制逐字节比对**、SDK 归档/配置日志身份、引擎证据 |
| `scripts/build_qualification.py` | 增量 | `assemble_zig()` 组装 schema 5（矩阵作用域 full/poc、releaseEligible 推导）；Zig 证据**必须签名**，签名后再跑一遍校验 |
| `scripts/qualification_attestation.py` | 新增 | Ed25519 规范化序列化与签名/验签；优先 usign（与 feed 签名一致），无 usign 时用 openssl 后端 |
| `scripts/sign_qualification.py` | 新增 | 单独签名 CLI + `--generate-local-key`（本地测试密钥，`.gitignore` 已拒绝 `*.key`） |
| `scripts/verify_qualification.py` | 增量 | schema 5 分支（已有）+ **attestation 强制校验**、`--allow-local-key`；v4 路径行为不变（带 attestation 时额外校验） |
| `scripts/build_zig_payload.sh` | 新增 | 在官方 SDK 内用 Zig 产出保持同一包身份/载荷布局的 IPK（`rill-runtime`、`/usr/bin/rill-runtime`、同 preinst 保护） |
| `scripts/qualified_runtime_artifacts.py` | 增量 | 消费端接受 schema 4/5（其余逻辑不变） |
| `.github/workflows/qualify.yml` | 增量 | `workflow_dispatch.inputs.zig_profile` + `zig-profile` job（24.10 x86_64 / aarch64_generic）：装 pinned Zig → 校验 SDK → 打包 → collect → 签名 → 组装 → 校验 → 上传；`target-registry` job 增加 Zig profile 单测 |
| `tests/test_zig_qualification_profile.py` | 增量 | 21 项：并存、POC 门禁、引擎证据、签名/篡改、本地密钥门禁 |
| `tests/test_zig_qualification_pipeline.py` + `tests/zig_fixture.py` | 新增 | 12 项：`assemble_zig` 作用域/重复/混合 profile、全矩阵需重建一致性、工具链 pin 完整性 |
| `scripts/inspect_runtime_package.py` | **未改动** | 语言无关，Zig IPK 直接通过 |

### 证据结构（schema 5）

```json
{
  "schemaVersion": 5, "buildProfile": "zig | zig+wasmtime",
  "qualificationState": "automated-qualification | profile-poc",
  "releaseEligible": false,
  "package": { "name": "rill-runtime", "version": "1.5.6", "release": 11,
               "payloadSource": [{"path": "docs/.../runtime_probe.zig", "sha256": "…"}] },
  "matrix": { "registry": "metadata/openwrt-targets.json", "scope": "full | poc", "targets": [...] },
  "build": { "profile": "zig",
             "zig": {"version": "0.17.1", "optimize": "ReleaseSmall", "linkMode": "dynamic-musl"},
             "runtimeFeatures": ["bandit"], "dependencies": {"thirdParty": [], "engine": null},
             "wasmEngine": { "engine": "wasmtime v49.0.6",
                             "features": ["component-model","runtime","cranelift"],
                             "source": "prebuilt-release",
                             "asset": {"url": "https://github.com/bytecodealliance/…", "sha256": "…"} } },
  "targets": [ { "zigTarget": "x86_64-linux-musl", "sha256": "…", "binarySha256": "…",
                 "reproducibility": {"checked": true, "runs": 2, "byteIdentical": true},
                 "sdk": {"archiveSha256": "…", "configurationLogSha256": "…"} } ],
  "attestation": { "algorithm": "ed25519", "canonicalization": "json-sorted-compact-utf8-excluding-attestation",
                   "publicKey": "…", "publicKeySha256": "…", "keySource": "local-test", "signature": "…" }
}
```

签名覆盖除 `attestation` 外的**全部字段**（含 `buildProfile`、`package.payloadSource`、`build.wasmEngine`、每行 `sha256`/`binarySha256`），因此改写任一字段都会验签失败。

## 2. 实际验证结果（真实 SDK、真实字节）

环境：Zig 0.17.1；SDK 24.10.8 x86-64 `ac4a0405…`、armsr-armv8 `5f430f5b…`（均按官方 sha256sums 校验）；wasmtime v49.0.6 官方 `x86_64-musl-c-api`（sha256 `08a2e0b9…`）。

| 链路 | 命令 | 结果 |
| --- | --- | --- |
| 纯 Zig ×2 目标 | `collect --profile zig`（x86_64、aarch64_generic）→ `build_qualification` → 签名 → `verify` | **PASS**；两行 `reproducibility.byteIdentical=true`；payload sha256 `9cae7a89…` / `3503a55c…`（与上一轮沙箱重建结果一致） |
| Zig+Wasmtime ×1 目标 | `collect --profile zig+wasmtime --engine-source prebuilt-release` → 组装 → 签名 → `verify` | **PASS**；payload 15,867,120 B；引擎证据 `wasmtime v49.0.6` + 官方 asset sha256 |
| 篡改引擎证据 | 改 `build.wasmEngine.asset.sha256` 后校验 | **拒绝**：`attestation signature does not cover the current evidence`（rc=1） |
| 去签名 | 删除 `attestation` 后校验 | **拒绝**：`Zig evidence must carry an attestation block`（rc=1） |
| 本地测试密钥 | 不带 `--allow-local-key` | **拒绝**：`local test signing key is not a production qualification key` |
| Rust 旧路径回归 | 对 Release v1.5.6-r11 的 `qualification.json` 跑原校验 | **PASS**（行为未变） |
| 单元测试 | `python3 -m unittest discover -s tests` | **119 项全过** |
| 仓库门禁 | `py_compile`、`bash -n scripts/*.sh`、`git diff --check`、YAML 解析 | 全过 |

对应证据文件：

- `docs/zig-feasibility/evidence/qualification-zig.json`（2 目标，已签名，`profile-poc`）
- `docs/zig-feasibility/evidence/qualification-zig-wasm.json`（1 目标，已签名，`profile-poc`）
- `docs/zig-feasibility/evidence/qualification-pipeline.txt`（上述五条校验的原始输出，含 rc）

复现（节选）：

```bash
# 1) 在官方 SDK 内产出 Zig IPK（保持 rill-runtime 身份与载荷布局）
bash scripts/build_zig_payload.sh --sdk "$SDK" --zig "$ZIG" --target x86_64-linux-musl \
  --source-dir docs/zig-feasibility/probe --entry runtime_probe.zig
# 2) 采证（含两次重建并逐字节比对）
python3 scripts/collect_target_qualification.py --profile zig --package <ipk> --channel stable \
  --openwrt-version 24.10.8 --architecture x86_64 --pkgtype ipk --source-dir "$PWD" \
  --sdk-dir "$SDK" --sdk-archive-sha256 <sha> --config-log <log> --zig "$ZIG" \
  --zig-target x86_64-linux-musl --payload-dir docs/zig-feasibility/probe \
  --payload-entry runtime_probe.zig --allow-missing-feeds --output <record.json>
# 3) 组装 + 签名 + 立即复核
python3 scripts/build_qualification.py --records <dir> --package-commit "$(git rev-parse HEAD)" \
  --run-id 1 --run-attempt 1 --artifacts-dir <ipk-dir> \
  --sign-private-key <key> --sign-public-key <pub> --sign-tool openssl --key-source local-test \
  --output qualification-zig.json
python3 scripts/verify_qualification.py qualification-zig.json --allow-profile-poc \
  --allow-local-key --artifacts-dir <ipk-dir>
```

## 3. 关键设计决定

1. **不伪造 Rust 字段**：schema 5 显式声明 `buildProfile`，v4 与 v5 并行分发；Rust 证据链的采集器与校验分支未改。
2. **重建即证明**：Zig 侧不再依赖"编译器版本字符串"自证，而是同一 pin 下**两次独立构建 + 与包内二进制逐字节比对**；不一致直接拒绝采证。
3. **保留 WASM 就必须保留 Rust 证据**：`zig+wasmtime` 强制 `wasmEngine`；`cargo-build` 需 Rust 工具链 + 引擎 lock 摘要 + 漏洞库快照 + 0 漏洞；`prebuilt-release` 需官方 URL + asset sha256 且版本与 URL 一致。
4. **矩阵作用域**：`scope=full`（12 条）才可 `releaseEligible=true`；`poc` 子集强制 `profile-poc` 且禁止 release；消费端默认拒绝非 release 证据。
5. **签名位置与密钥规范**：签名在组装后立即进行，`build_qualification` 在 Zig 路径上**拒绝产出未签名证据**；生产密钥走 `secrets.QUALIFICATION_SIGNING_KEY`（base64 Ed25519 私钥），无密钥时用本地测试密钥并打 `keySource=local-test`，校验端需 `--allow-local-key` 才接受。

## 4. 仍未完成 / 未验证

1. **生产签名密钥未配置**：`qualification` 签名密钥尚未纳入密钥管理；目前只有本地测试密钥路径可用（CI 里以 `keySource=local-test` 标记，永远不可成为 release）。
2. **未跑满 12 条矩阵**：本地只验证了 24.10.8 的 x86_64 与 aarch64_generic（IPK）。25.12 APK、mediatek/bcm27xx/ipq40xx 未构建；`zig+wasmtime` 只有 x86_64。
3. **APK 重建比对未实现**：`collect_zig` 的重建比对目前仅支持 IPK（APK 会显式要求 `--skip-rebuild`，且 full matrix 会因此拒绝 release）。
4. **`cargo-build` 引擎分支未实测**：本地沙箱无 Rust 工具链，只验证了 `prebuilt-release` 分支；`cargo-build` 的 lock/audit 校验由单测覆盖，未跑真实 cargo-audit。
5. **`pulley` 未强制**：ARM32/mips 行需要 pulley feature，当前脚本有 `--engine-pulley` 开关但未与 registry 自动绑定。
6. **CI job 未在 GitHub 上执行**：仅做 YAML 解析与本地等价命令验证；`zig-profile` job 的 SDK 下载/缓存、artifact 上传路径未经真实 runner 验证。
7. **SDK feed 身份本地缺失**：沙箱 SDK 未 `feeds update`，采证用 `--allow-missing-feeds`；生产 CI 仍会执行 `verify_sdk_feeds.py` 并要求 base/packages 身份。
8. **payload 仍是探针**：`runtime_probe.zig` / `wasmtime_probe.zig` 不是可发布 Runtime；`releaseEligible=false` 是刻意设置。
9. **既有 v4 证据可被"填字段"伪装**（上一轮已记录）：本轮通过 v5 强制签名收紧了 Zig 侧，但 Rust v4 证据仍未签名——若要覆盖，需要给 v4 增加可选签名并逐步强制。
