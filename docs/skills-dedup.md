# 查重、合并与优先更新已有 Skill（离线切片）

`scripts/skills_dedup.py` 是 KR1.3 / ADMIT-02「优先更新已有技能」的首个可运行离线内核：读取显式候选清单与本地目录存储，完成异名同义合并、同名异义按适用范围区分、冲突保留、扩充已有步骤、幂等重放、前后目录对照、复用记录与敏感标记扫描。它不扫描真实用户目录或真实会话，不访问网络，不安装任何 Skill，也不修改 `skills/**`、`.harness/`、CI 或门禁脚本。全部测试数据位于 `tests/fixtures/skills_dedup/`，均为合成样例。

## 运行环境与范围

- 只需要 Python 3.12 标准库；本切片自包含，不依赖其他分支或未合入 `origin/main` 的脚本。
- 所有输入来自显式 `--store`、`--input`、`--report`、`--dir`、`--markers-file` 参数。
- 不读取主检出、客户端安装目录或真实会话；不修改权限、不发布、不联网。
- 离线存储目录布局：`STORE/entries/<entry-id>.json`（每个条目一份规范化 JSON）与 `STORE/ledger.json`（已应用批次与报告账本）。

## 命令与退出码

```bash
python -B scripts/skills_dedup.py plan --store STORE --input MANIFEST --json
python -B scripts/skills_dedup.py apply --store STORE --input MANIFEST [--report REPORT] --json
python -B scripts/skills_dedup.py status --store STORE --json
python -B scripts/skills_dedup.py scan --dir DIR --markers-file MARKERS --json
```

退出码：

- `0`：成功。`plan`/`apply` 没有冲突或隐私拒绝；`status` 的 store 有效且未记录冲突；`scan` 未命中标记。
- `1`：冲突或部分完成。`plan`/`apply` 预测或记录到 `conflict_preserved` / `rejected_privacy`（非冲突候选仍正常处理）；`status` 的 store 中已有冲突记录；`scan` 命中至少一个敏感标记。
- `2`：输入校验错误或用法错误（JSON、schema、未知字段、非法名称、重复候选 id、缺失或损坏的 store、缺失文件、未知参数等）。此时**零写入**：不创建 store、不修改条目、不写账本与报告；标准错误以 `error:` 开头。带 `--json` 时（包括 argparse 用法错误）标准输出给出 `{"schema":1,"ok":false,"error":{"code":2,"message":"..."}}`。
- `--help` 退出 `0`。
- 非 `--json` 模式输出确定性人读摘要（决策列表、计数与 state 摘要）。
- 标准输出与标准错误始终以 UTF-8 字节写出，不受 Windows 控制台代码页或 `PYTHONIOENCODING`（如 `gbk`/`cp1252`）影响；`apply` 在写入 store 与报告之前先完成输出序列化与 UTF-8 编码，避免“已写盘后编码失败”。

## 输入 manifest 数据形状

顶层字段仅允许 `schema`、可选 `sensitive_markers`、`candidates`。`schema` 必须为整数 `1`，`candidates` 为非空数组。每个候选：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `id` | 是 | 小写 kebab-case，1–40 字符，批次内唯一 |
| `name` | 是 | 小写 kebab-case，≤48 字符；同名异义候选可共享 `name` |
| `scope` | 是 | 对象，仅允许 `conditions`、`projects`、`roles` 三个字符串数组维度；空数组表示未限定 |
| `triggers` | 是 | 非空字符串数组，触发条件 |
| `behavior` | 是 | 非空字符串数组，实际行为 |
| `steps` | 是 | 非空字符串数组，有序步骤 |
| `dependencies` | 否 | 字符串数组，默认 `[]` |
| `examples` | 否 | `[{"id","ref"}]`，候选内 `id` 唯一；旧例引用随条目保留 |
| `source` | 否 | 对象，仅允许 `agent`、`project`、`kind`；作为来源记录脱敏保存 |

