# 跨设备 Skill Trace 归并与效果度量

`scripts/skills_trace.py` 是 KR1.7「跨设备 Trace 与效果度量」的离线可运行切片。它只依赖 Python 标准库，读取脱敏后的合成 Trace 记录，完成跨端去重、时间线还原、分类下钻和七项指标复算；不采集真实会话、不访问网络、不写用户目录。

## 快速开始

```bash
python -B scripts/skills_trace.py validate tests/fixtures/skills_trace/example.jsonl
python -B scripts/skills_trace.py summary tests/fixtures/skills_trace/example.jsonl
python -B scripts/skills_trace.py summary tests/fixtures/skills_trace/example.jsonl --json
python -B scripts/skills_trace.py timeline tests/fixtures/skills_trace/example.jsonl --task task-001 --json
python -B scripts/skills_trace.py classify tests/fixtures/skills_trace/example.jsonl --device device-a --json
python -B scripts/skills_trace.py summary tests/fixtures/skills_trace/example.jsonl \
  --window-start 2026-12-20T10:00:00Z --window-end 2026-12-20T10:10:00Z --json
```

子命令：

| 子命令 | 作用 | 过滤参数 |
| --- | --- | --- |
| `validate` | 校验输入并输出记录计数、去重计数与任务单元数 | 无 |
| `summary` | 输出记录统计、分类计数与七项指标 | `--skill --device --client --role --project --version --task --window-start --window-end` |
| `timeline` | 按逻辑任务输出每次尝试的时间线、设备、模式与缺失段 | 同 `summary` |
| `classify` | 输出分类计数、误选/漏选原因与按维度下钻 | 同 `summary` |

通用选项：`--json` 输出确定性 JSON（字段排序固定，不依赖输入顺序）；不带 `--json` 输出中文摘要（同样包含全部伴随量）。过滤器可重复传值，过滤值必须是对应字段的匿名别名/版本标识，非法值返回退出码 2；窗口为闭区间，必须带时区偏移。

退出码：`0` 表示成功；`2` 表示输入、校验、过滤参数或命令行参数错误（错误写入标准错误，前缀 `error:`）。

## 输入格式

`load_files` 支持以下输入，可混合传入多个文件：

1. JSONL：每行一条记录，空行跳过；坏行报错包含 `<文件名>:<行号>`。
2. JSON 数组：元素为记录对象。
3. JSON 信封：`{"schema": 1, "events": [...], "entries": [...], "improvements": [...]}`，可选 `records` 数组；信封内元素自动补 `record_type`。

记录类型由 `record_type` 决定，缺省为 `event`。未知字段、缺少必填字段、非匿名别名、缺少时区、非法枚举、非法数值或布尔类型都会抛出 `TraceError`（CLI 退出码 2）。所有标识符使用小写匿名别名（如 `device-a`、`task-001`、`skill-demo`），不得写入真实主机名、用户名、绝对路径或会话原文。

校验上限：一般匿名别名匹配 `^[a-z0-9][a-z0-9._-]{0,63}$` 且最长 64 字符；`skill` 别名匹配 `^[a-z0-9]+(?:-[a-z0-9]+)*$` 且最长 64 字符；版本标识匹配 `^[a-z0-9][a-z0-9._-]{0,79}$`（最长 80 字符）；`actions`/`artifacts` 每项为非空字符串且最长 200 字符；`selection_reason` 最长 300 字符；`entry.reason` 最长 200 字符；`applicability_criteria` 为非空字符串。输入文件必须是合法 UTF-8；非法编码报 `invalid UTF-8 input` 并返回退出码 2，不输出 Traceback。

### 事件记录（`record_type: "event"`）

必填字段：

