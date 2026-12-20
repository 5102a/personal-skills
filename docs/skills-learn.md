# 体验采集、分流与准入（离线切片）

`scripts/skills_learn.py` 是 KR1.1 的离线合成样例实现：读取显式 manifest 与合成记录，完成体验抽取、去重合并、通用/项目专属分流、待移交、五项准入判定、导出与敏感标记扫描。它不扫描真实会话目录、不访问网络、不读取客户端安装目录，也不安装任何 Skill。

## 运行环境与范围

- 只需要 Python 3.12 与本仓库脚本；复用 `skills/meta/custom-skill-creator/scripts/validate_skill.py` 的 frontmatter/名称校验和 `skills/meta/skill-evaluator/scripts/evidence.py` 的 `skill_version`。
- 所有输入来自显式 `--input`、`--store`、`--out`、`--dir`、`--markers-file`；测试数据全部位于 `tests/fixtures/skills_learn/`，为合成样例。
- 未接真实客户端、真实 Agent 会话或跨设备同步；不修改 `skills/**`、`.harness/`、CI 或门禁脚本。

## 命令与退出码

```bash
python -B scripts/skills_learn.py ingest --store STORE --input MANIFEST --json
python -B scripts/skills_learn.py route --store STORE [--project-write PROJECT ...] --json
python -B scripts/skills_learn.py admit --store STORE --json
python -B scripts/skills_learn.py status --store STORE --json
python -B scripts/skills_learn.py export --store STORE --out OUT --markers-file MARKERS --json
python -B scripts/skills_learn.py scan --dir DIR --markers-file MARKERS --json
```

退出码：

- `0`：全部完成且没有拒绝、待补证或待移交项。
- `1`：部分完成或存在拒绝、未准入、待移交；`export` 命中敏感标记时为 `failed` 且不写盘。
- `2`：输入校验错误（JSON、schema、未知字段、路径逃逸、非法项目别名、缺少或损坏的 store、用法错误）。`--json` 时输出 `{"schema":1,"ok":false,"error":{"code":2,"message":"..."}}`，标准错误以 `error:` 开头，且不写 state。

`--authorize SOURCE_ID` 可重复使用，只补足 manifest 中未写 `authorized` 的来源；显式 `authorized: false` 的来源始终跳过并计数。`--json` 输出稳定排序的 JSON；非 JSON 模式输出人读摘要。

## 输入 manifest

顶层字段为 `schema`、可选 `sensitive_markers`（字符串列表）、`sources`。每个来源包含：

- `id`、`kind`（`agent_session` / `existing_skill` / `retrospective` / `one_time_instruction`）、`authorized`；
- `agent_session` / `retrospective`：`file` 指向 manifest 目录内的 JSON，内容为 `{excerpt_id, records}`；路径解析后必须仍位于 manifest 所在目录内。
- `existing_skill`：`skill_dir` 指向 manifest 目录内的 Skill 目录（含 `SKILL.md`），`experience` 内联提供记录；要求名称合法、非草稿、frontmatter 名称与目录名一致，并记录 64 位 `skill_version` 指纹。
- 记录字段：`problem`、`use_when`、`avoid_when`、`steps`、`expected_result`、`verification{method,sample,authorized}`、可选 `scope`（`general` / `project_specific` / `mixed`）、`project`、`project_specific`、`occurrences`、`attachments`、`failure_counterexample`、`success_condition`、`evidence_conflict`、`one_time_instruction`、`temporary_authorization`。未知字段会被拒绝。

## 规则与数据形状

### SRC-01 抽取、来源与幂等去重

- 以规范化 `problem`、`steps`、`expected_result` 生成确定性候选 ID：`exp-` + SHA-256 前 16 位。
- 候选保留 `sources`（`source_id`、`kind`、`ref`、`excerpt_id`、`agent`、既有技能名与指纹），并累计 `occurrence_count`。
- 同一体验再次导入只追加未出现过的来源；无新增来源时不改变 `state.json` 字节。未授权来源不打开文件、不进入 state。
- `sources_skipped_unauthorized`、`ingested_new`、`merged_duplicates`、`rejected` 均出现在 `counts`。

### SRC-02 通用/专用分离与移交

