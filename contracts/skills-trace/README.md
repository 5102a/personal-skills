# 脱敏回执协议与 PMO 只读成效分表契约（schema 1）

本目录是 [C 分区](../../docs/control-partition.md)共享契约面，约束 `scripts/skills_trace.py` 的离线回执输入与只读成效输出。脚本仍是唯一执行实现；本目录固定字段、口径与退出码，供跨切片与下游回归对齐。

- [`trace.v1.schema.json`](trace.v1.schema.json)：输入契约。信封与 `record_type: "receipt"` 记录的字段、类型与脱敏约束。
- [`receipt-report.v1.schema.json`](receipt-report.v1.schema.json)：`receipts --json` 输出契约。

`event`、`entry`、`improvement` 三类记录的字段集、校验、指标与退出码保持不变；回执是新增记录类型，不改变既有分母。

## 1. 回执记录

回执按逻辑键 `(task, round)` 唯一，描述一次脱敏后的「候选 → 选中 → 读版本 → 执行 → 验收」串联。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `receipt_id` | 别名 | 回执标识；同一 id 不得出现在两个逻辑键上 |
| `task`, `round` | 别名 / 整数 ≥ 1 | 逻辑键；同键内容不同即冲突 |
| `device`, `client`, `role`, `project`, `skill` | 别名 | 关联维度；`skill` 用 Skill 别名规则 |
| `time` | ISO 8601 带时区 | 统一换算 UTC 比较 |
| `candidates` | Skill 别名数组 | 候选集，可为空 |
| `selected` | Skill 别名或缺省 | 选中项；缺省即漏选 |
| `read_version`, `read_directory_sha256` | 版本 / 64 位小写 sha256 | 实际读取到的版本与目录指纹 |
| `delivered_version`, `verified_version`, `delivered_directory_sha256` | 版本 / sha256 | 交付与校验基准 |
| `execution` | `executed` / `read_only` / `not_executed` / `unknown` | 执行结果 |
| `acceptance` | `pass` / `fail` / `unknown` | 验收结果 |
| `readonly` | 布尔 | 是否只读任务 |
| `readonly_kind` | `pmo` / `other` | 只读任务必填；非只读禁止出现 |
| `artifact_approved` | 布尔 | 只读任务必填；非只读禁止出现 |
| `write_actions`, `unauthorized_writes` | 整数 ≥ 0 | 写入次数与越权写入次数 |
| `actions`, `artifacts` | 脱敏字符串数组（≤ 200 字符） | 关键动作与产物引用 |
| `parent_receipt` | 别名 | 父子关联，仅记录不推断因果 |

未知字段、缺少必填字段、非匿名别名、缺少时区、非法枚举、非法数值或布尔类型一律拒绝（退出码 2）。

## 2. 去重与冲突

- 同 `(task, round)` 且规范化 JSON 完全相同的重复行计入 `receipts.duplicates`，**不进入任何成效计数**；重复计数只影响 `receipts.read`。
- 同 `(task, round)` 内容不同、或同一 `receipt_id` 出现在两个逻辑键上，报 `conflicting duplicate` 并以退出码 2 结束。
- 排序固定为 `(task, round, time, receipt_id)`，输出与输入顺序无关。

## 3. 脱敏红线

回执自由文本（`actions`、`artifacts`）命中下列任一模式即在校验阶段拒绝，报告 `sensitive content rejected (<规则>)`，退出码 2。因此成功报告的 `integrity.sensitive_leak_count` 恒为 0，泄漏永不进入成效。

