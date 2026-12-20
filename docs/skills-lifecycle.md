# Skill 生命周期治理（离线内核）

本页说明 `scripts/skills_lifecycle.py` 的规则口径、CLI 用法、退出码、数据形状与验证证据。该脚本是 KR1.4（技能持续优化与退役）的首个可运行离线切片，覆盖 ADMIT-03 与 LOOP-02、LOOP-03、LOOP-04 的合成样本闭环，以及 Skill 责任归属、评审周期、合并与退役治理。

## 范围与诚实边界

- 全合成、离线、自包含：脚本只读写调用方显式传入的 JSON 输入与状态文件，不联网、不读取真实用户目录或真实会话、不执行安装或回退真实副本。
- 本切片只证明离线内核与合成样本上的判定行为。它没有接入真实会话采集、真实客户端加载、真实跨设备分发或真实现场复验，也不声称旧 KR1.4 量化门槛已经达标。
- LOOP-03 的离线回放结果只记录为 `pending_field_verify`，`closed` 恒为 `false`，不计作闭环。
- 不修改 `scripts/gate.py`、`scripts/meta_gate.py`、`scripts/skill_contracts.py`、`.github/`、`.harness/` 与 `skills/**`；本内核不被现有门禁自动调用。

## 规则口径

### ADMIT-03 拒绝带来回归的候选（`evaluate`）

输入固定 `skill`、`samples_version`、样本列表、`review` 与 `candidate`（版本与 64 位小写 SHA-256 指纹）。每个样本声明 `kind`（`original_failure`、`existing`、`neighbor`）以及旧版 `base` 与候选 `candidate` 的结果（`pass`、`fail`、`unknown`）。

- 候选必须至少修好一个 `original_failure` 样本（旧版 `fail`、候选 `pass`），且不能留下未修复的 `original_failure`。
- 任何 `base=pass` 且 `candidate=fail` 的样本都是回归：`existing` 记为 `existing_regression`，`neighbor` 记为 `neighbor_misused`，并指出具体样本 ID 与原因。
- `unknown` 结果不能计为通过（`unobserved_sample`）；复核 `result` 不是 `pass` 时阻止（`review_not_passed`）；候选版本与当前生效版本相同或与既有版本历史冲突时阻止（`candidate_version_conflict`）。
- 存在任一阻止项时判定 `blocked`，退出码 1，候选不进入版本历史，当前生效版本保持不变；本次复核仍写入 `evaluations`，记录旧版、候选、样本版本、复核结果、回归明细与当前生效版本。
- 全部通过时判定 `approved`，退出码 0：旧生效版本标为 `superseded`，候选版本登记为 `verified` 并成为新的生效版本与已验证版本。
- 修复候选后重复同一套验证（相同 `samples_version` 与样本）即可放行；被阻止的候选版本未被登记，因此可以复用同一版本号重试。

### LOOP-02 隔离对比并回归（`compare`）

`compare` 不读写状态文件，只输出结构化对比结论。输入固定六项条件：`task`、`acceptance_criteria`、`client`、`model`、`permissions`、`initial_data`，可选 `irreversible`。`base.conditions` 与 `candidate.conditions` 都必须与顶层 `conditions` 完全一致。

- 旧版必须复现至少一个 `original_failure` 失败（否则 `base_not_reproduced`）。
- 候选必须修复原问题（`original_failure_not_fixed`）；旧版通过的已有案例继续通过（`existing_regression`）；相似反例不被误用（`neighbor_misused`）。
- Fail-closed 冲突项（退出码 1）：修改验收标准或条件（`standard_changed`，列出差异键）、旧版失败样本未出现在声明样本中（`omitted_failed_sample`）、声明样本在任一侧结果缺失（`missing_sample`）、结果包含未声明样本（`undeclared_sample`）、不可逆任务未使用隔离样本（`isolation_required`）、`unknown` 结果（`unobserved_sample`）、复核未通过（`review_not_passed`）。
- 无冲突项时判定 `improved`，退出码 0，并输出条件指纹、旧版失败样本、修复样本与保持通过的样本。

### LOOP-03 同步到真实使用端（`distribute`，离线）

