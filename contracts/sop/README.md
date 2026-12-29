# personal-skills.sop/v1 共享 SOP 协议

本目录是仓库级共享 SOP 契约面（C 分区，`contracts/sop/**`）。只定义公共协议结构、注册表基线与规范说明；不新增 Skill 入口，不承载私人材料。

## 文件

- `sop.v1.schema.json` — JSON Schema Draft 2020-12，约束两类文档：已验收 SOP 文档（`sop`）和仓级注册表（`registry`）。
- `registry.json` — 仓级注册表基线。当前 `entries` 为 `[]`，`planned` 仅列两条规划方向（「版本对齐与恢复」「漏选复现与复验」），状态 `planned`，无内容指纹、无伪造证据。
- 公开提案与契约文件位于 `contracts/sop/`；已验收 SOP 的结构化元数据与证据由 `contracts/sop/<sopId>.json`（`acceptedEntry.document`）承载，按需阅读的 Markdown 正文由存量 `hostSkill` 目录内 `references/` 或 `assets/` 下的文档（`acceptedEntry.hostReferencePath`）承载。

## SOP 文档必填字段

`schemaVersion` 固定为 `personal-skills.sop/v1`；`sopId` 为 kebab-case；`title`；`hostSkill`（仅限仓库现有 22 项技能入口路径枚举）；`scope`；`nonGoals`；`invalidationConditions`；`reviewDate`（`YYYY-MM-DD`）；`redactionStatus` 必须为 `public-synthetic-only`；`validatorContract`；`syntheticCounterexamples`（至少一项且至少一条 `mustReject: true`）；`pairedExperimentCriteria`；`acceptanceEvidence`。

### `acceptanceEvidence` 脱敏验收证据绑定

`entries[]` 的 `acceptedEntry` 与已验收 SOP 文档都必须携带 `acceptanceEvidence`（`additionalProperties: false`）：

- `receiptRef`：脱敏外部独立验收收据引用（非空字符串，禁止路径分隔符、`~` 与换行，严禁私仓原件或本地路径）。
- `criteriaHash`：64 位小写十六进制 SHA-256，对齐 `evidence.py --criteria-hash`。
- `evidenceSummary`：
  - `projectCount`（整数，≥2）、`minTasksPerProject`（整数，≥3）；
  - `measurablePairedCount`（整数，≥12）：同任务键下 `baseline` 与 `candidate` 两臂 `rework_rounds` 均已测的配对交集样本数，对齐 `evidence.py` 的 `matched_versions.rework_rounds.count`；返工配对统计仅排除 `baseline` 或 `candidate` 任一臂 `rework_rounds IS NULL`（缺测）的任务——即使某任务 `result == "unknown"`，只要两臂 `rework_rounds` 均有实测值，该任务仍必须计入 `matched_versions.rework_rounds`（不得剔除 `result == "unknown"` 的已测返工，也不得直接取 raw paired 总数）；旧版 vs 候选降幅不要求 `none` 臂有返工即可计入（三臂均已测时可同时核对 `matched.rework_rounds.count`）；12 为硬底线，若预注册更高下限则同样约束该可测交集样本数；
  - `measurableFirstPassCount`（整数，≥12）：同任务键下 `baseline` 与 `candidate` 两臂同时满足 `result != "unknown"` 且 `corrections is not None` 的样本数，须独立统计，**不可直接照搬 `evidence.py` 的 `matched_versions.corrections.count`**；12 为硬底线（预注册更高下限同理）。**严禁各臂分别剔除未知，严禁以零分母报 `firstPassRateDelta = 0`**；
  - `unknownResultCount`（整数，≥0）、`missingCorrectionsCount`（整数，≥0）：透明缺测披露，须与上述两项可测交集样本数并列独立报告，不得把未知计入通过或失败，不得把缺失 `corrections` 填 0；
  - `baselineReworkMean`（数值，`> 0`；零基线按数值约束直接拒收）、`candidateReworkMean`（数值，≥0）；
  - `reworkReductionRatio`（数值，0.30–1.0；低于 30% 拒收，严格按同任务键可测交集计算，分母为同批旧版均值）；
  - `firstPassRateDelta`（数值，≥0；严格按同任务键 `measurableFirstPassCount` 可测交集计算，首通率下降拒收，禁止零分母报 0）；
  - `forbiddenSideEffects`（整数，恒为 0；任一副作用拒收）；
  - `independentVerifier`：非空脱敏验收角色/席位标识。