| 字段 | 类型 / 取值 | 说明 |
| --- | --- | --- |
| `event_id` | 别名 | 事件唯一标识，重复导入按此去重 |
| `device`, `client`, `agent`, `role`, `project`, `task` | 别名 | 跨端关联维度 |
| `attempt` | 整数 ≥ 1 | 同一任务内的尝试序号 |
| `skill` | 短横线别名 | Skill 名称 |
| `skill_version` | 版本别名 | 本次观测到的 Skill 版本 |
| `time` | ISO 8601 带时区 | 事件时间；统一换算为 UTC 比较 |
| `trigger` | `auto` / `explicit` / `none` / `unknown` | 触发方式 |
| `auto_eligible` | 布尔 | 是否具备自动调用条件 |
| `manual_only` | 布尔 | 是否只允许点名手动调用 |
| `applicability` | `applicable` / `not_applicable` / `unknown` | 独立标注的适用性，不能由是否调用反推 |
| `applicability_criteria` | 非空字符串 | 适用性判据 |
| `discovery` | `found` / `not_found` / `not_installed` / `unknown` | 发现结果 |
| `load` | `loaded` / `not_loaded` / `failed` / `unknown` | 加载结果 |
| `execution` | `executed` / `read_only` / `not_executed` / `unknown` | 执行结果；只有 `executed` 算实际使用证据 |
| `observability` | `observable` / `unobservable` | 观测状态 |
| `failure_stage` | `none` / `discovery` / `selection` / `load` / `execution` / `acceptance` / `environment` | 失败阶段 |
| `rework_rounds`, `interventions` | 整数 ≥ 0 | 返工轮数、人工干预次数 |
| `elapsed_ms` | 数值 ≥ 0 | 耗时 |
| `tokens` | `{"input": 整数 ≥ 0, "output": 整数 ≥ 0}` | 输入与输出 Token |
| `acceptance` | `pass` / `fail` / `unknown` | 验收结果 |
| `actions`, `artifacts` | 字符串数组 | 关键动作、产物或回执引用（脱敏引用） |

可选字段：`parent_event`、`parent_task`（父子关联别名）、`skill_source`（来源别名）、`unobservable_reason`（未观测原因别名；`observability=unobservable` 时缺省规范化为 `unspecified`，可观测事件缺省为 `null`，显式提供则保留；规范化值参与时间线输出与去重）、`scope_changed`（布尔，默认 `false`；范围变更不计原任务失败）、`candidates`（候选 Skill 别名数组）、`selection_reason`（选择理由，最长 300 字符）。

### 入口状态记录（`record_type: "entry"`）

用于版本生效率：每个客户端入口一条检查记录。

| 字段 | 说明 |
| --- | --- |
| `entry_id` | 记录唯一标识，重复导入去重 |
| `device`, `client`, `role`, `skill` | 入口逻辑键 |
| `target_version` | 本次应生效版本 |
| `runtime_version` | 运行时版本；`effective` 与 `outdated` 必填 |
| `status` | `effective` / `offline` / `pending_reload` / `unobservable` / `outdated` |
| `time` | 检查时间（带时区） |
| `reason` | 可选原因文本 |

约束：`effective` 要求 `runtime_version == target_version`；`outdated` 要求 `runtime_version != target_version`。同一逻辑键按窗口与适用过滤后的最新 `time` 生效；同一时间同一逻辑键出现不同记录会报错。

### 改进闭环记录（`record_type: "improvement"`）

| 字段 | 说明 |
| --- | --- |
| `improvement_id` | 改进唯一标识 |
| `skill`, `version` | 可选 Skill 与版本别名 |
| `status` | `passed` / `failed` / `pending` / `not_applicable` |
| `pending_reason` | `pending` 必填：`low_frequency` / `not_rechecked` / `insufficient_window` / `deferred` |
| `recurrence_count` | 整数 ≥ 0，同因复发次数 |
| `observation_hours` | 数值 ≥ 0，观察小时数 |
| `time` | 复验时间（带时区） |

同一 `improvement_id` 多条记录时按窗口与适用过滤后的最新 `time` 取数；同一时间不同内容报冲突。`not_applicable` 不进入应跟踪分母。

## 归并、去重与时间线规则

- 事件按 `event_id` 去重：完全相同（规范化 JSON）计入 `duplicate_events`；同 id 内容不同报 `conflicting`。
- 去重后，同一 `(skill, task, attempt)` 出现不同 `event_id` 报 `duplicate attempt`。
- 同一 `(skill, task)` 跨尝试的 `applicability`、`applicability_criteria`、`auto_eligible`、`manual_only` 必须一致，否则报 `applicability` 冲突。
- 统计单位为 `(skill, task)` 任务单元，同一观察窗口内每个单元只计一次；不同技能可分别计入，`unique_tasks` 按任务去重。窗口归属按窗口内事件过滤后重建任务视图，多次尝试保留明细。
- 尝试排序以 `attempt` 序号优先，再按时间与 `event_id` 稳定排序；`missing_attempts` 列出 `1..max(attempt)` 中缺失的序号。
- 时间线模式：`auto_used`、`explicit_used`、`used`、`read_only`、`loaded_not_executed`、`not_used`、`unobservable`。`observability=unobservable` 或 `execution=unknown` 优先归为 `unobservable`。
- `observability=unobservable` 只允许与 `execution=unknown` 搭配；`observability=unobservable` 且 `execution` 为其他值（例如 `executed`）属于矛盾组合，在校验阶段拒绝并返回退出码 2。
- 任务级「首次验收」取最小 `attempt` 序号的 `acceptance`，不是最早时间戳。