- 所有 JSON 输入文件（manifest、markers 文件、store 条目与账本）单文件上限为 1 MiB；超过上限以退出码 `2` 拒绝且零写入。
- manifest 的 `sensitive_markers` 可为空数组（默认 `[]`，表示不启用脱敏）；非空时每项必须为非空字符串且不得重复。

未知字段、空字符串、重复 JSON 键、重复候选 id 均以退出码 `2` 拒绝且零写入。

## 规则口径

### 规范化与签名

- 文本规范化：NFKC、折叠空白、`casefold`、去除首尾空白与结尾标点 `。．.!！;；,，`。
- 步骤规范化：在文本规范化前先去除常见列表前缀（`-`、`*`、`•`、`1.`、`1)`、`1、`），再折叠空白与结尾标点。
- 语义签名 = `(triggers 规范化集合, behavior 规范化集合, 有序 steps 规范化序列)`。异名同义/同名同义按签名完全相等判定；这是确定性的规范化精确匹配，不是向量或 LLM 语义推断（见「诚实缺口」）。
- 适用范围重叠：只要存在一个维度两侧都非空且交集为空，就判定为**范围不相交**；否则视为重叠（未限定维度按通配处理）。

### 决策类型

| 决策 | 触发条件 | 结果 |
| --- | --- | --- |
| `created` | 名称不同、签名不同、且不是任何已有条目的扩充 | 新建一个条目，保留来源与旧例 |
| `merged_synonym` | 名称不同但签名相同 | 并入既有条目（同名批次内则并入先创建的单一候选），保留并合并别名、来源、旧例与依赖；不新建条目 |
| `merged_duplicate` | 名称相同且签名相同 | 并入同名条目，合并来源、旧例、依赖与适用范围；不重复追加步骤 |
| `updated_extension` | 名称相同且范围重叠、或名称不同，且候选是已有条目的严格扩充：已有 triggers/behavior 均为候选子集，已有 steps 按顺序作为候选 steps 的子序列出现，且新增了步骤/触发条件/行为 | 更新原条目：保留原有步骤原文并插入新步骤，并集 triggers/behavior/dependencies/scope，合并旧例与来源，记录前后差异 |
| `kept_separate` | 名称相同、签名不同、且适用范围至少一个维度不相交 | 按适用范围区分保留：既有条目不变，新建带范围后缀的条目（`<name>--<scope 哈希前 8 位>`） |
| `conflict_preserved` | 名称相同、签名不同、范围重叠，且不构成扩充 | 不合并、不覆盖：既有条目保持不变，候选差异与脱敏快照写入 `conflicts`，退出码 `1` |
| `rejected_privacy` | 敏感标记命中候选 `id` 或 `name`（标识字段无法安全脱敏） | 拒绝该候选，只记录脱敏后的标识与标记摘要，不写入条目；退出码 `1` |

- 候选按 `id` 排序处理，结果与输入数组顺序无关；所有输出排序稳定。
- 同名同义且范围不同时并入同一同名条目并并集适用范围。
- 扩充合并时，原有效步骤按原顺序、原文字保留，新步骤按候选顺序插入；若候选改写或删除了已有步骤且范围重叠，则进入 `conflict_preserved`，不会丢失原能力。

### 幂等与重放

- 批次摘要 `batch_sha256` 由脱敏后的候选记录、标记摘要集合按 `id` 排序后规范化哈希得到。
- `apply` 先把批次摘要与 `ledger.json` 对照：已应用过的批次直接按账本中的报告原样重放，不重写条目、不追加步骤/来源/旧例、不修改账本；标准输出与首次执行字节一致。
- 同一批输入第二次执行后，`entries/*.json`、`ledger.json` 与 `status --json` 均字节稳定。
- `plan` 只读预览，不创建或修改 store；它不读取重放记录，按当前 store 重新预测。
- `batch_sha256` 只由脱敏候选与标记摘要决定，不包含 store 当前状态。解决冲突后，同一 manifest 的 `plan` 会按当前 store 重新预测（可能返回可合并），但用同一 manifest 再次 `apply` 仍按账本返回历史冲突报告与退出码；要生成新批次，需提交候选内容/`id`/标记发生变化的 manifest（或使用新的 store）。