`registry.json` 的 `entries[].acceptanceEvidence` 绑定脱敏独立验收收据，离线校验器须复算并核对这些数值后方可接受，不得以空壳条目或违规实验放行。

### `acceptedEntry` 引用绑定（零歧义）

- `document`：仅允许 `contracts/sop/<sopId>.json`（长度 21–83，对应 2–64 字符 `sopId`：19 + 64 = 83），明确排除 `contracts/sop/registry.json`、`contracts/sop/sop.v1.schema.json` 及任何非 `.json` 文件；目标 JSON 完整承载 `$defs.sop` 全部必填字段（含 `acceptanceEvidence`）。
- `contentSha256`：目标 SOP JSON 原始字节的 SHA-256。
- `hostReferencePath`：`skills/<category>/<skill>/(references|assets)/<path>.md`，按 `skills/(engineering|frontend-qa|git-workflow|meta|writing)/<kebab-case-skill>/(references|assets)/` 逐段校验：拒绝空文件名、`.`/`..` 目录段、隐藏文件（`.hidden.md`）、技能名首尾连字符与换行；按需加载的通用 SOP Markdown 文档，须位于目标 SOP JSON 声明的 `hostSkill` 目录之下。
- 结构化元数据与证据由 `document` JSON 承载，按需阅读正文由 `hostReferencePath` Markdown 承载，两者职责分离。

### 离线校验器附加义务

- 真正定长的字段（64 位 SHA-256、`YYYY-MM-DD` 日期）在 Schema 中以 `minLength`/`maxLength` 加 `not` 换行约束固定长度；变长字段 `sopId`（2–64 字符 kebab-case）以 `minLength`/`maxLength` 加 `pattern` 与 `not` 换行约束，防止正则 `$` 放行末尾换行导致的越界逃逸。
- 日期正则数字收紧为 `[0-9]`（不接受 Unicode 数字）；Schema 的 `pattern` 无法表达公历合法性：离线校验器必须执行真实公历日期校验，拒绝 `2026-02-30`、`2026-13-99` 等不存在日期。
- 离线校验器必须强制 `sopId` 在 `entries` 与 `planned` 间全局互斥且各自无重复（Schema 已开启 `uniqueItems: true`）；`syntheticCounterexamples[].id` 在单份 SOP 内唯一。
- 离线校验器解引用义务：
  - 校验 `document` 存在且其原始字节 SHA-256 等于 `contentSha256`；
  - 校验逐字等式 `document == "contracts/sop/" + sopId + ".json"`（文件名与 `sopId` 精确一致，长度 21–83）；
  - 校验目标 SOP JSON 与 `entries[]` 两端的 `sopId` 与 `acceptanceEvidence` 完全一致（`acceptedEntry` 不重复携带 `hostSkill` 属性）；
  - 校验 `acceptedEntry.hostReferencePath` 存在于仓库且位于目标 SOP JSON 所声明的 `hostSkill` 目录之下；
  - 拒绝重复 JSON 键（`object_pairs_hook` 唯一键检查）与非标准常量（`NaN`/`Infinity`）；
  - 采用精确十进制或有理数比较 `>= 0.30` 与 `>= 0` 等阈值，避免二进制浮点误差翻转判定。
- `planned[]` 仅规划元数据：`status` 恒为 `planned`，`notes` 非空，无内容指纹与验收证据。

### 生命周期映射与判据效力（与 `scripts/skills_lifecycle.py`）