- 分发前要求 Skill 处于 `active`、目标版本等于当前生效版本、指纹与版本记录一致、每个目标 `authorized` 为 `true`；否则退出码 1 且不写入状态。
- 缺少现场复验记录或 `mode=offline_replay` 时，一律记录 `field_status=pending_field_verify`、`closed=false`，并列出 `unmet`。离线记录中声称的 `observed_real_task` 或 `result=pass` 会被列入 `ignored_claims`，不改变结论。
- `mode=field` 时只有同时满足以下条件的观测才可记为 `verified` 且 `closed=true`：不同设备、新会话、无原对话上下文、真实任务、加载指纹等于分发指纹、任务结果通过。缺任一项保持 `pending_field_verify`。
- 本切片只用离线合成记录验证“离线不得闭环”和字段完整性逻辑，不代表真实跨设备或现场任务已经完成。

### LOOP-04 发现复发并纠正（`regress`）

- 只接受状态中已存在的 Skill 与版本；引用不存在的 Skill 或版本时退出码 1，不创建新 Skill（不能通过复发记录重复建项）。
- 复发时暂停问题版本，并在需要时恢复最近一个非问题版本的已验证版本（按版本登记序号选择）；没有可恢复版本时 Skill 置为 `paused`。
- 按 `skill + sample_id` 关联问题记录：首次创建 `issue-N`，之后同一问题重新打开（`reopened=true`、`reopened_count` 递增、追加复发记录），不重复创建问题项。
- 可选的 `reverify` 记录复验结果与 `keep_change`：复验通过关闭问题；`keep_change=false` 将问题版本标为 `retired`，表示该改动不值得保留。

### 生命周期治理（`lifecycle`）

`lifecycle` 的 `action` 支持 `register`、`update`、`review`。

- `register` 必须提供：`owner`、`trigger_boundary`（`trigger` 与 `do_not_trigger`）、非空正例与反例、`review_cycle_days`（≥1）、非空失效条件、可执行验证入口与初始版本。缺少任一项退出码 2；重名注册退出码 1（`duplicate_skill`）。
- `update` 只能更新已存在且未合并/退役的 Skill 的生命周期字段，并继续执行同样的非空校验。
- `review` 固定 `date`、`usage`（`calls`、`window_days`，可选 `low_usage_max_calls`，默认 1）、`overlap_with` 与 `proposed`（`keep`、`merge`、`retire`）：
  - 低使用率（`calls < low_usage_max_calls`）只能触发复核并记录 `low_usage_review_only`，不能单独合并或退役；单独提议合并/退役返回退出码 1（`low_usage_alone_insufficient`）。
  - 合并必须给出指向另一个活跃 Skill 的 `duplicate_of` 与证明重复的 `evidence`；退役必须给出 `reason_kind`（`duplicate`、`ineffective`、`invalidated`）与 `evidence`，重复原因还需 `duplicate_of`。
  - 合并/退役写入 `decisions` 记录，保留目标、原因、证据、日期、低使用率标记与重叠 Skill；同时将 Skill 状态改为 `merged` 或 `retired`，清空生效版本，并把既有版本标为对应状态。
  - 评审成功后按 `date + review_cycle_days` 计算并记录 `next_review_due`；`overlap_with` 只能引用状态中其他 Skill。`keep`、`merge`、`retire` 的 `decisions` 条目都内联 `next_review_due`，与 Skill 记录保持一致。

### 隐私与脱敏

输入在任何状态写入前先做敏感标记扫描：邮箱、`password/secret/token/api_key` 赋值、私钥块、Bearer 凭据与个人主目录路径。命中即返回退出码 2，错误信息只包含脱敏后的字段路径与标记类别，不回显命中值，也不写入状态。仓库内的示例、测试与文档均使用合成数据。

- 主目录路径同时识别 Windows 反斜杠与正斜杠、`/home/<user>`、`/Users/<user>`（用户名后不要求尾部分隔符），并补充识别 `%USERPROFILE%`、`$HOME`/`${HOME}` 与 `~/...`、`~\...` 形态；`~/`、`~\` 前不要求空白或 ASCII 分隔符，紧贴中文或全角标点也会命中，而 `~` 后必须紧跟 `/` 或 `\`，`~10` 等约数不误报。
- JSON 对象键也会被扫描；错误路径只使用按排序位置生成的占位符（如 `<key#0>`），不把原始键名拼入可报告路径，因此敏感值出现在键名时同样不会回显。
- 边界：仍是保守正则，不覆盖裸 `~`（避免与约数写法混淆）、`~user`、UNC `\\server\share`、任意自定义环境变量或无用户名的路径前缀；只扫描本次输入，不追溯清洗已手改的既有状态文件。

