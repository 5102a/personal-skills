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

- `0`：全部完成且没有拒绝、待补证或待移交项；`status` 是只读查询，只要 store 有效就返回 `0`（无论其中是否有未准入、拒绝或待移交项）。
- `1`：部分完成或存在拒绝、未准入、待移交；`export` 命中敏感标记、共享正文残留项目上下文，或调用方 markers 未覆盖入库声明的全部标记摘要时为 `failed`、`clean=false` 且不写盘。
- `2`：输入校验错误（JSON、schema、未知字段、路径逃逸、非法项目别名、缺少或损坏的 store、用法错误）。`--json` 时（包括 argparse 用法错误）在标准输出给出 `{"schema":1,"ok":false,"error":{"code":2,"message":"..."}}`，标准错误以 `error:` 开头，且不写 state。

`--authorize SOURCE_ID` 可重复使用，只补足 manifest 中未写 `authorized` 的来源；未写 `authorized` 且未授权时跳过并计数，显式 `authorized: false` 的来源即使出现在 `--authorize` 中也始终跳过并计数。`--json` 输出稳定排序的 JSON；非 JSON 模式输出人读摘要。标准输出与标准错误固定以 UTF-8 字节写出，不受 Windows 控制台代码页或 `PYTHONUTF8`/`PYTHONIOENCODING` 影响。

## 输入 manifest

顶层字段为 `schema`、可选 `sensitive_markers`（字符串列表）、`sources`。每个来源包含：

- `id`、`kind`（`agent_session` / `existing_skill` / `retrospective` / `one_time_instruction`）、可选 `authorized`（显式 `true` 直接处理；缺省必须由 `--authorize` 匹配才处理；显式 `false` 永不处理）、可选 `project`（项目别名，记录未显式写 `project` 时作为其项目上下文）；
- `agent_session` / `retrospective`：`file` 指向 manifest 目录内的 JSON，内容为 `{excerpt_id, records}`；路径解析后必须仍位于 manifest 所在目录内。
- `existing_skill`：`skill_dir` 指向 manifest 目录内的 Skill 目录（含 `SKILL.md`），`experience` 内联提供记录；要求名称合法、非草稿、frontmatter 名称与目录名一致，并记录 64 位 `skill_version` 指纹。
- `one_time_instruction` 的内联 `experience` 不进入候选：在 `rejected` 中记录原因 `one_time_instruction`，不把原文写入 state。
- 记录字段：`problem`、`use_when`、`avoid_when`、`steps`、`expected_result`、`verification{method,sample,authorized}`、可选 `scope`（`general` / `project_specific` / `mixed`）、`project`、`project_specific`、`occurrences`、`attachments`、`failure_counterexample`、`success_condition`、`evidence_conflict`、`one_time_instruction`、`temporary_authorization`。未知字段会被拒绝。

## 规则与数据形状

### SRC-01 抽取、来源与幂等去重

- 以规范化 `problem`、`steps`、`expected_result` 生成确定性候选 ID：`exp-` + SHA-256 前 16 位。
- 候选保留 `sources` 列表，每条来源在 state 中保存 `source_id`、`kind`、`ref`、可选 `agent`、既有技能名与指纹，以及来源项目 `project`；候选额外维护 `source_projects`（全部来源与其项目专属部分的项目并集）。导出与 `status` 返回的公开来源字段为 `source_id`、`kind`、`ref`、`agent`、`skill_name`、`skill_version`，不含内部 `project`。
- 同一体验再次导入只追加未出现过的来源；无新增来源时不改变 `state.json` 字节。未授权来源不打开文件、不进入 state。
- `sources_skipped_unauthorized`、`ingested_new`、`merged_duplicates`、`rejected` 均出现在 `counts`。

### SRC-02 通用/专用分离与移交