### 前后目录对照

`plan`/`apply` 报告包含 `catalog_diff`：

- `before` / `after`：按条目 id 列出名称、触发条件、实际行为、步骤、依赖、别名、旧例 id 与来源计数；
- `entries`：逐条目 `change`（`created`/`updated`/`unchanged`/`removed`）、`preserved`、`lost` 与字段级新增差异（`scope_added`、`triggers_added`、`behavior_added`、`steps_added`、`dependencies_added`、`aliases_added`、`examples_added`、`sources_added`、`name_changed`）；存在任何字段新增或丢失时 `change` 为 `updated`；
- `capabilities_preserved`：逐条核对原有名称、范围、触发条件、行为、步骤顺序、依赖、别名（`alias:<alias>`）与旧例引用（`example:<id>`）是否全部保留；丢失项写入 `lost`（如 `step:<步骤>`、`steps_order`、`scope.conditions:<值>`、`trigger:<值>`、`behavior:<值>`、`dependency:<值>`、`alias:<值>`、`example:<id>`、`name:<旧名称>`），正常流程应恒为 `true`。

### 复用记录与离线估算

报告与 `status` 输出 `reuse`：

- `candidates`、`created`、`merged`（`merged_synonym` + `merged_duplicate`）、`updated`、`kept_separate`、`conflicts`、`rejected`；
- `duplicate_candidates = merged + updated`（被既有条目吸收、未新建条目的候选数）；`duplicate_rate = duplicate_candidates / candidates`（无候选时为 `0.0`）；
-- `old_example_refs` 与 `examples_retained`：目录保留的全部旧例引用 id（含本轮新增旧例）与总数；
- `offline_rework_estimate`：以每吸收 1 个重复候选折算 15 分钟的**离线合成估算**，`basis` 明确标注 `synthetic offline estimate only; not measured field savings`。它不是现场收益、不是真实复用人次或工时测量。

`status` 聚合所有批次的复用计数并重新计算总重复率；`entries` 每项附带 `fingerprint`（名称、范围、触发条件、行为、步骤、依赖、别名与旧例的规范化哈希），`state_sha256` 为条目集合哈希，`ledger_sha256` 为账本哈希。

### 隐私与脱敏

- `sensitive_markers` 为字符串数组；按长度降序、忽略大小写做字面替换，所有自由文本字段（范围、触发条件、行为、步骤、依赖、旧例 `id`/`ref`、来源元数据）替换为 `[REDACTED]`。
- 标记命中候选 `id`/`name` 时拒绝该候选（`rejected_privacy`），输出中只保留脱敏标识与标记的 SHA-256 摘要。
- 账本与报告只记录 `marker_digests`（SHA-256），不保存标记明文。
- 写入前对序列化后的条目与报告做二次扫描；若仍命中任一标记，则 fail-closed 返回退出码 `2` 且零写入，错误信息不回显标记原文。
- 校验与用法错误消息在写出到标准错误与 `--json` 错误对象之前，会按 `sensitive_markers` 脱敏（例如未知字段名或 argparse 未识别参数中的标记替换为 `[REDACTED]`），不回显标记明文；未知字段值、错误类型等也不回显。argparse 解析失败发生在完整参数解析之前，`main` 会先从原始 argv 中尽力预扫描 `--input`/`--markers-file`（支持 `--flag PATH` 与 `--flag=PATH`）并读取其中已声明的标记用于脱敏；若路径缺失、不可读、超过 1 MiB、JSON 非法或标记声明无法解析，则只能按成功提取到的标记脱敏（此时 argparse 错误只回显命令行 token，不读取或回显文件内容）。
- `scan --dir DIR --markers-file FILE` 只读扫描目录内文件，命中项只返回相对路径与 `marker_sha256`，不回显标记原文。标记文件可为字符串数组或含 `sensitive_markers` 的对象，且必须至少包含一个非空字符串标记（空数组、`{"sensitive_markers": []}` 或缺少 `sensitive_markers` 的对象均以退出码 `2` 拒绝）；对象中的其他多余字段被忽略。