## CLI 用法

从仓库根目录运行，使用 Python 3.12，无需额外依赖。

```bash
python -B scripts/skills_lifecycle.py --help
python -B scripts/skills_lifecycle.py lifecycle --state state.json --input register.json --json
python -B scripts/skills_lifecycle.py evaluate --state state.json --input candidate.json --json
python -B scripts/skills_lifecycle.py compare --input compare.json --json
python -B scripts/skills_lifecycle.py distribute --state state.json --input distribute.json --json
python -B scripts/skills_lifecycle.py regress --state state.json --input regress.json --json
python -B scripts/skills_lifecycle.py status --state state.json --json
python -B scripts/skills_lifecycle.py status --state state.json --skill demo-skill --json
```

- `--input -` 从标准输入读取 JSON：显式按 UTF-8 严格解码字节流，不依赖 Windows 默认 locale 或 `PYTHONUTF8`/`PYTHONIOENCODING`；非法 UTF-8 字节返回退出码 2（`input_unreadable`），stderr 输出 `error:`，使用 `--json` 时同时输出结构化错误对象，且零写入。
- `--json` 输出稳定排序的结构化 JSON；省略时输出简短人读摘要。
- 输出固定为 UTF-8，Windows 非 UTF-8 控制台编码下仍可被机器读取；不读取系统时钟，相同输入与状态产生相同输出和状态字节。
- 校验错误（退出码 2）零写入；业务阻断（退出码 1）除 `evaluate` 记录被阻止的复核尝试外均不写入状态；`status` 只读。

### 退出码

| 退出码 | 含义 |
| --- | --- |
| `0` | 成功：候选放行、对比通过、分发记录成功（含 `pending_field_verify`）、复发处理完成、生命周期决策记录成功或状态查询成功。 |
| `1` | 回归、冲突或阻断：候选回归、标准变更、遗漏失败样本、低使用率单独退役/合并、重复注册、未授权分发、版本/指纹不符、引用不存在的技能或版本、合并目标无效。 |
| `2` | 输入校验错误：JSON 语法错误、stdin 非法 UTF-8 字节、字段缺失或类型/枚举非法、敏感标记命中、状态文件缺失或损坏、未知子命令或参数。错误写入 stderr 并以 `error:` 开头；使用 `--json` 时 stdout 同时给出结构化错误对象。 |

## 数据形状

状态文件为确定性 JSON（键排序、两空格缩进、LF 换行），顶层结构如下：

```json
{
  "schema": 1,
  "skills": {},
  "evaluations": [],
  "distributions": [],
  "issues": [],
  "recurrences": [],
  "decisions": []
}
```

`skills.<name>` 保存 `owner`、`status`、`effective_version`、`verified_version`、`trigger_boundary`、`positive_examples`、`negative_examples`、`review_cycle_days`、`last_reviewed`、`next_review_due`、`invalidation_conditions`、`executable_validation`、`versions`、`version_sequence`、`usage`、`overlap_with`、`merge_target` 与 `retired_reason`。每个版本记录指纹、状态（`verified`、`superseded`、`paused`、`retired`、`merged`）、登记序号与样本版本。`decisions` 记录包含 `date` 与 `next_review_due`（以及对应动作的目标、原因、证据、低使用率标记和重叠 Skill）。

`evaluate` 输入示例：

```json
{
  "skill": "demo-skill",
  "samples_version": "suite-1",
  "samples": [
    {"id": "F1", "kind": "original_failure", "base": "fail", "candidate": "pass"},
    {"id": "E1", "kind": "existing", "base": "pass", "candidate": "pass"},
    {"id": "N1", "kind": "neighbor", "base": "pass", "candidate": "pass"}
  ],
  "review": {"result": "pass", "reviewer": "independent-reviewer"},
  "candidate": {"version": "1.1.0", "fingerprint": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}
}
```