扫描前对自由文本做有界百分号解码（至多 2 轮），并对原文及每一轮解码后的文本（含 NFKC 归一化前后）检查控制与格式字符：含 `\r`/`\n`、C0/C1 控制字符、ANSI 序列或**任意** Unicode `Cf` 格式字符（如 `\u200b`/`\ufeff`/`\u00ad`/`\u0600`/`\u06dd`/`\u110bd`/`\ue0001`，完整覆盖 Unicode 15.0 的 170 个 `Cf`）直接以 `control_sequence` 拒绝，原文、一次及二次百分号编码均拦截；内部 TAB（`\u0009`）为例外，不拒绝合法文本。此步骤不凭编码前的剥离结果放行，也不改写原输出。规则匹配本身在 NFKC 归一化（含全角斜杠/反斜杠）并统一斜杠后的解码文本上进行，仅用于判定。

| 规则 | 覆盖 |
| --- | --- |
| `raw_reference`（先判） | `http://` / `https://` / `ssh://` / `ftp://` / `ws://` / `wss://` / `git://` / `file://`（大小写不敏感）、邮箱，以及大小写不敏感、以边界分隔的 `raw_transcript` / `full_raw_transcript` / `raw_prompt` / `my_transcript` / `conversation_log` / `session_transcript` 等原文标记 |
| `credential` | 私钥块、`sk-` / `sk-proj-` / `github_pat_` / `gh[pousr]_` / `glpat-` / `xox[abprs]-` / `AIza` / `AKIA` / `ASIA` 等 Key 与 PAT、`bearer`，以及 `client_secret=` / `my_api_key=` / `user_password=` 等含凭据词拼接形式（安全关键词独立边界匹配，线性时间无嵌套量词，`"secretarial-note"` 不误杀） |
| `personal_path` | `/users/`、`/home/`、`/root/`、`/private/`、`/var/folders/`、`/etc/hosts`、`/tmp/`、`$HOME/`、`${HOME}/`、`%USERPROFILE%\`、`~/`、`~user/`、UNC `\\server\share`（尾反斜杠可省略），以及带严格前边界的 Windows 盘符（含大小写与正/反斜杠、百分号编码变体）：`path:C:\work\demo`、`path:C:/work/demo`、`path:c:/work/demo`、`path:c:%2Fwork%2Fdemo`、`path:C:\Users\demo`、`c:/work/demo` 均拦截；`key:/value`、`note:foo:/bar`、`drive:d:/tmp` 不误杀 |

规则按 `raw_reference` → `credential` → `personal_path` 顺序先命中先定，因此 URL 不会被盘符规则抢先归类。标识符字段本身已由别名/版本/sha256 正则约束，不接受路径或原文。

## 4. 只读成效分表

`readonly_outcomes` 与既有 `executed` 口径**完全独立**：原 `usage_coverage` 等七项指标的分母、分子、分类与伴随量不因回执改变。

- 分母：`readonly=true` 的唯一回执数（`tasks` 与 `denominator` 同值）。
- 分子（`readonly_effective`）必须同时满足：
  1. **选中所属**：`selected == skill`（选中项必须等于该回执的 `skill`），且 `acceptance != "fail"`。
  2. **同版已读**：`read_version` 非空，且与提供的 `delivered_version`、`verified_version` 全部精确相等；`read_directory_sha256` 与 `delivered_directory_sha256` 同时存在时必须相等，仅一方存在时判 `unknown`。
  3. **产物核准**：`artifact_approved=true`。
  4. **无写入**：`write_actions=0` 且 `unauthorized_writes=0`。
- 判定顺序与分列（互斥，先命中先定）：

| 结局 | 判定 |
| --- | --- |
| `unauthorized_write` | `unauthorized_writes > 0` |
| `misused` | `execution=executed` 或 `write_actions > 0` |
| `missed` | 未选中、`selected != skill`，或 `execution=not_executed` |
| `unknown` | `execution=unknown`，或缺 `read_version`，或无任何基准版本，或目录指纹只给一侧 |
| `version_mismatch` | 有基准版本但读取版本或目录指纹不匹配 |
| `not_approved` | 同版已读但 `artifact_approved=false`，或 `acceptance=fail` |
| `readonly_effective` | 以上均未命中 |

- 透明分列：`missed`、`unknown`、`misused` 同时以独立键给出，`outcomes` 给出全部七类计数。
- PMO 分表：`pmo` 与 `other` 子表结构与总表一致，各自独立计分子分母。
- **越权零容忍**：任一回执 `unauthorized_writes > 0` 即 `readonly_outcomes.passed=false`、`integrity.passed=false`，该回执只计入 `unauthorized_write`，绝不混入 `readonly_effective`；`receipts` 子命令以退出码 1 结束。`readonly=false` 的回执不进入只读分表，其 `write_actions`/`unauthorized_writes` 仍参与 `integrity.unauthorized_write_count` 与 `passed` 判定（越权同样触发退出码 1），但禁止携带 `readonly_kind` 与 `artifact_approved`。

## 5. CLI

```bash
python -B scripts/skills_trace.py receipts <files...> [--json]
python -B scripts/skills_trace.py receipts <files...> --skill skill-demo --task task-001 \
  --window-start 2026-12-20T10:00:00Z --window-end 2026-12-20T10:10:00Z --json
