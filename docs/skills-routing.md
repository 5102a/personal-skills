# Skill 选路快照、盲评与遗漏定位

本页说明离线切片的规则口径、命令用法、退出码、数据形状与诚实边界，对应 `scripts/skills_routing.py` 与 `tests/test_skills_routing.py`。工具只使用 Python 标准库，不访问网络，不读取或修改真实客户端安装，不执行任何 Skill 内容；所有示例数据均为合成数据。

## 规则口径

### 1. 固定题包快照（snapshot）

- 从 `skills/<category>/<skill>/SKILL.md` 读取 `name`、`description` 与 `disable-model-invocation`（`true` 视为 `explicit_only`），目录名必须与 `name` 一致。
- 从 `docs/skill-evals.md` 读取每个 Skill 的正例、近邻反例、边界例；缺少题目或解析为空时按输入错误处理。
- 快照 manifest 固定包含九个字段：`schema`、`source`、`cases_sha256`、`catalog_sha256`、`fingerprint`、`total`、`skill_count`、`distribution`、`skills`。输出与 `--out` 写入前对 manifest 的字符串值统一脱敏（例如含敏感标记的题包文件名与技能名替换为 `[REDACTED]`），为保持固定 schema 不追加 `redaction` 字段。若脱敏后 `skills` 出现重复（两个不同技能名折叠为同一 `[REDACTED]`），在写出前 fail-closed：退出码 2、结构化输入错误、零写出，不生成无法被自身 `--check` 校验的 manifest。
- `fingerprint` 覆盖全部 Skill 元数据以及全部题目的 `id`、`skill`、`kind`、`request`、`criteria`，按排序紧凑 JSON 计算 SHA-256；`cases_sha256` 覆盖题包经 LF 换行归一后的字节（`\r\n`/`\r` 统一为 `\n`，仓库通过 `.gitattributes` 固定 `docs/skill-evals.md` 以 LF 检出），`catalog_sha256` 覆盖 Skill 元数据。在正常 Git 检出（LF）下，`scripts/skill_eval.py` 对题包原始字节计算的 `cases_sha256` 与本脚本归一哈希一致；非 Git 的 CRLF 副本上 `scripts/skill_eval.py` 仍按原始字节校验，可能与归一哈希分歧。
- 默认 `--min-cases 63`：生成快照与 `status` 在当前仓库题包少于 63 题时 fail-closed（退出码 1，`failures` 包含 `count_below_min`）；`--check` 模式以固定清单为准，不使用 `--min-cases` 门槛（该行为由测试钉住），题包完全无法解析时仍按输入错误退出 2。
- `--check <manifest>` 逐字段比较当前题包与固定清单（`schema` 固定校验为 1，比较 `source`、`fingerprint`、`cases_sha256`、`catalog_sha256`、`total`、`distribution`、`skill_count`、`skills`）；任何题包、目录描述、`source`、题数或分布漂移都返回退出码 1，并在 `reasons` 中以字段名加状态给出差异（如 `source changed`、`distribution changed`，不内联 pinned/current 原值），题数减少时额外给出 `count_decreased`（含整数计数）。比较报告中的 `pinned`、`current` 经统一脱敏，`reasons` 不含原始值；比较模式不写文件。
- `--out <path>` 采用同目录临时文件加原子替换；输入校验失败时不会写出目标文件。生成快照时标准输出与 `--out` 字节一致；含敏感标记的 `source`/`skills` 在输出和写入中均为 `[REDACTED]`，`--check` 对当前与固定清单应用相同规则。

### 2. 结构化盲评记录（score）

盲评记录必须是显式 JSON，包含：

- `schema: 1`、`snapshot_fingerprint`（必须为 64 位 SHA-256 十六进制）、`blind`（布尔值）、`model`、`client_version`。
- `candidate_skills`：必须覆盖题包内全部 Skill，不允许重复或未知名称。
- 可选 `conclusion` 与 `boundary_rules`；每题记录包含 `question_id`、`kind`、`target`、`choice`、可选 `rule` 与 `note`。

判定规则全部整数化且 fail-closed：

| 维度 | 规则 |
| --- | --- |
| 正例 | 非显式技能期望 `choice == target`；显式技能（`disable-model-invocation: true`）期望 `choice == null`。命中率按 `hits * 100 >= 95 * total` 判定。 |
| 近邻反例 | 期望不选中目标技能；误触发率按 `false_triggers * 100 <= 2 * total` 判定。 |
| 边界例 | 每题必须引用非空书面规则 `boundary_rules[rule].written`；规则声明的 `decision`（`target` / `none` / `other`，可附带 `expected_skill`）必须与记录选择一致。 |
| 盲评与完整性 | `blind=false`、缺少任一题记录、指纹不一致、显式技能被自动选中均判定失败。 |
| 报告 | 输出 `ok`、`failures`、`conclusion`（`pass` / `fail`）、`thresholds`、`summary` 与逐题 `details`；`--out` 在记录校验通过后写出报告。 |