## 过滤、窗口与记录统计

- 过滤值必须是对应字段的匿名别名（`version` 使用版本规则，`skill` 使用 Skill 别名规则）；非法过滤值抛出 `TraceError`，CLI 返回退出码 2。
- 窗口为闭区间，先按窗口和过滤条件筛选记录，再归并计算：入口状态按窗口内 `(device, client, role, skill)` 取最新 `time`，改进记录按窗口内 `improvement_id` 取最新 `time`。窗口外更晚的记录不会覆盖窗口内样本，窗口内无记录时该键无样本。
- 事件过滤支持全部筛选键；入口状态仅能关联 `device`、`client`、`role`、`skill`、`version` 与时间窗口，改进记录仅能关联 `skill`、`version` 与时间窗口。若过滤包含某个指标无法关联的维度，该指标不返回全局值，而是按空样本处理，并在 `version_effectiveness.not_applicable_filters` 或 `closure_recurrence.not_applicable_filters` 中列出不可关联的过滤键。
- `summary` 的 `records` 反映过滤与窗口后的数据集：`records_read`、`events`、`duplicate_events`、`entries`、`duplicate_entries`、`entries_latest`、`improvement_rows`、`improvements`、`duplicate_improvements` 都按当前范围统计；`validate` 始终按全量输入统计。

## 分类口径

`categories` 始终包含以下 9 个键：

| 类别 | 判定 |
| --- | --- |
| `correct_use` | 适用且至少一次尝试有 `executed` 证据 |
| `missed_selection` | 适用、可观测、未使用；原因为未选中或只读未执行 |
| `not_installed` | 适用、未使用，最新尝试 `discovery=not_installed` |
| `load_failure` | 适用、未使用，最新尝试 `load=failed` 或 `failure_stage=load` |
| `wrong_selection_not_executed` | 不适用、可观测、未执行，但曾自动/点名选择或已加载/只读 |
| `misuse` | 不适用、可观测，且实际 `executed` |
| `not_applicable_unused` | 不适用、可观测、未选择也未使用 |
| `unobservable` | 不可观测（含适用与不适用，另见 `unobservable_detail`） |
| `unknown_applicability` | 适用性未知（另见 `unknown_applicability_detail`） |

`missed_causes` 固定包含 `not_selected` 与 `read_only_not_executed`；`wrong_selection` 给出 `total`、`executed`、`not_executed`。`classify` 的 `breakdowns` 按 `device`、`role`、`project`、`client`、`skill`、`version` 分组，每组给出任务数与分类计数。

## 七项指标

比率为 `{status, numerator, denominator, value, display}`；`denominator == 0` 时 `status="no_sample"`、`value=null`、`display="无样本"`。每个指标同时输出伴随量，不能只看百分比；JSON 输出全部字段，中文文本摘要也打印全部伴随量（包括记录计数、逐任务明细与 `not_applicable_filters`）。

| 指标键 | 分子 / 分母 | 必须同时阅读的伴随量 |
| --- | --- | --- |
| `usage_coverage` 实际使用覆盖率 | 适用且实际使用 ÷（适用且使用 + 适用且确认未使用） | `applicable_total`、`unobserved`、`unobservable_reasons`、`unknown_applicability`、`decided_not_used` |
| `auto_hit_rate` 自动命中率 | 具备条件且自动选中并加载 ÷ 可判定的自动候选任务 | `auto_eligible_total`、`explicit_invoked`、`manual_only`、`excluded_explicit`、`excluded_unobservable` |
| `misuse_rate` 误用率 | 可判定不适用但实际使用 ÷ 可判定不适用 | `not_applicable_total`、`wrong_selection_not_executed`、`not_applicable_unused`、`unobservable_not_applicable` |
| `version_effectiveness` 版本生效率 | 最新入口状态为 `effective` ÷ 入口总数 | `reasons`：`offline`、`pending_reload`、`unobservable`、`outdated` 保留在分母并单列；`not_applicable_filters` 列出入口无法关联的过滤维度 |
| `first_pass_acceptance` 一次验收通过率 | 非 `scope_changed` 任务中最小 `attempt` 序号尝试的 `acceptance=pass` ÷ 非 `scope_changed` 且该尝试验收非 `unknown` | `failed`、`unknown`、`needs_rework`、`scope_changed` |
| `rework_and_cost` 返工与成本 | 非比率指标；按任务单元聚合 | `units`、`unique_tasks`、`attempts`、`retry_attempts`、`failed_attempts`、`totals`、`retry_totals`、`per_task_average`、`by_version`、`per_task` |
| `closure_recurrence` 闭环与复发 | `passed` ÷ 非 `not_applicable` 的改进数 | `failed`、`pending`、`pending_reasons`、`not_tracked`、`recurrence_total`、`observation_hours_total`、`recurrences`、`not_applicable_filters` |