## 报告与状态数据形状

`plan`/`apply --json` 顶层字段：`schema`、`mode`（`plan`/`apply`）、`ok`、`exit_code`、`batch_sha256`、`marker_digests`、`decisions`、`conflicts`、`rejections`、`catalog_diff`、`reuse`、`state_sha256`。每条决策含 `candidate_id`、`name`、`decision`、`target`、`reasons`、`separated_by`、`aliases_added`、`sources_added`、`examples_added`、`steps_added`、`triggers_added`、`behavior_added`、`dependencies_added`。冲突记录含 `candidate_id`、`name`、`target`、`reason`、`differences` 与脱敏候选快照。

`status --json` 顶层字段：`schema`、`ok`、`entries`、`conflicts`（附 `batch_sha256`）、`reuse`、`state_sha256`、`ledger_sha256`。

`status`/`apply` 读取 `ledger.json` 时会校验批次字段与报告内部形状：批次字段 `marker_digests` 与报告级 `marker_digests` 必须为字符串数组；报告 `mode` 必须为 `plan`/`apply`，`ok` 必须为布尔值，`batch_sha256`/`state_sha256` 必须为非空字符串，`decisions` 必须为对象数组（每项须显式包含键 `candidate_id`（非空字符串）、`decision`（非空字符串）与 `target`（非空字符串或 `null`），键缺失或类型不符均拒绝），`conflicts` 必须为含非空字符串 `candidate_id` 的对象数组，`reuse` 的 8 个计数必须为非负整数且 `duplicate_rate` 必须为非负数，`exit_code` 必须为 `0` 或 `1`。任一已校验字段形状损坏均按损坏 store 返回结构化退出码 `2`（stderr 以 `error:` 开头，`--json` 输出 `{schema,ok:false,error:{code:2,message}}`，无 traceback、无写入、错误消息不回显字段值或敏感标记），`status`、`apply --json` 与人读 `apply` 重放行为一致。诚实边界：报告内的 `rejections`、`catalog_diff` 与 `reuse` 除上述字段外的其余字段只按 JSON 原样重放（`--json` 输出或写入报告文件），不参与形状校验；人读重放格式化所读取的字段均已包含在校验范围内。

`scan --json` 顶层字段：`schema`、`ok`、`clean`、`markers_checked`、`scanned_files`、`matches`（`path`、`marker_sha256`）。

## ADMIT-02 对照

| ADMIT-02 验证动作 | 实现决策 | 测试覆盖（`tests/test_skills_dedup.py`） |
| --- | --- | --- |
| 异名同义候选 | `merged_synonym`，合并别名/来源/旧例/依赖，不新建条目 | `test_admit02_synonym_homonym_extension_end_to_end`、`test_synonym_pair_merges_into_single_entry` |
| 同名异义候选（范围不相交） | `kept_separate`，按适用范围保留两个条目 | `test_admit02_synonym_homonym_extension_end_to_end` |
| 同名异义候选（范围重叠冲突） | `conflict_preserved`，保留差异与冲突记录，既有条目不变，退出码 `1` | `test_conflict_preserves_differences_and_existing_entry` |
| 扩充已有步骤候选 | `updated_extension`，保留原步骤原文并追加新步骤，记录前后差异 | `test_admit02_synonym_homonym_extension_end_to_end` |
| 两次执行不重复建条目 | 批次账本重放，条目/账本/状态/报告字节稳定；同 manifest 冲突重放保留历史 | `test_idempotent_second_apply_replays_and_keeps_bytes`、`test_conflict_resolved_plan_but_same_manifest_replay_keeps_history` |
| 前后目录对照与能力未丢失 | `catalog_diff` 与 `capabilities_preserved`；负向覆盖步骤缺失/乱序、范围/触发条件/行为/依赖/旧例/名称/别名丢失与条目删除 | `test_admit02_synonym_homonym_extension_end_to_end`、`test_conflict_preserves_differences_and_existing_entry`、`test_capability_loss_negative_diff_detection` |
| 敏感标记不进入共享内容 | 脱敏、标识拒绝、写入前二次扫描、`scan` 子命令、校验/用法错误消息脱敏（含 argparse 预扫描） | `test_privacy_redaction_rejection_and_scan`、`test_privacy_residual_scan_fails_closed_without_writing`、`test_validation_error_messages_redact_unknown_field_markers`、`test_argparse_error_messages_redact_declared_markers` |
| 校验错误零写入与结构化错误 | 退出码 `2` + `error:` + `--json` 错误对象；1 MiB 上限与 markers 非空约束；损坏 ledger 内部形状校验无 traceback | `test_validation_errors_exit_two_and_zero_writes`、`test_input_contract_limits_and_markers`、`test_corrupted_ledger_report_shape_returns_structured_error` |
| 非 UTF-8 环境输出 | 默认/gbk/cp1252 环境下 UTF-8 输出、emoji 输入 rc=0 且可解析 | `test_unicode_output_under_non_utf8_environments` |
| 确定性 | 与候选顺序无关、跨 store 字节一致 | `test_deterministic_across_candidate_order_and_stores` |