`positive_min_rate` 为 `0.95`，`neighbor_max_false_trigger_rate` 为 `0.02`。记录格式不合法（重复题目、未知选择、未知字段、缺失候选技能、损坏 JSON 等）返回退出码 2，且不写出报告文件。

### 3. LOOP-01 遗漏定位（locate）

`locate` 接收合成故障注入样本，每项包含 `id`、可选 `title`/`repro`、`observations` 与 `evidence` 列表。`observations` 仅允许以下字段：`assigned`、`expected_version`、`loaded_version`、`expected_skill`、`selected_skill`、`candidate_skills`、`body_has_required_step`、`missing_steps`、`external_tool_available`、`external_tool`、`execution_failed`、`execution_detail`。

- 六类固定分类与优先级：**分发** → **加载** → **选用** → **环境** → **内容** → **执行**。
- 仅当对应证据明确时归类：分发看 `assigned=false` 或目标技能不在候选集；加载看已分发但未加载/版本过期；选用看选择与目标不一致且目标在候选集；环境看外部工具不可用；内容看正文缺必要步骤或 `body_has_required_step=false`；执行看执行失败且其余环节无缺口。
- 证据为空、观测互相冲突（`body_has_required_step=true` 同时给出非空 `missing_steps`）、或没有任何决定性观测时标为 `unknown`，`confidence` 为 `unknown`，不生成根因键，不合并到跟踪项，也不建议改正文。
- 每个结果给出 `basis`、`confidence_boundaries`、`repro`、`root_cause_key`、`suggest_body_revision` 与 `recommendation`。唯一根因置信度为 `high`；同时出现多个候选根因时按优先级取主因，置信度为 `medium`，并记录 `competing_categories` 与需隔离复验的边界。
- 只有主要分类为**内容**时 `suggest_body_revision=true`；其他类别明确不建议先改正文。
- 根因相同的样本按 `root_cause_key` 合并为一个 `tracking_items` 条目，记录 `sample_ids`、`occurrences`；`summary.merged_duplicates` 为已归类样本数减去跟踪项数。
- 样本 ID 重复、未知观测字段、类型错误等输入问题返回退出码 2，且不写报告。

### 4. 近邻误触发回归台账（regress）

- 输入记录文件包含 `schema: 1` 与 `cases` 数组；每项必填 `skill`、`triggered_skill`、`request`、`source`（`real` 或 `synthetic`），可选 `note`。两个技能名都必须在当前题包中。
- 去重键为 `sha256(排序紧凑 JSON {skill, triggered_skill, request})`，条目 ID 为 `fr-` 加键前 16 位。
- 新增条目固定为 `kind: "neighbor"`，附带 `linked_questions`（当前题包中该 Skill 的近邻反例题号）、`snapshot_fingerprint` 与 `source`；默认按 `key` 排序。`request` 与 `note` 写入前脱敏，其替换次数计入报告 `redaction.fields`。
- 重复登记幂等：已有键只计入 `duplicates`，不重写台账文件；只有新增条目或首次创建台账时才原子写入。校验失败时台账保持原字节不变。
- 当前台账损坏时按输入错误退出 2，不覆盖原文件。

### 5. 脱敏与未知边界

- 输出和台账写入前统一脱敏：`SECRET_...` / `TOKEN_...` 形态标记、私钥头与邮箱形态文本替换为 `[REDACTED]`。`snapshot` 输出的 manifest（含 `--out`）、`--check` 报告的 `pinned`/`current`、`status` 输出、`score`/`locate`/`regress` 报告与台账均应用同一脱敏规则；`--check` 的 `reasons` 只输出字段名与状态，不内联原值。
- 报告类输出记录 `redaction.fields`：`score`/`locate`/`check`/`status` 统计报告或清单中的实际替换次数；`regress` 额外保留新登记条目 `request`/`note` 的 `redact_text` 替换计数，并与台账及报告的剩余替换次数合并，避免对已脱敏内容重复统计为 0。快照 manifest 因固定九字段不追加该字段。
- 去重键在脱敏前由原始请求文本计算，避免不同敏感值冲突；台账保存脱敏后的请求与备注。敏感标记在 manifest 的 `source`/`skills` 中折叠为 `[REDACTED]`：两个不同敏感标记名在 `source` 字段比较时可能无法区分（原始内容仍由 `fingerprint`、`cases_sha256`、`catalog_sha256` 覆盖，非敏感 `source` 漂移由 `source changed` 检出）；若 `skills` 脱敏后折叠为重复值，`build_manifest` 在写出前 fail-closed（退出 2），不生成不可自校验的 manifest。该边界与 `source` 折叠不可区分一并作为脱敏残余披露。
- 不存在的观测、未提供的证据、未安装的真实工具与未实测的客户端行为保持未知，不推断。