- `route` 依据 `classification` 写入 `route`：`general` → `shared`；`project_specific` → `project:<name>`；`mixed` 的主体进入 `shared`，项目专属参数拆为派生候选（`derived_from`、`references`、`origin_project`、`project_data`）。
- 未授予对应 `--project-write` 时，纯 `project_specific` 候选与派生候选保持 `pending_handoff`，`route.destination="handoff"`，原因含 `missing_project_write_permission`，准入在 `route` 步阻塞。
- 同一通用体验从项目 A 迁移到项目 B 时，来源合并到同一通用候选，项目 B 专属部分生成引用该通用候选的派生候选；共享正文只保留通用方法。跨项目同身份合并时，非首个来源项目提供的条件、附件、验证、反例与成功条件按来源项目过滤，不并入共享正文；来源、出现次数、`source_projects` 与项目专属部分仍合并。
- 共享正文与派生候选建立双向可见引用：通用导出含 `referenced_by`，项目派生导出含 `references`。
- `route` 的共享正文项目上下文禁值来自该候选全部来源项目名、各项目专属参数叶子值与项目名（排除占位符 `[REDACTED]`）。匹配语义是结构化的字符串值级检查，不把整段 JSON 原文做子串匹配：跳过字段名、布尔值、数字等结构噪音；长度小于 3 的短值与常见通用词/固定字段名（如 `true`、`false`、`on`、`off`、`id`、`problem`、`result`、`source`、`method`、`sample` 等）不参与上下文禁值。其余禁值与文本统一做大小写折叠（casefold）并去除空白后匹配，覆盖 `Project-Alpha`/`PROJECT-ALPHA`、`project - alpha` 等大小写与空白插入变体；长度 ≥8 或含分隔符（`-_=/:.@`）的禁值按规范化后子串匹配（覆盖 `prefixproject-alpha-suffix`、`prefixprojectalpha`、`refalphasecretparam77` 等嵌入变体），更短的纯字母数字禁值按规范化后边界 token 匹配。命中时先替换为 `[REDACTED]` 并计数，固定 schema 键（如 `verification` 的 `method`/`sample`/`authorized`）永不被改写；若公开正文（含公开来源元数据）仍残留命中项则拒绝该候选：从 `candidates` 移除，写入 `rejected[id]{stage:"route",reasons:["privacy_scan_failed"]}`，并清理其旧派生项。

### SRC-03 可追溯拒绝与待补证

- `one_time_instruction`（含来源级一次性指令）、`temporary_authorization`、非法既有 Skill、路径越界、schema 错误、路由隐私残留、来源级错误均在 `rejected` 中记录 `candidate_id`、`stage`、`reasons`、`blocked_step`，不阻塞其他候选。
- `rejected` 与 `candidates` 不共存同一 ID：新建或合并出候选时清理同身份旧拒绝；候选已存在时，后续一次性/临时记录仍在该次 ingest 输出与计数中报告为拒绝，但不写入 `state.rejected`，不污染现有候选；路由隐私拒绝先移除候选再写拒绝。因此后续达标记录可清除先前拒绝，已准入候选也不会被同身份的一次性记录拖入永久 partial。
- 出现次数不决定入库：仅作为参考字段。
- `evidence_conflict` 判定 `contradictory_evidence` 并进入 `pending_evidence`；缺少任一准入项同理；失败后修正流程若缺 `success_condition` 记 `missing_success_condition`。这些额外原因与五项 `criteria` 分开记录：`criteria` 只评估五项字段完备性，`reasons`/`conflicts` 可额外阻止准入。

### SRC-04 隐私、脱敏与扫描

- ingest 时先把 `sensitive_markers` 中的字面值替换为 `[REDACTED]`；替换覆盖所有记录字符串值、字典键（含 `project_specific` 键）与来源元数据（`source_id`、`ref`、`agent`、`skill_name`、`skill_version` 等）后再写入 state，因此 `state.json` 与 `status --json` 不保留未授权来源、一次性指令或临时授权原文，也不保留标记明文。同一字典内脱敏后键名冲突时按输入顺序生成可区分键名（`[REDACTED]`、`[REDACTED]_2`…），不静默丢字段。state 只记录不可逆标记摘要 `marker_digests`（SHA-256 列表），不保存标记明文。
- `route` 对共享正文先脱敏再校验残余（见 SRC-02）；来源元数据（如 `ref`/`agent`）携带项目名或专属参数且无法安全留在共享正文时，整条候选进入 `rejected`，不写共享正文。
- `export` 必须提供 `--markers-file`（JSON 字符串列表、或含 `sensitive_markers`/`schema` 的 manifest）。写出前先校验调用方 markers 的 SHA-256 集合必须覆盖 state 中 `marker_digests` 的全部摘要（允许超集），缺失时返回 `failed`、`clean=false` 且不写任何文件（失败结果含 `recorded_marker_digests`、`missing_marker_digests`）；随后对全部输出内容二次扫描标记，并对每个 `shared/*.json` 解析为 JSON 结构后，仅检查字符串值是否命中所有候选的来源项目名、项目专属参数叶子值与项目数据叶子值（跳过字段名、布尔值、数字，使用与 `route` 相同的大小写折叠、去空白、短值/通用词豁免及子串/边界匹配语义）。任一命中均 `failed`、`clean=false` 且不写盘。`marker_scan` 成功含 `{clean,markers_checked,scanned_files}`，失败另含 `matches`（只含 `path` 与 `marker_sha256` 摘要前缀）。
- 输出布局：`shared/*.json`、`projects/<project>/*.json`、`handoff/*.json`、`pending/*.json`、`trace.json`、`public_log.json`、`manifest.json`（逐文件 `path` 与 `sha256`）。`trace`、`public_log` 只含标识、状态、目的地与计数，不含正文和标记。
- `scan --dir` 对任意目录做只读扫描，返回 `matches[{path,marker_sha256}]`（只含路径与摘要前 12 位，不回显标记原文）；干净退 0，命中退 1。