## 红绿证据（本地实跑）

- 红（首轮测试先行，脚本尚未创建）：`python -B -m unittest discover -s tests -p 'test_skills_dedup.py'` → 退出码 `1`，`Ran 11 tests`，`FAILED (failures=11, errors=6)`，首因 `can't open file 'scripts/skills_dedup.py'`。
- 绿（首轮实现后）：`Ran 11 tests`，`OK`，退出码 `0`。
- 第 2 轮补充 M1/M2/M3/m1–m4 回归后全量：`Ran 16 tests`，`OK`，退出码 `0`（含无 `PYTHONUTF8`/`PYTHONIOENCODING` 环境与 `gbk`/`cp1252` 子进程环境）；仓库外 `git archive HEAD` 副本上的 `diff_entry_pair` 能力丢失变异、错误消息脱敏变异与 UTF-8 输出变异均被测试杀死（详见当轮修复回执）。
- 第 3 轮补充 G1/G2 回归后全量：`Ran 18 tests`，`OK`，退出码 `0`（含无 `PYTHONUTF8`/`PYTHONIOENCODING` 环境）；仓库外 `git archive HEAD` 副本上的 argparse 预扫描脱敏变异与 ledger 报告形状校验变异均被测试杀死（详见当轮修复回执）。

## 诚实缺口

- 本切片是离线、全合成样例内核：未接入真实会话采集（与 KR1.1 采集/准入脚本相互独立），未读取真实客户端或用户目录，未操作真实安装。
- 未证明真实跨 Agent 复用，也未复验真实复发率或现场收益；`offline_rework_estimate` 仅为合成估算，不代表真实节省工时。
- KR1.3 旧量化门槛（如新提案重复率 ≤5%、高频故障 90 天复发为 0）本切片不声称达标，需要真实提案流与观察窗口数据。
- 同义判定为规范化精确匹配（文本规范化 + 集合/序列相等），不是语义向量或 LLM 判断；轻微改写措辞但未落在同一规范化签名下的候选会被视为不同条目（可能新建或冲突），后续需要语义相似度与独立复核。
- 尚未对接真实 Skill 目录的 `references/scripts/tests` 指纹与跨项目 Issue/PR 查重；`fingerprint` 目前只覆盖离线条目的名称、范围、触发条件、行为、步骤、依赖、别名与旧例。
- 冲突只做保留与记录，不自动裁决或合并；需人工/独立复核后另行提交新批次。
- 未修改 `scripts/gate.py`、`scripts/meta_gate.py`、`scripts/skill_contracts.py`、`.github/`、`.harness/` 或 `skills/**`；本切片不改变现有门禁与安装行为。
