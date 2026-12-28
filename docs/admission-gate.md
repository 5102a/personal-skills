# Skill 分类规范与质量准入门禁

本规范定义 `personal-skills` 仓库的**目录分类体系**与 **4 层质量准入门禁**，目标是让个人 Skill 库长期保持「高复用、零耦合、低噪音、可自动校验」，避免演变成无人维护的僵尸 Skill 垃圾场。

---

## 一、细分分类体系（Taxonomy）

所有 Skill 按单一主职责归入 `skills/<category>/<skill-name>/`，**禁止在 `skills/` 根目录散放**；同时要求 `<skill-name>` **跨分类全局唯一**（确保软链挂载到 `~/.agents/skills/` 等扁平目录时无冲突）。

| 分类目录 | 定位与覆盖范围 | 典型示例 |
| --- | --- | --- |
| `engineering/` | 跨语言通用工程方法论、需求压测、方案审视、多 Agent 协作与防过度设计 | `requirements-clarifier`, `complexity-reviewer`, `design-reviewer`, `worktree-coordinator`, `session-coordinator` |
| `frontend-qa/` | 前端语言规范、Web 性能优化闭环、UI 视觉验收与录制分析 | `js-ts-reviewer`, `web-performance-optimizer`, `ui-screenshot-comparator` |
| `git-workflow/` | Git 分支同步、单提交 rebase、大型脏工作区分桶与提交防错 | `single-commit-rebaser`, `fast-forward-synchronizer`, `worktree-change-classifier` |
| `writing/` | 通用技术方案、架构文档、RFC/ADR 与工程协作写作风格 | `technical-proposal-writer`, `workplace-writer` |
| `meta/` | Skill 设计、重构、质量审查与自身治理元能力 | `custom-skill-creator`, `skill-evaluator` |

> **分类扩展原则**：有重复出现的实际需求且现有分类均无法自然容纳时，评估新增分类并同步更新 `scripts/gate.py` 白名单。

---

名称采用[对象与职责命名规范](skill-naming.md)，表中使用迁移后的名称。

## 二、四层质量准入门禁

前三层由 [`scripts/gate.py`](../scripts/gate.py) 与 GitHub Actions（[`.github/workflows/skill-gate.yml`](../.github/workflows/skill-gate.yml)）自动强校验，任一 Hard 项失败即返回非零退出码。CI 的严格模式也将 Warning 判为失败，第四层的行为证据由人工评审。

### Layer 1：结构与契约门禁（Hard Fail）
1. **分类受控**：必须位于受控白名单分类下（`skills/<category>/<skill-name>/SKILL.md`）。
2. **命名与唯一性**：目录名为小写短横线 `^[a-z0-9]+(-[a-z0-9]+)*$`（≤ 48 字符），跨分类全局唯一。
3. **Frontmatter 契约**：`SKILL.md` 必须包含合法 YAML frontmatter，`name` 与目录名完全一致，`description` 长度在 `20 ~ 600` 字符之间且写清用途与触发条件。
4. **渐进式披露预算**：`SKILL.md` 行数硬上限 **≤ 350 行**（超过 **220 行**触发 Warning，提示将长模板/细则下沉至 `references/`）。
5. **内部链接完整**：检查 `SKILL.md` 与 `references/` 内各级 Markdown 文件中的相对链接。链接相对于所在文件的目录解析，目标必须存在于当前 Skill 目录内。入口文件也检查反引号中明确指向 `references/`、`scripts/`、`assets/` 的文件引用。围栏代码块不参与检查。未填写的已知脚手架占位内容会被拒绝。
6. **无脏产物 & 索引同步**：禁止 `.DS_Store`、`__pycache__`、`*.pyc`、`node_modules`、单文件 > 2 MiB；每个 Skill 必须在根 `README.md` 和 `README.zh-CN.md` 的对应分类表首列各登记一次，保留两版各自的清单标题、分类标题及三列表头和分隔行，规范名与相对路径大小写都要匹配。语言切换放在一级标题下首个非空正文行且在前八行内，英文页用 `[简体中文](README.zh-CN.md)`，中文页用 `[English](README.md)`，可并列当前语言。注释和代码示例不算入口。