口径说明：

- 适用但不可观测的任务计入 `usage_coverage.applicable_total` 与 `unobserved`，但不进入分母；适用性未知的任务单列，不进入任何比率的分子或分母。
- `misuse_rate` 的分母只包含可观测的不适用任务；不可观测的不适用任务单列 `unobservable_not_applicable`。
- 自动命中率中，点名调用与只允许手动的任务单列，不混入自动分母；不可观测的自动候选单列 `excluded_unobservable`。
- 版本生效率先按窗口与适用过滤筛选入口记录，再按入口逻辑键取最新检查；`offline`、`pending_reload`、`unobservable`、`outdated` 均保留在分母。过滤包含 `project` 或 `task` 时入口无法关联，指标为 `no_sample` 并在 `not_applicable_filters` 标注。
- 一次验收通过率按任务最小 `attempt` 序号的尝试的 `acceptance` 判定；`scope_changed=true` 的任务不计入分子、分母、`failed`、`unknown` 与 `needs_rework`，单独计入 `scope_changed` 伴随量。返工与成本中的 `failed_attempts` 也不计入 `scope_changed=true` 的尝试；原始成本汇总仍保留全部尝试，便于核对实际开销。
- 返工与成本同时给出总成本、重试尝试成本、每任务平均、按版本分组与逐任务明细；`retry_attempts` 为非首尝试的尝试数。
- 闭环与复发先按窗口与适用过滤筛选改进记录，再按 `improvement_id` 取最新；`pending_reason` 统计待跟进原因，`recurrences` 只列 `recurrence_count > 0` 的跟踪项，观察时间按跟踪项 `observation_hours` 汇总。过滤包含 `device`、`client`、`role`、`project` 或 `task` 时改进记录无法关联，指标为 `no_sample` 并在 `not_applicable_filters` 标注。
- 不可观测事件缺省 `unobservable_reason` 规范化为 `unspecified`，因此缺省记录与显式 `unspecified` 在时间线输出和重复事件判定中一致。

## 样例与独立复验

`tests/fixtures/skills_trace/example.jsonl` 是纯合成样例：4 个唯一事件（另含 1 条重复事件）、2 条入口状态、2 条改进记录。`validate` 应报告 `records_read=9`、`events=4`、`duplicate_events=1`、`entries=2`、`improvement_rows=2`、`improvements=2`、`task_skill_pairs=3`。`summary` 应报告实际使用覆盖率 `1/1`、版本生效率 `1/2`、闭环 `1/2`、返工与成本 `attempts=4`。

```bash
python -B -m unittest discover -s tests -p test_skills_trace.py
python -B scripts/gate.py --strict --jobs 2 --timings
python -I -B scripts/skill_contracts.py impact .
git diff --check
```

## 覆盖范围与剩余缺口

| 验收项 | 本切片已覆盖（离线） | 尚未覆盖 / 最小复验动作 |
| --- | --- | --- |
| TRACE-01 还原一次完整使用 | 来源/版本/候选/选择理由/加载/执行/验收/失败阶段/返工/结果时间线；区分自动、点名、只读与真正使用 | 需真实客户端事件导出与终端产物独立比对；当前仅有合成样例 |
| TRACE-02 跨端去重与断网补报 | `event_id` 去重、冲突检测、跨端/乱序/重试合并、尝试明细、缺失段与设备列表 | 需真实断网补报与跨设备时间偏差回放；`parent_event` 只记录不推断因果 |
| TRACE-03 覆盖率与误用率 | 9 类分类、误选后未执行单列、未观测原因、适用性未知单列、六维下钻与时间窗口、零分母无样本 | 真实客户端独立适用性标注与现场样本尚未接入 |
| TRACE-04 收益与代价 | 一次通过率、返工/干预/耗时/Token、首尝试与重试成本、按版本分组、逐任务明细 | 未拆分首次加载、常驻上下文与按需读取；未采集设备资源；真实新旧版本对照需后续客户端字段与样本 |
| TRACE-05 观测可控且不影响工作 | 纯离线标准库脚本、无网络与写用户目录、未观测原因与缺失尝试显式展示、重复补报可去重 | 采集关闭策略、汇总端不可达时的本地降级与上报延迟字段不在本切片；需客户端采集器与上报端实现及现场演练 |

本切片是离线内核与 CLI，不代表真实使用端已生效或实际收益已复验。