```

- 过滤参数与 `summary` 相同（`--skill --device --client --role --project --version --task --window-start --window-end`）；`--version` 匹配 `read_version`、`delivered_version`、`verified_version` 任一。
- `summary` 额外输出顶层 `readonly_outcomes`（同口径，不改变既有指标）；`summary` 文本输出中，原有各旧行及其相对顺序不变，新增的 `只读成效:` 行位于分类行之后、`per_task=` 逐任务明细之前（无回执时亦输出该行）。
- `validate` 仅在 `--json` 输出中额外给出 `receipts` 与 `duplicate_receipts` 计数，人类可读 `valid:` 行保持原格式不变。
- `receipts --json` 的 `filters` 仅含合法过滤键 `skill`、`device`、`client`、`role`、`project`、`version`、`task`，每键为字符串数组；其他键在校验阶段即以退出码 2 拒绝，Schema 以 `additionalProperties: false` 收紧同一边界。
- 退出码：`0` 成功；`1` `receipts` 检出任一越权写入；`2` 输入、校验、过滤或命令行错误（错误写入标准错误，前缀 `error:`）。

## 6. 向后兼容

- 既有四种子命令、字段、过滤、窗口、指标、分类、文本摘要与退出码不变（文本差异仅限 §5 所述的 `只读成效:` 插入行）；`tests/test_skills_trace.py` 全量用例保持绿灯。
- 字段级校验报错保留记录来源位置（如 `file.json:3: receipt ...`、`file.json.receipts[2]: ...`）；`receipt_id` 等 ID 在通过类型与长度校验前只以简短来源标签（如 `record[0]`）定位，不把超长原文拼入报错。
- 回执为可选记录类型：无回执输入时 `receipts` 报 `no_sample`，`summary` 的 `readonly_outcomes` 为零样本，既有指标与 `records_read` 不变（回执存在时才计入 `records_read`）。
- 信封新增 `receipts` 数组；单记录字典新增 `receipt_id` 识别。信封槽位与记录内 `record_type` 不一致时报错指明槽位与实际类型；JSON 解析对重复键与非有限数（`NaN`/`Infinity`）fail-closed 退 2；可选字段显式 `null` 与 Schema 一致按非法类型拒绝；纯空白 `actions`/`artifacts` 项按 Schema `\S` 约束拒绝；深嵌套 JSON 的 `RecursionError` 统一转为带文件/行号的简短 `error:` 退 2，不输出 Traceback。

## 7. 下游 G41 对接要点

仓级回归（`tests/**` 属 G 分区）应固定：同键重复回执的计数与结局不变；冲突回执与泄漏文本以退出码 2 拒绝；既有 `executed` 分母与分类在加入回执后逐字段不变；PMO/其他分表分子只统计同版已读、产物核准且零写入；单次越权写入即 `passed=false` 且 `receipts` 退出码为 1。