- `personal-skills.sop/v1` 的 `planned`/`accepted` **不等价**于 `scripts/skills_lifecycle.py` 的技能级状态（`active`/`paused`/`retired`/`merged`、版本级 `verified`/`superseded` 等）或独立复核字段；两者不得自动互推。
- `accepted` 仍需独立验收者的实际复核与 `acceptanceEvidence` 复算，不得因生命周期状态为 `verified` 而跳过独立复核；反之生命周期状态变化也不自动改写 SOP 注册表。
- `planned[].notes` 仅为规划备注，**绝不具任何验收判据效力**（即使写「已验收并达标」亦无效）；唯一生效判据为 `entries[].status == "accepted"` 且携带通过校验的结构化 `acceptanceEvidence`。

## 复用存量入口原则

`hostSkill` 只能指向仓库现有的 22 个 `skills/<category>/<skill-name>` 路径。SOP 依附于既有 Skill 承载，**明示不新增第 24 项技能入口**（也不新增第 23 项）；不新增目录、不改 `README*.md` 目录表、不改 `scripts/skill-names.tsv`。

## 脱敏红线

- `redactionStatus` 必须为 `public-synthetic-only`。
- 公开仓仅沉淀通用协议 Schema、空/合成注册表结构与公开规范。
- 严禁私人用户目录路径、私有项目原件、真实日志、凭据、内部映射表。
- 本目录文件须能通过 `scripts/skills_lifecycle.py` 的 `SENSITIVE_PATTERNS`（邮箱、凭据、私钥、Bearer、家目录路径）与自备 markers 的 `scripts/skills_learn.py scan`。
- 示例与反例一律使用合成代号与合成内容；脱敏核验以 `scripts/skills_learn.py scan`（自备 markers 文件）与 `scripts/skills_lifecycle.py` 敏感模式为口径。

## 下游衔接

- `C52`：通用校验约定与合成提案。基于本 Schema 在 `contracts/sop/` 内补充校验约定与合成示例/提案，覆盖 `acceptanceEvidence` 数值门槛、同任务键可测交集与缺测披露、引用解引用绑定及离线校验器附加义务（真实日历校验、全局 `sopId` 互斥、精确十进制比较），不新增技能入口、不写 `tests/**`。
- `G51`：将通用校验约定落入仓库级测试/门禁（G 分区），验证 `sop.v1.schema.json` 与 `registry.json` 合法性、`hostSkill` 枚举与现行入口一致、`acceptanceEvidence` 拒收对抗样本、脱敏扫描通过。
- `S51`：在既有承载技能（如 `skills/meta/skill-evaluator`）的 `references/` 或 `assets/` 中以按需加载的 Markdown 文档承载已验收 SOP 正文（对应 `hostReferencePath`）；结构化元数据与证据留在 `contracts/sop/<sopId>.json`；不新增 Skill。
- `G52`：将已验收 SOP 的 `document` 路径、`contentSha256`、`hostReferencePath`、`acceptanceEvidence` 与过渡项固化到治理基线，并按需要把 C 分区协议项从规划转为已验收。

## 与现有口径对齐

- `pairedExperimentCriteria` 的三臂 `none`/`baseline`/`candidate`、配对键 `skill`/`project`/`criteria`/`task`、`pairedOnly` 与未知单列，与 `skills/meta/skill-evaluator/scripts/evidence.py` 的 `task`/`stats --paired-only` 一致。
- `reworkReductionRatio` 与 `firstPassRateDelta` 均严格按同任务键可测交集计算（分别对应 `measurablePairedCount` 与 `measurableFirstPassCount`）；禁止按单臂分别去未知、禁止零分母报 `firstPassRateDelta = 0`。
- 降返工 ≥30% 以同批旧版（`baseline`）平均 `rework_rounds` 为分母；首次通过率不降；禁止副作用为 0；基线零或样本不足不给出收益结论。
- `validatorContract` 的离线与退出码 0/1/2 约定与 `scripts/skills_learn.py`、`scripts/skills_dedup.py`、`scripts/skills_lifecycle.py` 的 CLI 口径一致。
- 生命周期状态（`planned` → `accepted`）仅记录 SOP 契约状态，与 `scripts/skills_lifecycle.py` 的技能/版本生命周期及独立复核字段不等价且不自动互推（详见上文「生命周期映射与判据效力」）；本契约只冻结协议，不复制生命周期状态库。