`compare` 输入包含顶层 `conditions`、`isolated`、`base` 与 `candidate`（各自带 `version`、`conditions`、`results`）、`samples` 与 `review`。`distribute` 输入包含 `skill`、`version`、`fingerprint`、`targets` 与可选 `field_verification`、`date`。`regress` 输入包含 `skill`、`problem_version`、`sample_id`、`evidence` 与可选 `date`、`reverify`、`source`。`lifecycle` 输入按 `action` 使用上述字段。

## 红绿证据

采用先测后做：初版先写 `tests/test_skills_lifecycle.py`（32 项测试），在 `scripts/skills_lifecycle.py` 尚不存在时运行：

```bash
python -B -m unittest discover -s tests -p 'test_skills_lifecycle.py'
```

红：测试无法调用缺失脚本，32 项全部失败，退出码 1。实现内核后重跑同一命令，32 项通过，退出码 0。

第 2 轮修复补充 3 项回归测试（反斜杠/正斜杠/裸主目录与 Bearer 正反例、敏感 JSON 键不回显、清除 UTF-8 环境变量下 `--input -` 的 UTF-8 正确性与非法字节 fail-closed），测试集共 35 项。修复前在清除 `PYTHONUTF8`/`PYTHONIOENCODING` 的环境下运行出现失败（反斜杠主目录被放行、敏感键回显、stdin 按 locale 误解码、非法字节未返回 `input_unreadable`、决策记录缺少 `next_review_due`）；修复后同一命令与常规环境均为 `Ran 35 tests`、`OK`、退出码 0。第 3 轮补齐 `~\`、`${HOME}` 与中文/全角标点紧邻 `~/`、`~\` 的标记正反例，以及 keep 决策 `next_review_due` 断言，测试数仍为 35 项。

绿：`Ran 35 tests`，`OK`，退出码 0。测试覆盖 ADMIT-03 回归指出/阻止/修复后放行与版本记录，LOOP-02 隔离条件/标准变更/遗漏失败样本/回归/反例误用，LOOP-03 离线 `pending_field_verify` 不闭环与字段完整性，LOOP-04 复发重开/暂停/恢复/不重复建项，低使用率不单独删除，合并与退役理由及其 `next_review_due`（keep 决策亦断言一致），主目录路径（含 `~\`、`${HOME}` 与中文紧邻 `~/`/`~\` 正反例）/Bearer/敏感键脱敏不回显，`--input -` 的 UTF-8 与非法字节处理，CLI 退出码与结构化错误，UTF-8 输出与确定性，以及模块不依赖网络、子进程或真实主目录。

本切片提交后运行仓库门禁命令：

```bash
python -B -m unittest discover -s tests -p 'test_skills_lifecycle.py'
env -u PYTHONUTF8 -u PYTHONIOENCODING python -B -m unittest discover -s tests -p 'test_skills_lifecycle.py'
python -B scripts/gate.py --strict --jobs 2 --timings
python -I -B scripts/skill_contracts.py impact .
git diff --check origin/main..HEAD
python -B scripts/meta_gate.py --base eeb9ec9a5a7fb8e88b342bb6b996b57487581006 --head HEAD --branch feat/skills-lifecycle
```

## 诚实缺口

- 仅离线合成：未接真实会话采集、真实客户端加载、真实跨设备分发或真实现场复验；`field` 模式的完整观测路径只由合成测试覆盖，不能当作真实现场证据。
- 未接入 `scripts/gate.py`、`scripts/meta_gate.py` 或 CI 强制流程；状态文件与仓库 `skills/**` 目录、`.harness/skills.json` 固定版本之间没有自动对账。
- 评审周期只计算并记录 `next_review_due`，没有定时触发或提醒机制；低使用率阈值由调用方输入，未绑定真实调用统计。
- 旧 KR1.4 量化门槛（真实旧例复现、真实跨设备/新会话复验、实际返工与耗时变化）未在本切片达标；本切片只提供可复核的离线内核与合成证据。
- 隐私扫描仅覆盖上述常见形态，不覆盖裸 `~`、`~user`、UNC 共享路径与任意自定义环境变量；只扫描当前输入，不追溯清洗既有状态文件。