7. **项目接入契约**：[四项固定版本](../.harness/skills.json)须匹配仓内实际目录，指引和检查入口须指向项目内的有效文件。用 `python -I -B scripts/skill_contracts.py impact .` 离线定位变更。客户端加载和实际行为另行复验。
8. **常驻描述预算与文档基线**：CI 的 `gate` 在严格检查前单独运行[预算检查](skills-token-budget.md)。固定 `tiktoken==0.14.0`，下载两份编码文件，校验 SHA-256 后以只读缓存供计量与回归共用。主口径 `o200k_base` 硬顶为 718，附注 `cl100k_base` 仅报告。预留 10% 的运营警戒线为 `718 - ceil(718 × 0.10) = 646`，当前 703 不因超过 646 而失败。超出硬顶、文档指纹偏离 G 分区基线（退出 1），以及依赖、缓存或解析错误（退出 2）均阻断。单跑 `gate.py` 不含这一步。

### Layer 2：脱耦与安全脱敏门禁（Hard Fail）

检查范围为 Skill 目录中的可扫描文本。规则检出后报告位置与规则名称。发布前仍需审查其他文件、二进制资源与未命中内容。
1. **零本机路径硬编码**：禁止 `/Users/<name>/`、`/home/<name>/`、`C:\Users\<name>\` 等个人路径。
2. **零密钥与凭据泄露**：拦截私钥块、常见 API Key / GitHub PAT / 云 AK 及私密会话/应用 ID。
3. **零公司/项目耦合**：拦截常见内网域名特征，并支持在本地创建被 `.gitignore` 忽略的 `.gate-denylist.local.txt`（每行一个正则）额外拦截公司/个人敏感词，避免将自定义匹配规则提交到公开仓库。
4. **模型中立提示（Warning）**：检测硬编码特定商业模型版本（如 `gpt-5.4`），建议改为能力描述（如“强推理子 Agent”）。

### Layer 3：可执行与可验证门禁（Hard Fail）
1. **脚本静态检查**：技能内与仓库 `scripts/` 顶层的 Python 文件通过 `ast.parse`，函数名使用 `snake_case`（保留 unittest 生命周期方法名）。`.sh` 通过 `bash -n`（Windows 下自动优先定位 Git Bash 并转换 POSIX 路径）、`.js/.mjs` 通过 `node --check`。存在 JavaScript 脚本时需要安装 Node.js。
2. **CLI 烟测与行为回归**：自动对关键 Python CLI 执行 `--help` 烟测，并默认执行所有 `skills/**/scripts/test_*.py` 与 `skills/**/tests/test_*.py`，Node.js 22 使用内置测试运行器逐文件执行 `skills/**/tests/*.test.mjs`。已发现的 Python 或 Node.js 测试套件必须实际运行至少一个用例，不计跳过的用例。另有仓库级回归测试验证门禁与安装器。报告会列出显式跳过项。文件占用、只读 Git 分桶与演进回执均纳入 CLI 烟测，Windows 原生占用表与 POSIX 分别使用平台文件锁。
3. **Bash 行为测试**：CI 另行执行 `skills/*/*/tests/test_*.sh`。没有匹配测试时跳过，任何一项执行失败都会阻断。

### 防改闸元门禁（`scripts/meta_gate.py`）
CI 使用目标分支的 [`scripts/meta_gate.py`](../scripts/meta_gate.py) 检查 PR 实际提交的差异，拦截新增检查抑制（`noqa` / `type: ignore` / `eslint-disable` 等）、新增测试跳过、测试文件净断言减少，未声明治理意图的受保护门禁路径修改，以及混合普通 Skill 和治理路径的 PR。分区边界见 [`docs/control-partition.md`](control-partition.md)。

### 元门禁 shell 捷径检测的可判定边界

[`scripts/meta_gate.py`](../scripts/meta_gate.py) 对 shell 测试的 `shell_true_colon` / `shell_exit_zero` 与控制流检测属于**语法级 anti-gaming lint**：它对脚本分词并解析控制结构，拦截静态可判定的恒成功捷径。检测不执行脚本，也不构成完整的 Bash 语义建模。

已闭合的覆盖族，均可由当前规则静态判定：

- Python 测试的恒真断言 AST 判定，仅作用于被修改测试文件的净有效断言减少（`net_assertion_decrease`）；JS 断言仅按行正则计数、不识别恒真写法；shell 常量条件不在此列；新增测试文件中的恒真断言不触发该规则；删除含有效断言的整个测试文件同样触发该规则；有效断言数为 0 时该规则不触发（属于已发现测试套件的删除改报 `test_suite_removed`，其余不报）。
- `exit 0` / `return 0`、恒零函数调用，以及经 `builtin`、`command`、`!` 等前缀包装后的同类写法；
- `&&`、`||`、`;` 连接符的短路上下文与尾部上下文恒成功判定，以及控制节点（`if` / `for` / `while` / `case` / 组合命令）在**前置**连接符与尾部上下文中的恒成功判定；
- 续行处理与 heredoc 掩码；
- 最近一轮复核闭合的四类（评审记录中的 B1–B4）：控制节点连接符与尾上下文、POSIX `case` 模式形态、命令参数结构词、参数关键字吞并。

明确不在覆盖范围内，属于文档化边界而非待办缺口：

- 动态变量取值、`eval`、命令替换与外部二进制的实际语义；
- 比较前存在副作用的自比较；
- 门禁对 JS 断言强度无任何静态判定，JS 测试防刷分能力弱于 Python；
- 控制节点连接符与取反的位置差异：前置连接符与尾部上下文已覆盖；未建模的是控制节点自身恒零使后置 `||` 短路的形态（`if c; then true; fi || false`，T3）与恒失败控制节点被取反的形态（`! if true; then false; fi`，T5），二者实测放行；对恒成功控制节点取反仍会报 `shell_true_colon`（见下方过报条目）；
- 不需要完整 Bash 语义建模即可恒成功的形态，例如 `exec true`、常量恒真的 `[[ x == x ]]`、`while true; do break; done`、控制体内简写函数，以及 `true || false`、`[[ x == x ]] && true`、恒成功控制流、`((1)) || false`、`echo ok`、`x=1`（评审记录中的 R1–R4 与 T1–T8）。

因此，**元门禁 rc=0 只表示未命中已知语法级捷径，不能解读为脚本行为的完整安全证明**。继续逐点补充 token 规则预计不会收敛；把控制流整体默认拒绝同样挡不住不含控制流的恒 0 脚本，并会误伤仓库现有真实 shell 测试。

已知偏差方向，均为基线既有口径：

- 过报（fail-closed）：门禁可能对恒失败脚本报成功捷径。实测 `! if c; then true; fi` 与 `true(){ false; }; true` 的 bash 退出码均为 1，门禁仍报 `shell_true_colon`。因此 rc=1 同样不等于脚本恒成功，需人工语义复核。
- 未对 `set -e` 建模：脚本是否在 `set -e` 下运行不改变判定。
- 偏严口径（宁可过报，不漏报）：循环与 `case` 体只要执行到 `exit 0` 即按恒成功处理，维护者不应把该判定当作精确的语义判定。

政策与证据要求：

- 仓库现有真实 shell 测试继续保留（如 `tests/test_install.sh` 与各 Skill 下的 `tests/test_*.sh`）。要取得硬保证需另立政策切片：默认拒绝新增 `test_*.sh`，或迁移为 Python 测试，或由维护者显式放行并承担审查责任。该政策不在本提交内实施。
- 维护者验收 shell 测试改动时，在真实 Git worktree 中运行 `python -B -m unittest discover -s tests`、`python -B scripts/gate.py --strict --jobs 2 --timings`、`python -I -B scripts/skill_contracts.py impact .`、目标版本的 `meta_gate.py` 与 `git diff --check`，并对新增或修改的 shell 测试做人工语义审查与隔离探针（临时目录、隔离 `HOME`），不能只看 lint 绿灯。

### shell 测试准入政策

本政策仅约束 `personal-skills` 仓库自身门禁，不跨仓库生效；不修改 `skills/**`、不改变下游 `.harness/skills.json` pin、不改变共享 PR 评审代理行为。

1. **默认拒绝与精确匹配**：[`scripts/meta_gate.py`](../scripts/meta_gate.py) 对新增或重命名/复制进入的 `test_*.sh`（精确文件名正则 `^test_.*\.sh$`，大小写不敏感，覆盖 `tests/**`、`skills/**/tests/**` 及仓库内其他目录）默认判违规 `new_shell_test`。不误伤 `scripts/install.sh`、`agent-collab-test-preflight` 等生产脚本，也不误伤 `tests/` 下的非 `test_` 辅助脚本。
2. **单一真源与两阶段例外通道**：放行清单位于受保护治理路径 [`.harness/shell-test-allowlist.json`](../.harness/shell-test-allowlist.json)（CODEOWNERS `@5102a`；按仓内 `CODEOWNERS` 与 `meta_gate.py` 受保护路径 1:1 对齐约定，未额外添加 `**/test_*.sh` glob，既有 `/tests/` 仍受 CODEOWNERS 保护，而任何目录新增 `test_*.sh` 均由 `meta_gate.py` 与 `gate.py` 默认拒绝并要求先改清单）。优先改写为 Python 测试（`tests/test_*.py` 或 `skills/<category>/<skill>/tests/test_*.py`）；确需 shell 专有语义时走两阶段放行：
   - **治理 PR 1（`chore(harness):`）**：在清单新增 `state: "pending"` 条目，必须填写 `@owner` 句柄的 `reviewer`、理由 `reason`、审查责任声明 `review`、`review_ref`、ISO 日期 `added` 及未过期且距 `added` 与当日均不超过 **30 天** 的 `expires`（不得无限续期）。
   - **测试 PR 2**：仅提交新增的 `test_*.sh`，**不得**同时修改放行清单。`meta_gate.py` 仅从 `merge_base` 读取清单；同 PR 既改清单又新增测试触发 `shell_test_allowlist_modified_with_new_test`（禁止自批）。
   - **治理 PR 3（`chore(harness):`）**：在 `expires` 到期前将 `pending` 转为 `approved`（`expires: null`），或删除并迁移为 Python 测试。
3. **Fail-closed、首次引入与防绕过**：
   - `meta_gate.py` 仅读取 `merge_base` 上的放行清单：
     - **首次引入（bootstrap）**：若 `merge_base` 上尚不存在放行清单文件，视为空集合继续执行其余规则（不触发 `shell_test_allowlist_unreadable`），使存量测试与引入清单的治理 PR 可正常通过；但任何新增 `test_*.sh` 仍触发 `new_shell_test`，同 PR 既加清单又加测试仍触发 `shell_test_allowlist_modified_with_new_test`（不豁免自批）。
     - **损坏/不可读**：若 `merge_base` 上已存在该路径但非普通文件、无法读取、JSON 非法或 schema 不合法（未知/缺失字段、非法路径、重复路径、非法日期或 `pending` 窗口超过 30 天），一律报 `shell_test_allowlist_unreadable` 并拒绝新增 `test_*.sh`。`pending` 条目过期后不得再授权新增 `test_*.sh`。
     - **删除/移走清单**：PR 删除或重命名移走放行清单触发 `shell_test_allowlist_removed`（即使带治理前缀也被拒）。
   - [`scripts/gate.py`](../scripts/gate.py) 执行全树一致性校验（不受 `--skip-tests` 影响）：清单必须存在且 schema 合法、全树每个 `test_*.sh` 均已登记、`approved` 条目文件必须存在、`pending` 条目必须带未过期且 ≤30 天的 `expires`。
4. **30 天过渡期与存量放行**：仓库既有 3 个真实 shell 测试全部保留并在初始清单中显式登记为 `approved`（清单内容以 `.harness/shell-test-allowlist.json` 为唯一真源，文档不复制条目）。跨项目通告与迁移评估不在本政策执行范围。
5. **与 M4-A 可判定边界的关系**：本政策是针对**新增** `test_*.sh` 的准入硬保证层，与上一节 M4-A 的语法级 anti-gaming lint 互补，用于降低新增 shell 测试的攻击面。它**不构成** Bash 语义安全性证明，也不声称闭合上一节已登记的 R1–R4 / T1–T8 边界；同样，非 `.sh` 脚本扩展名（如 `.bash`、`.ps1`）、`tests/` 下非 `test_` 辅助脚本、以及 Python 测试调用外部脚本等形态均属于本政策明确文档化的边界之外。

### Layer 4：人工准入评审与生命周期治理（Review Checklist）
新增或重大修改 Skill 前，必须全部满足以下 5 项：
1. **复用性门槛**：说明能复用的实际场景、已知频率和影响。只有一次反馈时，注明能否独立复现及其他可复用场景。
2. **去重性检查**：列出近邻 Skill，比较触发条件、输入和预期产出。已有能力能覆盖时优先复用或改进。
3. **触发边界清晰**：明确「何时触发」与「何时不要触发」，并用[行为场景](skill-evals.md)记录应触发、近邻不应触发以及边界处理。结构通过和实际行为分别报告。
4. **可验证产出**：包含明确交付标准、自检清单或确定性脚本，不收录空泛口号。
5. **演进与退役**：先查重。已有反馈在原 Issue 或 PR 复验，独立小修可直接在本次 PR 记录结果。根据重复问题、实际效果和替代方案的验收结果决定保留、调整、合并或退役。调用情况不可观测时记录为未知。详见[贡献流程](../CONTRIBUTING.md#1-从使用反馈到复验)。

---

## 三、本地运行门禁

使用 Python 3.12、Bash 和 Node.js 22。Windows 原生环境可用 Python 3.12 的 `python` 替代 `python3`。安装器测试需要支持 POSIX 软链的 Bash 环境。

复验 PR 时，先用可信来源的下列说明核对目标版本，再安装候选依赖并测试。外部代码须在无敏感凭据的隔离环境中处理。基线检查失败时先解决原因，不能以候选脚本的结果代替。

### PR 基线复验

CI 从 PR 事件读取源分支短名、base 和 head，使用目标提交的元门禁。只检查 PR 引入的非合并提交（按 Git 亲本判断），不追查目标分支历史、标签或主线推送。分支须为单斜杠的 `类型/主题`，主题用小写英文字母和数字，至少一个字母，词间单个连字符。标题须为 `类型(范围): 摘要`，范围可省略，填写时不能全空白，允许在冒号前加 `!`，冒号与摘要间留一个空格。治理前缀仍按[受保护路径](control-partition.md)的原规则检查。类型和示例见[贡献指南](../CONTRIBUTING.md#创建分支)。

本地开发可先在可信工作树运行 `python3 -I -B scripts/meta_gate.py --repo . --base origin/main --head HEAD --branch "$(git branch --show-current)"` 快检。复验 PR 时使用下面的目标版本命令。

从仓库根目录用 Bash 运行。先核实并获取可信目标分支及候选提交。下例要求当前分支就是 PR 的源分支，`origin/main` 是最新目标，`HEAD` 为已提交的候选。使用 fork 时选上游仓库的目标引用。复验已有 PR 时先对照平台公布的两个完整提交号，不能把合并预览提交当成 head。缺少对象、引用过期或差异未提交时，先补齐再检查。Windows 可把 `python3` 换成 Python 3.12 的 `python`。

```bash
(
set -euo pipefail
PR_BASE_SHA="$(git rev-parse --verify 'refs/remotes/origin/main^{commit}')"
PR_HEAD_SHA="$(git rev-parse --verify 'HEAD^{commit}')"
GITHUB_WORKSPACE="$(git rev-parse --show-toplevel)"
printf 'base=%s head=%s\n' "$PR_BASE_SHA" "$PR_HEAD_SHA"
export PR_HEAD_REF="$(git branch --show-current)"
: "${PR_HEAD_REF:?Missing PR source branch}"
base_gate="$(mktemp)"
trap 'rm -f "$base_gate"' EXIT
git show "$PR_BASE_SHA:scripts/meta_gate.py" > "$base_gate"
test -s "$base_gate"
python3 -I -B "$base_gate" --repo "$GITHUB_WORKSPACE" --base "$PR_BASE_SHA" --head "$PR_HEAD_SHA"
)
```

本地短名须与 PR 的源分支一致。若在分离头检出中复验，将赋值行改为 `export PR_HEAD_REF=已核实的源分支短名`。该步骤与 [PR 工作流](../.github/workflows/skill-gate.yml) 使用同一段命令。仅当退出码为 0、范围与实际变更相符且报告 `META-GATE RESULT: PASS` 才算通过。混合治理和业务 Skill 的差异应报 `mixed_governance_and_skills`。目标版本负责判断改动，候选版本仍须在实际组合上运行完整质量检查。

### 核对实际测试版本

基线检查覆盖分支短名、提交标题与差异。质量测试要覆盖合入目标分支后的内容。GitHub 的 `pull_request` 作业默认检出合并预览。先对照日志里的检出提交、base、head 与本次评审版本。分支已分叉时，只测试候选 `HEAD` 无法覆盖组合结果。

需要本地复验已有 PR 时，**只在可丢弃的干净克隆中**使用下面的 Bash 命令。`origin` 指向目标仓库。先设置 `PR` 为编号，`base`、`head` 为上一步输出且已核实的两个完整提交号。命令会切换此克隆到分离头指针。预览缺失、任一亲本不符或命令失败时，停止并刷新基线、候选和检查结果。没有 PR 时可在本地预检，合并前仍须核对实际组合。

```bash
(
set -euo pipefail
[[ "$PR" =~ ^[1-9][0-9]*$ ]]
changes="$(git status --porcelain)"
test -z "$changes"
git fetch --no-tags origin "refs/pull/$PR/merge"
preview="$(git rev-parse --verify 'FETCH_HEAD^{commit}')"
test "$(git show -s --format=%P "$preview")" = "$base $head"
git switch --detach "$preview"
git rev-parse HEAD 'HEAD^{tree}'
)
```

### 完整质量检查

在隔离的 Python 3.12 环境中使用 Bash，预备 `curl`、`shasum` 及依赖和编码文件下载所需的网络。下面额外模拟主线清单导出，结果留在本次临时目录。请连同首尾括号一起运行。任一步失败会停止后续检查并返回非零退出码。未发现仓库级测试也算失败。

```bash
RUNNER_TEMP="$(mktemp -d)" || exit 1
(
set -euo pipefail
lock=skills/frontend-qa/ui-screenshot-comparator/requirements.lock.txt
if [[ ! -d "${lock%/*}" ]]; then lock=skills/frontend-qa/ui-screenshot-compare/requirements.lock.txt; fi
python3 -m pip install --disable-pip-version-check PyYAML==6.0.3 tiktoken==0.14.0 -r "$lock"
set -euo pipefail
export TIKTOKEN_CACHE_DIR="$RUNNER_TEMP/tiktoken"
mkdir "$TIKTOKEN_CACHE_DIR"
(
  cd "$TIKTOKEN_CACHE_DIR"
  url=https://openaipublic.blob.core.windows.net/encodings
  curl -fsS --max-time 120 "$url/o200k_base.tiktoken" -o fb374d419588a4632f3f557e76b4b70aebbca790
  curl -fsS --max-time 120 "$url/cl100k_base.tiktoken" -o 9b5ad71b2ce5302211f9c61530b329a4922fc6a4
  shasum -a 256 -c <<'SHA256'
446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d  fb374d419588a4632f3f557e76b4b70aebbca790
223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7  9b5ad71b2ce5302211f9c61530b329a4922fc6a4
SHA256
)
chmod 444 "$TIKTOKEN_CACHE_DIR"/*
chmod 555 "$TIKTOKEN_CACHE_DIR"
python3 -I -B scripts/skills_token_budget.py --check --json
python3 -B scripts/gate.py --strict --jobs 2 --timings
python3 -B - <<'PY'
import unittest
suite = unittest.defaultTestLoader.discover("tests")
if suite.countTestCases() == 0:
    raise SystemExit("No repository gate tests discovered")
raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
PY
bash tests/test_install.sh
shopt -s nullglob
for test_script in skills/*/*/tests/test_*.sh; do
  bash "$test_script"
done
python3 -I -B scripts/skill_contracts.py manifest > "$RUNNER_TEMP/skill-versions.json"
)
```

仅主线推送检查成功后，现有 `gate` 作业上传 `skill-versions`，内含 `skill-versions.json`。对照实际运行的提交核验 `source_commit`。清单只列规范名和目录指纹，不能作为安装、实际加载或评审结论。PR 和手动运行不上传。

CI 在同一台运行器上用 `--jobs 2` 并行执行独立的 Python 测试目录。每个目录仍在自己的进程中完整发现和运行。脚本测试、Node.js 测试与其余步骤保持原顺序。新增测试请隔离临时目录、端口和用户状态。省略该参数或用 `--jobs 1` 可串行复查。

`--timings` 把每个套件的墙钟耗时写入标准错误。并行区间重叠，比较总耗时请看整个门禁步骤。`gate.py --json` 仍只在标准输出写入原格式的报告。`gate.py --skip-tests` 可用于快速预览，跳过 Python 和 Node.js 测试执行，仍检查脚本语法。