## 命令行用法

```bash
# 生成题包快照并写出固定清单
python -B scripts/skills_routing.py snapshot --out snapshot.json --json
python -B scripts/skills_routing.py snapshot --out snapshot.json

# 与固定清单比较（漂移返回 1；以固定清单为准，忽略 --min-cases）
python -B scripts/skills_routing.py snapshot --check snapshot.json --json

# 评分结构化盲评记录（未达标返回 1，格式非法返回 2）
python -B scripts/skills_routing.py score --record blind-record.json --out score-report.json --json

# 对合成故障样本做 LOOP-01 分类与跟踪项合并
python -B scripts/skills_routing.py locate --input fault-samples.json --out locate-report.json --json

# 登记近邻误触发回归案例（幂等）
python -B scripts/skills_routing.py regress --ledger regression-ledger.json \
  --records new-false-triggers.json --json

# 查看快照与台账状态
python -B scripts/skills_routing.py status --ledger regression-ledger.json --json
```

`--cases` 与 `--catalog` 可覆盖默认题包 `docs/skill-evals.md` 与当前仓库根目录，便于在合成夹具上测试。`snapshot --check` 以固定清单为准并忽略 `--min-cases`；该参数仅用于生成快照与 `status`。所有子命令支持 `--json`（可置于子命令前或后）；输出始终为 UTF-8 字节，不依赖控制台代码页。

## 退出码

| 退出码 | 含义 | 输出形态 |
| --- | --- | --- |
| `0` | 成功：快照一致、盲评达标、定位完成或台账登记完成 | JSON 或人类可读文本 |
| `1` | 业务判定未通过：题数不足、快照漂移、盲评未达标/缺记录/未盲评、指纹不匹配等 | JSON 报告中 `ok: false` 与 `failures` 或 `reasons`；`--out` 仍写出有效报告 |
| `2` | 输入或用法错误：参数错误、未知子命令、文件缺失、JSON 损坏、字段/类型非法、台账损坏、未知技能、脱敏后技能名折叠冲突等 | 标准错误以 `error: ` 开头；`--json` 时为 `error: {"code":"input_error","message":"..."}`，且不写出输出文件 |

## 数据形状

### 快照 manifest

```json
{
  "schema": 1,
  "source": "skill-evals.md",
  "cases_sha256": "<64 hex>",
  "catalog_sha256": "<64 hex>",
  "fingerprint": "<64 hex>",
  "total": 63,
  "skill_count": 21,
  "distribution": {"positive": 21, "neighbor": 21, "boundary": 21},
  "skills": ["..."]
}
```

manifest 的字符串值在输出前脱敏（`source`/`skills` 中命中敏感标记的片段变为 `[REDACTED]`）；若脱敏后 `skills` 出现重复，`snapshot` 在写出前以退出码 2 拒绝。`--check` 报告的 `reasons` 为字段名加状态（如 `source changed`、`distribution changed`），不内联原值；`pinned`/`current` 中的敏感值仍按统一规则脱敏。

### 盲评记录（节选）

```json
{
  "schema": 1,
  "snapshot_fingerprint": "<64 hex>",
  "blind": true,
  "model": "synthetic-model",
  "client_version": "synthetic-client-1.0",
  "conclusion": "synthetic blind review recorded",
  "candidate_skills": ["alpha", "beta"],
  "boundary_rules": {
    "rule-alpha": {"written": "边界时选择 alpha", "decision": "target"}
  },
  "records": [
    {"question_id": 1, "kind": "positive", "target": "alpha", "choice": "alpha"}
  ]
}
```

### LOOP-01 故障样本（节选）

```json
{
  "schema": 1,
  "samples": [
    {
      "id": "s-content",
      "observations": {
        "assigned": true,
        "expected_skill": "alpha",
        "selected_skill": "alpha",
        "candidate_skills": ["alpha"],
        "expected_version": "v2",
        "loaded_version": "v2",
        "body_has_required_step": false,
        "missing_steps": ["verify-rollback"]
      },
      "evidence": ["synthetic observation capture"],
      "repro": "synthetic body gap replay"
    }
  ]
}
```