- `route` 依据 `classification` 写入 `route`：`general` → `shared`；`project_specific` → `project:<name>`；`mixed` 的主体进入 `shared`，项目专属参数拆为派生候选（`derived_from`、`references`、`origin_project`、`project_data`）。
- 未授予对应 `--project-write` 时，派生候选保持 `pending_handoff`，`route.destination="handoff"`，原因含 `missing_project_write_permission`，准入在 `route` 步阻塞。
- 同一通用体验从项目 A 迁移到项目 B 时，来源合并到同一通用候选，项目 B 专属部分生成引用该通用候选的派生候选；共享正文只保留通用方法。
- 共享正文与派生候选建立双向可见引用：通用导出含 `referenced_by`，项目派生导出含 `references`。

### SRC-03 可追溯拒绝与待补证

- `one_time_instruction`、`temporary_authorization`、非法既有 Skill、路径越界、schema 错误、敏感标记泄漏阻止项均在 `rejected` 中记录 `candidate_id`、`stage`、`reasons`、`blocked_step`，不阻塞其他候选。
- 出现次数不决定入库：仅作为参考字段。
- `evidence_conflict` 判定 `contradictory_evidence` 并进入 `pending_evidence`；缺少任一准入项同理；失败后修正流程若缺 `success_condition` 记 `missing_success_condition`。

### SRC-04 隐私、脱敏与扫描

- ingest 时先把 `sensitive_markers` 中的字面值替换为 `[REDACTED]`，state 只保存标记摘要与公开来源字段，不保留未授权来源、一次性指令或临时授权原文。
- `route` 检查共享正文是否含来源项目名或项目专属参数叶子值；命中则把候选移入拒绝并清理其派生项。
- `export` 必须提供 `--markers-file`（JSON 字符串列表、或含 `sensitive_markers`/`schema` 的 manifest）。写出前对全部输出内容二次扫描：命中标记或共享正文中的项目名/专属参数时返回 `failed`、`clean=false` 且不写任何文件。结果含 `marker_scan{clean,markers_checked,scanned_files,matches}`。
- 输出布局：`shared/*.json`、`projects/<project>/*.json`、`handoff/*.json`、`pending/*.json`、`trace.json`、`public_log.json`、`manifest.json`（逐文件 `path` 与 `sha256`）。`trace`、`public_log` 只含标识、状态、目的地与计数，不含正文和标记。
- `scan --dir` 对任意目录做只读扫描，返回 `matches[{path,marker_sha256}]`（只含路径与摘要前 12 位，不回显标记原文）；干净退 0，命中退 1。

### ADMIT-01 五项固定准入

`admission.criteria` 固定包含五项，每项给出 `satisfied`、`basis`、`blocks_step`：

1. `problem`：问题描述非空；
2. `conditions`：同时具备 `use_when` 与 `avoid_when`；
3. `steps`：操作步骤列表非空；
4. `expected_result`：预期结果非空；
5. `verification`：验证方法、样本与 `authorized: true` 齐全，且无 `evidence_conflict`；含 `failure_counterexample` 时还必须提供 `success_condition`。

缺失项汇总到 `missing` 与 `reasons`（如 `missing:verification`、`verification_not_authorized`、`contradictory_evidence`），未准入时 `status="pending_evidence"`、`blocked_step` 指向阻塞步骤；满足时 `status="admitted"`。相似但不满足条件的反例不会误入共享正文。

## 测试与证据

测试位于 `tests/test_skills_learn.py`，使用 `unittest` 与临时目录；每个 CLI 以 `python -B` 独立子进程运行。覆盖：

- SRC-01：多来源合并、未授权来源不读取、重复导入幂等；
- SRC-02：通用/专用/混合分流、待移交、授权后写入、项目间迁移引用；
- SRC-03：一次性指令/未验证/矛盾/修正流程、部分完成退出码、失败后缺成功条件；
- SRC-04：脱敏、项目专属参数留在项目侧、临时授权与拒绝映射、输出扫描与拒绝写盘；
- ADMIT-01：五项逐项满足/缺失、单记录变体、项目正例、相似反例与高频正例；
- CLI 校验与确定性：退出码、结构化错误、两次独立运行字节一致、manifest 哈希一致、重复 `route` 幂等。

测试先行记录：实现前首次运行 `python -B -m unittest discover -s tests -p 'test_skills_learn.py'` 全部 7 项失败（脚本尚不存在，rc=1），实现后红转绿；当前共 8 项测试全部通过。

## 诚实缺口

- 全部数据为合成样例，未接真实 Agent 会话目录、真实客户端加载、真实安装或跨设备同步。
- 不验证 Skill 实际加载效果或行为收益，也不替代独立只读复核与 PR 门禁；旧 KR1.1 量化门槛（真实会话样本规模、跨项目复现与线上准入）尚未达标。
- 仅覆盖离线文件协议；并发写入、冲突合并与增量迁移策略超出本切片范围。