### ADMIT-01 五项固定准入

`admission.criteria` 固定包含五项，每项只评估字段完备性，并给出 `satisfied`、`basis`、`blocks_step`：

1. `problem`：问题描述非空；
2. `conditions`：同时具备 `use_when` 与 `avoid_when`；
3. `steps`：操作步骤列表非空；
4. `expected_result`：预期结果非空；
5. `verification`：验证方法、样本与 `authorized: true` 齐全。

此外，`admission.reasons` 与 `conflicts` 记录额外准入阻塞项：`evidence_conflict` 记 `contradictory_evidence`；含 `failure_counterexample` 但缺 `success_condition` 记 `missing_success_condition`；验证未授权记 `verification_not_authorized`；字段缺失汇总到 `missing`。即使五项 `criteria` 全满足，存在上述额外原因也不能准入；未准入时 `status="pending_evidence"`、`blocked_step` 指向阻塞步骤；全部通过时 `status="admitted"`。相似但不满足条件的反例不会误入共享正文。

## 测试与证据

测试位于 `tests/test_skills_learn.py`，使用 `unittest` 与临时目录；每个 CLI 以 `python -B` 独立子进程运行。覆盖：

- SRC-01：多来源合并、缺省/显式授权跳过与 `--authorize` 放行、重复导入幂等；
- SRC-02：通用/专用/混合分流、纯 `project_specific` 待移交与授权后写入、跨项目合并两种顺序过滤来源专属条件/附件、短值（`true`/`1`/`x`/`on`）与短别名（`id`/`problem`/`result`/`source`/`method`）不误拒、固定 `verification` 键保留、大小写变体脱敏/拒绝、无分隔符嵌入与空白插入变体脱敏/拒绝、带分隔符标识符嵌入字母数字 token 的脱敏、路由残余泄漏拒绝、项目间迁移引用；
- SRC-03：一次性指令（含来源级）、未验证/矛盾/修正流程、部分完成退出码、失败后缺成功条件、拒绝与候选收敛；
- SRC-04：脱敏（值、字典键、来源元数据、键冲突保留）、项目专属参数留在项目侧、临时授权与拒绝映射、导出标记摘要一致性校验、共享上下文结构化二次扫描（大小写/嵌入/空白变体注入 store fail-closed、真实泄漏仍拒、无关短值不阻断）、`scrub_structure` 字典键分支；
- ADMIT-01：五项逐项满足/缺失、单记录变体、项目正例、相似反例与高频正例；
- CLI 校验与确定性：退出码、`status` 只读恒 `0`、`--json` 用法错误结构化输出、两次独立运行字节一致、manifest 哈希一致、重复 `route` 幂等。

测试先行记录：实现前首次运行 `python -B -m unittest discover -s tests -p 'test_skills_learn.py'` 全部 7 项失败（脚本尚不存在，rc=1），实现后红转绿；修复轮新增 B-1/M-1/m-1/m-2/m-3、Major-1/Minor-1/Minor-2 与 NB-1/NB-2/NM-1 回归用例，并用仓库外临时副本变异探针验证移除对应逻辑后测试失败；当前共 21 项测试全部通过。

## 诚实缺口

- 全部数据为合成样例，未接真实 Agent 会话目录、真实客户端加载、真实安装或跨设备同步。
- 不验证 Skill 实际加载效果或行为收益，也不替代独立只读复核与 PR 门禁；旧 KR1.1 量化门槛（真实会话样本规模、跨项目复现与线上准入）尚未达标。
- 仅覆盖离线文件协议；并发写入、冲突合并与增量迁移策略超出本切片范围。
- 标记脱敏依赖 manifest 显式声明的 `sensitive_markers`；未声明的敏感文本不由字面脱敏覆盖，只有项目名/项目专属参数与 markers 明示项参与导出扫描。
- 项目上下文扫描按设计忽略短于 3 的值与常见通用短词（如 `true`、`id`、`method` 等），以避免 JSON 结构噪音和通用配置值误拒；这些短值/短别名不作为泄漏判据，真实泄漏检测面向较长项目名、带分隔符的专属参数与项目专属文本。
- 上下文匹配对长度 <8 且无分隔符的普通短期禁值仍采用边界 token 匹配，不匹配嵌入更长字母数字 token 的变体；长度 ≥8 或带分隔符的禁值按大小写折叠并去空白后的子串匹配，覆盖嵌入、大小写与空白插入变体。
- 共享导出上下文二次扫描只遍历 JSON 字符串值并跳过字段名；当前 `shared/*.json` 的字段键均为固定 schema 字段（用户不可控动态键），若未来引入动态键需同步扩展扫描并补测试。
- 跨项目合并采用过滤非首个来源项目附加内容的保守策略；需要把多项目专属条件合并到项目侧时应另立项目专属/mixed 记录，而不是期待跨项目通用记录继承其条件。