定位报告包含 `results`、`tracking_items`、`unknown_samples`、`summary`（`total`、`unknown`、`tracking_items`、`merged_duplicates`、`body_revision_suggested`、`by_category`）与 `redaction`。

### 回归台账（节选）

```json
{
  "schema": 1,
  "entries": [
    {
      "id": "fr-<16 hex>",
      "key": "<64 hex>",
      "skill": "alpha",
      "triggered_skill": "alpha",
      "request": "synthetic false trigger request",
      "kind": "neighbor",
      "source": "real",
      "linked_questions": [2],
      "snapshot_fingerprint": "<64 hex>",
      "note": "synthetic regression seed"
    }
  ]
}
```

`status --json` 输出 `snapshot`（`total`、`skill_count`、`distribution`、`fingerprint`、`source`）、`thresholds`、`ledger`（`exists`、`total`）与 `redaction`（`fields`）；含敏感标记的 `source` 同样脱敏。

## 测试与红绿证据

实现前先写 `tests/test_skills_routing.py`，直接运行单文件测试得到红证据：

```text
$ python -B -m unittest discover -s tests -p 'test_skills_routing.py'
ModuleNotFoundError: No module named 'skills_routing'
Ran 1 test ... FAILED (errors=1)
EXIT=1
```

实现 `scripts/skills_routing.py` 后同一命令转绿：

```text
$ python -B -m unittest discover -s tests -p 'test_skills_routing.py'
Ran 30 tests in ...s
OK
EXIT=0
```

测试覆盖（共 30 个）：真实 63 题快照与分布、合成夹具确定性、固定清单漂移与题数减少 fail-closed、非 UTF-8 `SKILL.md` 结构化输入错误（退出 2、无 traceback、零写出）、敏感题包文件名/技能名在 `snapshot` 输出与 `--out`/`--check`/`status` 中的统一脱敏、脱敏后两个敏感技能名折叠冲突在写出前退出 2 且零写出、含敏感 `source` 的 `--check` 的 reasons 仅输出可区分的字段名与状态且不泄漏原标记、`source` 漂移比较、`--check` 忽略 `--min-cases` 的钉住行为、输入错误零写出、真实题包全对记录通过、正例/近邻阈值整数边界、未盲评与缺记录、边界书面规则一致性与缺失、显式调用技能不得自动选中、非法记录退出 2、六类故障分类与置信边界、证据不足/冲突为未知、同根因合并跟踪项、脱敏、输入错误零写出、假触发登记幂等与题包关联、`regress` 脱敏计数字段、台账校验失败不改文件、状态汇总、结构化错误与 GBK 环境下的 UTF-8 输出、LF/CRLF 题包字节的 `cases_sha256` 稳定性与 `--check` 不漂移、`.gitattributes` 固定 `docs/skill-evals.md` 为 LF 且正常检出下原始字节哈希与归一哈希一致。

## 诚实缺口与未闭环项

- 本切片是**离线、合成数据**的规则与脚本实现，未接入真实客户端盲测、真实跨模型或跨项目任务调度。
- 旧 KR1.2 的真实任务盲测集与现场命中率量化门槛**未在本切片内达成或验证**；本工具只能对提供的结构化记录做 fail-closed 判定，不能替代真实盲评数据。
- 本轮仅修复第 2 轮复核的 2 项 Minor（脱敏后技能名折叠冲突 fail-closed、`--check` reasons 不内联原值），连同第 1 轮 6 项 Minor 已闭环；验证仍限于合成夹具，仍然没有真实客户端、真实跨模型或跨项目任务数据。`--min-cases` 在 `--check` 模式下被忽略是明确选择的口径，而非隐式行为。
- 脱敏为模式匹配（`SECRET_...`/`TOKEN_...` 标记、私钥头、邮箱形态），不覆盖其他凭据形态；两个不同敏感 `source` 名折叠为 `[REDACTED]` 后仍不可区分（已披露，指纹与哈希字段覆盖原始内容）。
- LOOP-01 仅覆盖合成故障注入的分类、置信边界与根因合并逻辑，不包含真实会话观测采集器；真实工具不可用、缓存刷新冲突等边界仍需现场复验。
- 阈值（正例 ≥95%、近邻反例 ≤2%）与边界题书面规则需要在获得真实盲评记录后持续校准；当前测试证明的是门禁与退出码行为，不等于真实路由质量已达标。
