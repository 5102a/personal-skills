# personal-skills.sop/v1 共享 SOP 协议

本目录是仓库级共享 SOP 契约面（C 分区，`contracts/sop/**`）。只定义公共协议结构、注册表基线与规范说明；不新增 Skill 入口，不承载私人材料。

## 文件

- `sop.v1.schema.json` — JSON Schema Draft 2020-12，约束两类文档：已验收 SOP 文档（`sop`）和仓级注册表（`registry`）。
- `registry.json` — 仓级注册表基线。当前 `entries` 为 `[]`，`planned` 仅列两条规划方向（「版本对齐与恢复」「漏选复现与复验」），状态 `planned`，无内容指纹、无伪造证据。
- 公开提案与契约文件位于 `contracts/sop/`；已验收 SOP 的按需引用落在对应存量 `hostSkill` 目录内（`references/` 或 `assets/` 下的 `.md`/`.json`）。

## SOP 文档必填字段

`schemaVersion` 固定为 `personal-skills.sop/v1`；`sopId` 为 kebab-case；`title`；`hostSkill`（仅限仓库现有 22 项技能入口路径枚举）；`scope`；`nonGoals`；`invalidationConditions`；`reviewDate`（`YYYY-MM-DD`）；`redactionStatus` 必须为 `public-synthetic-only`；`validatorContract`；`syntheticCounterexamples`（至少一项且至少一条 `mustReject: true`）；`pairedExperimentCriteria`；`acceptanceEvidence`。

### `acceptanceEvidence` 脱敏验收证据绑定

`entries[]` 的 `acceptedEntry` 与已验收 SOP 文档都必须携带 `acceptanceEvidence`（`additionalProperties: false`）：

- `receiptRef`：脱敏外部独立验收收据引用（非空字符串，禁止路径分隔符、`~` 与换行，严禁私仓原件或本地路径）。
- `criteriaHash`：64 位小写十六进制 SHA-256，对齐 `evidence.py --criteria-hash`。
- `evidenceSummary`：
  - `projectCount`（整数，≥2）、`minTasksPerProject`（整数，≥3）；
  - `measurablePairedCount`（整数，≥12）：按同批可测交集统计，即三臂齐全且实测 `rework_rounds` 的任务数，对齐 `evidence.py` 的 `matched.rework_rounds.count`；含 `unknown` 的 `paired` 总数不得虚充；
  - `baselineReworkMean`（数值，`> 0`；零基线按数值约束直接拒收）、`candidateReworkMean`（数值，≥0）；
  - `reworkReductionRatio`（数值，0.30–1.0；低于 30% 拒收，分母为同批旧版均值）；
  - `firstPassRateDelta`（数值，≥0；首通率下降拒收）；
  - `forbiddenSideEffects`（整数，恒为 0；任一副作用拒收）；
  - `independentVerifier`：非空脱敏验收角色/席位标识。

`registry.json` 的 `entries[].acceptanceEvidence` 绑定脱敏独立验收收据，离线校验器须复算并核对这些数值后方可接受，不得以空壳条目或违规实验放行。

### 离线校验器附加义务

- 定长字段（64 位 SHA-256、`YYYY-MM-DD` 日期、`sopId` 等）在 Schema 中以 `minLength`/`maxLength` 加 `not` 换行约束固定长度，防止正则 `$` 放行末尾换行导致的 65 字符逃逸。
- Schema 的 `pattern` 无法表达公历合法性：离线校验器必须执行真实公历日期校验，拒绝 `2026-02-30`、`2026-13-99` 等不存在日期。
- 离线校验器必须强制 `sopId` 在 `entries` 与 `planned` 间全局互斥且各自无重复（Schema 已开启 `uniqueItems: true`）。
- `planned[]` 仅规划元数据：`status` 恒为 `planned`，`notes` 非空，无内容指纹与验收证据。

## 复用存量入口原则

`hostSkill` 只能指向仓库现有的 22 个 `skills/<category>/<skill-name>` 路径。SOP 依附于既有 Skill 承载，**明示不新增第 24 项技能入口**（也不新增第 23 项）；不新增目录、不改 `README*.md` 目录表、不改 `scripts/skill-names.tsv`。

## 脱敏红线

- `redactionStatus` 必须为 `public-synthetic-only`。
- 公开仓仅沉淀通用协议 Schema、空/合成注册表结构与公开规范。
- 严禁私人用户目录路径、私有项目原件、真实日志、凭据、内部映射表。
- 本目录文件须能通过 `scripts/skills_lifecycle.py` 的 `SENSITIVE_PATTERNS`（邮箱、凭据、私钥、Bearer、家目录路径）与自备 markers 的 `scripts/skills_learn.py scan`。
- 示例与反例一律使用合成代号与合成内容；脱敏核验以 `scripts/skills_learn.py scan`（自备 markers 文件）与 `scripts/skills_lifecycle.py` 敏感模式为口径。

## 下游衔接

- `C52`：通用校验约定与合成提案。基于本 Schema 在 `contracts/sop/` 内补充校验约定与合成示例/提案，覆盖 `acceptanceEvidence` 数值门槛及离线校验器附加义务（真实日历校验、全局 `sopId` 互斥），不新增技能入口、不写 `tests/**`。
- `G51`：将通用校验约定落入仓库级测试/门禁（G 分区），验证 `sop.v1.schema.json` 与 `registry.json` 合法性、`hostSkill` 枚举与现行入口一致、`acceptanceEvidence` 拒收对抗样本、脱敏扫描通过。
- `S51`：在既有承载技能（如 `skills/meta/skill-evaluator`）的 `references/` 或 `assets/` 中以文档资源承载已验收 SOP；不新增 Skill。
- `G52`：将已验收 SOP 的文档路径、`contentSha256`、`acceptanceEvidence` 与过渡项固化到治理基线，并按需要把 C 分区协议项从规划转为已验收。

## 与现有口径对齐

- `pairedExperimentCriteria` 的三臂 `none`/`baseline`/`candidate`、配对键 `skill`/`project`/`criteria`/`task`、`pairedOnly` 与未知单列，与 `skills/meta/skill-evaluator/scripts/evidence.py` 的 `task`/`stats --paired-only` 一致。
- 降返工 ≥30% 以同批旧版（`baseline`）平均 `rework_rounds` 为分母；首次通过率不降；禁止副作用为 0；基线零或样本不足不给出收益结论。
- `validatorContract` 的离线与退出码 0/1/2 约定与 `scripts/skills_learn.py`、`scripts/skills_dedup.py`、`scripts/skills_lifecycle.py` 的 CLI 口径一致。
- 生命周期状态（`planned` → 已验收）与 `scripts/skills_lifecycle.py` 的版本/复核字段口径一致；本契约只冻结协议，不复制生命周期状态库。
