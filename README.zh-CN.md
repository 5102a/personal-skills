# personal-skills

[English](README.md) · **简体中文**

这里收录 22 个可跨项目复用的 Agent Skill，覆盖研发、协作、前端验收、Git 和写作。部分技能指令和描述使用中文。首次使用建议只安装一项，再确认客户端实际加载了什么。

[安装一个 Skill](#安装与跨设备同步) · [按任务选择](#按任务选择) · [查看清单](#技能清单) · [按角色核验](#按角色核验) · [贡献与安全](#贡献与安全)

**仅限显式调用。** `fast-forward-synchronizer` 和 `single-commit-rebaser` 会改变 Git 状态。无法确认客户端支持手动限制时，请将这两项留在扫描目录之外，需要时按路径读取。安装技能不代表授权修改仓库、发布或发送数据。

## 安装与跨设备同步

### 预览、安装和卸载一个 Skill

使用 Git 和 Bash。克隆到新目录，确认检出内容可信后，在仓库根目录逐步执行。清单应显示 22 个 `分类/名称` 条目。预览不写入客户端目录，也不测试软链权限。

```bash
git clone https://github.com/5102a/personal-skills.git
cd personal-skills
git rev-parse HEAD
bash scripts/install.sh --list
bash scripts/install.sh --dry-run --targets agents open-source-maintainer
```

仓库已通过 `.gitattributes` 强制 `*.sh` 以 LF 检出，默认 `core.autocrlf` 设置即可，`-c core.autocrlf=false` 不再是必需。在该属性加入之前已克隆的 Windows 仓库，工作树仍为 CRLF：重新克隆，或执行 `git rm --cached -r . && git reset --hard`，新属性才会生效。

记录 `git rev-parse HEAD` 输出的提交号。要固定版本，在干净的专用检出中用 `git switch --detach <commit>` 切换到已审阅的提交，再安装。保留检出目录，软链会随源码变化。换机器时重新检出同一提交并在新机器上安装。详见[固定版本和恢复步骤](docs/install.md)。

下一步将在 `~/.agents/skills` 建立目录软链。先确认目标客户端会读取该目录。只想试用时可在独立用户目录操作。看到 `[preserve]` 或 `Skip unknown skill` 时，即使退出码为 0 也应停下核对名称和归属。Windows 用户可参考[独立复制](#windows-无软链权限时)。

```bash
bash scripts/install.sh --targets agents open-source-maintainer
test -L "$HOME/.agents/skills/open-source-maintainer" && test "$HOME/.agents/skills/open-source-maintainer" -ef skills/engineering/open-source-maintainer
```

末行退出 0 表示 Bash 看到指向本仓对应目录的软链。重复安装同一链接会显示 `[skip]`。接下来[验收客户端](#验收客户端)。

**仅在需要撤销安装时**，从原检出预览卸载，确认每个待移除的链接后再执行第二条命令。移动或删除仓库前先卸载。

```bash
bash scripts/install.sh --dry-run --uninstall --targets agents open-source-maintainer
bash scripts/install.sh --uninstall --targets agents open-source-maintainer
```

只移除字面目标与所选源码路径一致的链接。普通文件、目录、无关链接和源文件保持原样。检查输出中的 `Unlinked` 或保留原因。遇到失效链接先用 `readlink` 检查目标并确认归属。

### Windows 无软链权限时

原生 Git Bash 需要目录软链权限。预览成功后，安装仍可能报 `Operation not permitted`。可以直接停止，或选择独立复制。只在 Git Bash 可见的模拟链接无法证明原生客户端能读取。请勿同时安装多个副本。

以下为 **Codex 的 PowerShell 示例**，使用 Git 和 Python 3.12。在仓库根目录逐步执行，先确认目标是当前客户端的用户技能目录。其他客户端按其实际扫描路径调整。已有同名目录时，复制会报错并保留原内容。

```powershell
$skillRoot = Join-Path $HOME '.agents'
$dest = Join-Path $skillRoot 'skills/open-source-maintainer'
python -I -B -c "import shutil,sys; shutil.copytree('skills/engineering/open-source-maintainer',sys.argv[1])" "$dest"
if ($LASTEXITCODE -ne 0) { throw "复制失败，请检查目标目录" }
git --no-pager diff --no-index --quiet --no-ext-diff --no-textconv -- skills/engineering/open-source-maintainer "$dest"
if ($LASTEXITCODE -ne 0) { throw "副本核对失败" }
python -I -B "$dest/scripts/assess.py" .
```

最后一条只读命令应输出 JSON，`local.incomplete` 为空。若复制中断或校验失败，先检查目录归属和差异，不要合并覆盖。副本不会随仓库更新，软链安装器也不会卸载副本。升级或停用时，确认归属后将自己的副本移出扫描目录。升级时重新复制并校验，确认新版本正常后再处理旧副本。

### 验收客户端

无论选择哪种方式，都应在目标客户端重新扫描或打开新会话，确认只有一个启用的 `open-source-maintainer` 并核对路径。找不到时先检查客户端实际读取的目录。停用后重新扫描，确认原路径已消失。文件一致和脚本可执行只验证包内容，自动触发效果需另测。

安装器的 `agents`、`claude`、`codex`、`trae` 分别写入 `~/.agents/skills`、`~/.claude/skills`、`~/.codex/skills`、`~/.trae/skills`。在实际工作目录检查用户和项目来源，核对[客户端扫描目录和调用限制](docs/install.md#客户端差异)。

更新受管副本时先固定已审阅的提交，核对完整目录。在新会话确认启用路径，分别验证点名请求和未点名请求。旧副本留在扫描范围外，验收后再处理。[升级验收步骤](docs/install.md#验收一次升级)

接入、角色隔离、离线对齐、冲突续接与退役可使用项目自带命令，详见[接入与同步命令](docs/connect-sync.md)。

## 按任务选择

| 当前任务 | 从这里开始 | 何时换入口 |
| --- | --- | --- |
| 需求还有关键取舍 | `requirements-clarifier` | 决定已定，写 RFC 或分解实施计划用 `technical-proposal-writer` |
| 实现与预期不符 | `design-reviewer` 对照需求和工程规范 | 复现不稳定或根因有多种解释时用 `bug-diagnostician` |
| 实现可独立验收的行为 | `test-first-developer` | 只评估是否需要抽象时用 `complexity-reviewer` |
| 多个会话同时推进 | `session-coordinator` 交接状态 | 在同一工作树编辑前用 `worktree-coordinator` 检查占用 |
| 按 AgentOS 选型规划 Orca 派工 | `agent-dispatch-coordinator` | 只查原会话接手情况用 `session-coordinator`，已受派执行者不再选型 |
| 给项目分阶段建质量保障体系 | `quality-assurance-coordinator` 从一个风险做试点，再复验和推广 | 仓库协作与防改闸体检用 `engineering-controls-auditor`，单个行为的测试先行开发用 `test-first-developer` |
| 任务反复返工 | `engineering-controls-auditor` 核查环境 | 能复现 Skill 漏判时用 `skill-evaluator`，确认缺少可复用能力后用 `custom-skill-creator` |

使用清单里的[规范名](docs/skill-naming.md#一眼看懂职责)安装、核验和点名调用。两个 Git 写操作入口仅在明确调用时使用。

## 技能清单

5 个分类决定文件位置。[分组](#按角色核验)按角色划分，可以跨分类。

### 1. `engineering/` — 工程方法论与多 Agent 协作
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`requirements-clarifier`](skills/engineering/requirements-clarifier/SKILL.md) | 需求、方案、架构动手前轻量压测对齐（Fast / Standard / Deep 三档） | `references/`, `assets/`, `scripts/` |
| [`bug-diagnostician`](skills/engineering/bug-diagnostician/SKILL.md) | 偶发故障、性能回归与多种可能根因的对照诊断 | `SKILL.md` |
| [`test-first-developer`](skills/engineering/test-first-developer/SKILL.md) | 测试驱动开发（TDD），按公开行为逐轮验证失败、实现和重构 | `SKILL.md` |
| [`complexity-reviewer`](skills/engineering/complexity-reviewer/SKILL.md) | 写码/重构前的 7 级极简实现决策阶梯，防止过度设计 | `SKILL.md` |
| [`semantic-decision-optimizer`](skills/engineering/semantic-decision-optimizer/SKILL.md) | 评估低风险语义判断，核对多 Skill 组合与反例，离线回放单选阈值。 | [System One MCP](skills/engineering/semantic-decision-optimizer/references/system-one.md) · [离线回放](skills/engineering/semantic-decision-optimizer/references/evaluation.md) · [组合选路](skills/engineering/semantic-decision-optimizer/references/routing.md) · [场景策略](skills/engineering/semantic-decision-optimizer/references/strategies.md) · [配对消融](skills/engineering/semantic-decision-optimizer/references/ablation.md) · [容差与候选集](skills/engineering/semantic-decision-optimizer/references/tolerance.md) |
| [`design-reviewer`](skills/engineering/design-reviewer/SKILL.md) | 审视方案与实现偏差 → 收敛最终态设计 → 落地并验证的完整闭环 | `SKILL.md` |
| [`worktree-coordinator`](skills/engineering/worktree-coordinator/SKILL.md) | 多 Agent 共享同一 worktree 时的文件/符号占用登记与冲突避让 | `scripts/`, `tests/` |
| [`session-coordinator`](skills/engineering/session-coordinator/SKILL.md) | 核对原项目会话、写入负责人和任务版本，区分已接手与已完成。 | [跨客户端交接](skills/engineering/session-coordinator/references/handoff.md) · `scripts/`、`tests/` |
| [`agent-dispatch-coordinator`](skills/engineering/agent-dispatch-coordinator/SKILL.md) | 核对准入与型号，拟定任务单，按回执验收后再登记实绩。 | [派发指南](skills/engineering/agent-dispatch-coordinator/references/dispatch.md) · [任务单](skills/engineering/agent-dispatch-coordinator/assets/templates/spec.md) · [回执](skills/engineering/agent-dispatch-coordinator/assets/templates/receipt.md) |
| [`open-source-maintainer`](skills/engineering/open-source-maintainer/SKILL.md) | Open Source Maintainer，开源项目 SDLC 体检、文档与治理、审查合码、CI、发布维护和公开准入 | `SKILL.md` + [分场景指南与离线体检](skills/engineering/open-source-maintainer/references/project-assessment.md) |
| [`quality-assurance-coordinator`](skills/engineering/quality-assurance-coordinator/SKILL.md) | 从一项风险试点，评估是否值得推广。核对有效结论、额外等待和成本。 | [设计基线](skills/engineering/quality-assurance-coordinator/references/quality-model.md) · [项目示例](skills/engineering/quality-assurance-coordinator/references/examples.md) · [覆盖口径](skills/engineering/quality-assurance-coordinator/references/coverage.md) · [PR 门禁引入](skills/engineering/quality-assurance-coordinator/references/pr-gates.md) · [运行复盘](skills/engineering/quality-assurance-coordinator/references/pr-runs.md) |
| [`engineering-controls-auditor`](skills/engineering/engineering-controls-auditor/SKILL.md) | 新项目构建或存量项目改造 AI-Native 工程控制系统：只读体检、最小核心落地、痛点触发升级、实测探针（指导 SOP，需因地制宜） | `references/`, `assets/` |

### 2. `frontend-qa/` — 前端规范、性能与视觉验收
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`js-ts-reviewer`](skills/frontend-qa/js-ts-reviewer/SKILL.md) | JavaScript / TypeScript 编写、重构、类型建模与低耦合代码评审规范 | `SKILL.md` |
| [`web-performance-optimizer`](skills/frontend-qa/web-performance-optimizer/SKILL.md) | Web 性能基线采集 → 优化实现 → 对比验证的端到端闭环 | `scripts/`, `references/`, `assets/`, `tests/` |
| [`ui-screenshot-comparator`](skills/frontend-qa/ui-screenshot-comparator/SKILL.md) | 对同一 UI 状态的两张截图执行原子级样式差异验收 | `scripts/`, `references/`, `assets/`, `tests/` |

### 3. `git-workflow/` — Git 工作流与防错
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`single-commit-rebaser`](skills/git-workflow/single-commit-rebaser/SKILL.md) | 带本地备份 ref 与脏工作区保护的单提交 rebase 流程。**仅限显式调用。** | `SKILL.md` |
| [`fast-forward-synchronizer`](skills/git-workflow/fast-forward-synchronizer/SKILL.md) | 保护未提交改动的前提下按配置的上游安全快进同步。**仅限显式调用。** | `tests/` |
| [`worktree-change-classifier`](skills/git-workflow/worktree-change-classifier/SKILL.md) | 只读分桶并核对待审、冲突及已有暂存，按需导出 NUL 字面路径清单 | `scripts/`, `tests/` |

### 4. `writing/` — 技术方案与协作写作
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`technical-proposal-writer`](skills/writing/technical-proposal-writer/SKILL.md) | 通用技术方案、架构设计、RFC / ADR 与实施计划编写及自审 | `references/` |
| [`workplace-writer`](skills/writing/workplace-writer/SKILL.md) | 一线工程协作写作风格基线（直接、平实、证据匹配、分场景表达） | `SKILL.md` |

### 5. `meta/` — Skill 元能力与自身治理
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`custom-skill-creator`](skills/meta/custom-skill-creator/SKILL.md) | 将口头 SOP 沉淀为渐进式披露、去耦合、可移植 Skill 的元技能 | `references/`, `assets/`, `scripts/`, `requirements.txt` |
| [`skill-evaluator`](skills/meta/skill-evaluator/SKILL.md) | 核对版本与实际加载，按同一任务比较纠正、返工和费用，跟踪现场复验与复发。 | [观察与复验](skills/meta/skill-evaluator/references/observations.md) · `scripts/`, `tests/` |

遇到 Skill 漏检、误报或越界时，使用[技能效果评测](skills/meta/skill-evaluator/SKILL.md)固定验收条件并记录脱敏回执。证据留在本地，对外示例先脱敏。

## 其他安装范围

以下示例按需选择，建议先加 `--dry-run` 预览。整库和 Git 分类都包含两个手动入口。客户端扫描多个目录时要避免重复安装。

```bash
# 安装全部 Skill 到 ~/.agents/skills（默认使用扁平软链）
./scripts/install.sh

# 按分类安装到多个客户端
./scripts/install.sh --targets agents,claude,codex --category engineering,git-workflow

# 仅安装指定 Skill
./scripts/install.sh --targets agents,codex requirements-clarifier complexity-reviewer js-ts-reviewer
```

## 按角色核验

核验脚本只读。请在虚拟环境中使用 Python 3.12 和 PyYAML 6.0.3，必要时以 `python` 代替 `python3`。第一条命令在当前环境安装依赖。

```bash
python3 -m pip install PyYAML==6.0.3
python3 -B scripts/skill_profiles.py --skill open-source-maintainer --installed "$HOME/.agents/skills"
```

单项通过应返回 `count` 为 1 和 `version` 指纹。入口缺失或版本指纹不符返回 2。指纹不计隐藏文件、`__pycache__` 等缓存目录、日志和技能内部的软链。先核对提交号、换行和本地修改。安装中断后逐项检查，只补装缺失的入口。

共享目录可先选 `personal` 两项。研发目录按需加 `engineering`、`coordination`、`frontend`、`governance` 或 `maintainer`。`manual-git` 仅限明确调用。完整分组见[分组清单](scripts/skill_profiles.py)。第一条命令列出两组，第二条只适用于预期仅安装 `personal` 两项本库技能的目录。

```bash
python3 -B scripts/skill_profiles.py --profile personal --profile engineering
python3 -B scripts/skill_profiles.py --profile personal --installed ~/.agents/skills --exact
```

重复 `--skill` 或 `--profile` 取并集，两种不能混用，都省略时列出全部。核验逐项比较技能的版本指纹。`--exact` 还会拒绝其他本库入口，包括同名别名和旧名副本。**整库安装**后可执行 `python3 -B scripts/skill_eval.py --installed ~/.agents/skills` 核对 22 项版本并输出选路题包。上述检查不修改安装目录。

### 核对项目技能版本

[项目指引](AGENTS.md) 链接到四项固定版本。用 Python 3.12 和 PyYAML 离线比较，无需客户端安装。可在干净 Git 检出中导出完整清单到新文件，也可从主线推送成功的 `skill-versions` 产物取得 `skill-versions.json`。使用前对照可信运行核验 `source_commit`。

```bash
python -I -B scripts/skill_contracts.py manifest > skill-versions.json
python -I -B scripts/skill_contracts.py impact .
python -I -B scripts/skill_contracts.py impact --manifest skill-versions.json . .harness/skills.json
```

可传一个或多个项目根目录或契约文件。最后一条用两种入口核对同一项目。结果按输入顺序从 1 编号。`aligned` 仅表示指纹一致，客户端加载另验。`changed` 时按 `add`、`update`、`missing_source` 核对缺项、变更或上游缺失，再决定是否更新固定版本。`missing_contract` 需恢复契约，`invalid` 需修正内容或引用。全部一致退出 0，有待办退出 1，来源或用法错误退出 2。比较过程不执行下游代码、不写入项目。

## 目录结构

```text
personal-skills/
├── README.md
├── README.zh-CN.md
├── docs/
│   ├── skill-naming.md           # 规范名与目录约定
│   ├── install.md                # 固定版本、跨机安装与恢复
│   ├── admission-gate.md         # 分类与准入规范
│   ├── control-partition.md      # 治理边界与风险分级
│   ├── connect-sync.md           # 接入、同步与状态命令
│   ├── skill-evals.md            # 代表性 Skill 行为评测
│   ├── skills-dedup.md           # 查重、合并与复用离线内核
│   ├── skills-learn.md           # 体验采集、分流与准入离线内核
│   ├── skills-lifecycle.md       # 离线 Skill 生命周期治理内核
│   ├── skills-token-budget.md    # Skill Token 预算口径、基线与阈值
│   └── skills-routing.md         # 选路快照、盲评与故障定位规则
├── scripts/
│   ├── skill_eval.py             # 选路盲评、答卷校验与安装指纹检查
│   ├── skills_routing.py         # 离线选路快照、盲评评分与遗漏定位
│   ├── skill_profiles.py         # 分组清单与安装范围核验
│   ├── benchmark.py              # 两个本地快照的成对 CLI 对照
│   ├── skills_dedup.py           # ADMIT-02 查重、合并与更新离线内核
│   ├── skills_lifecycle.py       # 离线生命周期治理 CLI
│   ├── gate.py                   # Skill 准入门禁（结构、脱耦、可执行）
│   ├── meta_gate.py              # PR 治理边界检查
│   ├── skills_cli.py             # 项目内接入、同步与状态 CLI
│   ├── skills_learn.py           # 体验采集、分流、准入与导出扫描
│   ├── skills_token_budget.py    # 只读 Skill Token 预算测量（KR2.2）
│   └── install.sh                # 按全量 / 分类 / 名称一键软链安装脚本
├── tests/                       # 门禁与安装器回归测试
├── .github/workflows/
│   └── skill-gate.yml            # CI 准入门禁流水线
└── skills/
    └── <category>/
        └── <skill-name>/
            ├── SKILL.md          # 必需：YAML frontmatter (name, description) 与核心指令
            ├── references/       # 可选：补充规范、协议与检查清单
            ├── scripts/          # 可选：可复用的确定性脚本与单测
            └── assets/           # 可选：模板或静态资源
```

## 质量准入门禁

在仓库根目录按[本地门禁指南](docs/admission-gate.md#三本地运行门禁)准备 Python 3.12、Bash 和 Node.js 22。复验 PR 时先做[可信基线检查](docs/admission-gate.md#pr-基线复验)，核对[实际测试版本](docs/admission-gate.md#核对实际测试版本)，再执行[完整质量检查](docs/admission-gate.md#完整质量检查)。

确认检出可信后，在干净的虚拟环境中执行以下命令。

```bash
python3 -m pip install PyYAML==6.0.3 -r skills/frontend-qa/ui-screenshot-comparator/requirements.lock.txt
python3 -B scripts/gate.py --strict --jobs 2 --timings
```

严格门禁覆盖结构、敏感内容特征、脚本语法、关键 CLI 和 Skill 内 Python、Node.js 测试。CI 在同一运行器上用 `--jobs 2 --timings` 记录套件耗时。仓库级回归、安装器与 Bash 测试单独运行。行为验收见[行为评测](docs/skill-evals.md)。

如需在本地额外拦截专有敏感词（不暴露到远程仓库），可在仓库根目录创建 `.gate-denylist.local.txt`（已加入 `.gitignore`，每行一条正则），`gate.py` 会自动加载校验。

离线[体验采集与准入内核](docs/skills-learn.md)（`scripts/skills_learn.py`）覆盖合成样例的采集、去重、通用/项目分流、待移交、五项准入、敏感标记脱敏与导出扫描。回归测试命令：`python -B -m unittest discover -s tests -p 'test_skills_learn.py'`。它只读取显式 manifest，不扫描真实会话、客户端或安装目录；真实会话验收仍待完成。

## 验证实际收益

[行为评测与基准](docs/skill-evals.md)给出离线盲评、三组对照和完整 CLI 复测方法。在隔离环境中分别验证选路、实际加载和执行行为。无法观测的项目记未知。

[选路快照与遗漏定位](docs/skills-routing.md)说明离线题包快照、fail-closed 盲评阈值、LOOP-01 六类故障归因与幂等近邻误触发回归台账。

- 只查看会话时，使用 `list_active_sessions.sh --read-only` 避免自动回收过期记录。
- 只读分桶使用 `bucket.py REPO`，未明确的路径留在待审桶。
- 截图工具添加 `--summary` 即可返回简短回执和完整报告指纹，仍生成全套磁盘产物。
- 经授权登记的任务用 `evidence.py stats --paired-only` 对照，缺陷回放记录不充当真实任务分母。
- 使用 `scripts/skills_dedup.py` 在合成清单上离线完成同义合并、同名异义区分与已有步骤扩充，见[查重与复用](docs/skills-dedup.md)。
- [Skill 生命周期治理](docs/skills-lifecycle.md)覆盖候选回归拦截、隔离对比、分发状态、复发纠正与合并/退役决策，使用离线合成数据。
- [Skill Token 预算测量](docs/skills-token-budget.md)（`scripts/skills_token_budget.py`）用固定离线 `tiktoken` 口径统计常驻 description、SKILL.md 与 references；`--check` 只按主口径 `o200k_base` 判定常驻上限，`cl100k_base` 作为附注并列报告，不混用口径。

## 平台支持矩阵

[截图工具锁定依赖](skills/frontend-qa/ui-screenshot-comparator/requirements.lock.txt)请使用 Python 3.12，其中固定的 SciPy 版本最低要求 3.12。下表列出工具支持范围，未逐平台运行 CI。

| 平台 | 质量门禁 (`scripts/gate.py`) | Skill 软链安装 (`scripts/install.sh`) | `ui-screenshot-comparator` | `web-performance-optimizer` | `worktree-coordinator` / `session-coordinator` |
| --- | --- | --- | --- | --- | --- |
| **macOS** | 支持 | 支持 | 支持 (Python 3.11+) | 支持 (Node 18+ & Playwright) | 支持 |
| **Linux** | 支持 | 支持 | 支持 (Python 3.11+) | 支持 (Node 18+ & Playwright) | 支持 |
| **Windows (WSL)** | 支持 | 支持 | 支持 | 支持 | 支持 |
| **Windows 原生** | 支持 Python 门禁（优先用 Git Bash 校验 `.sh`） | 需要原生软链权限，可[独立复制](#windows-无软链权限时) | 支持 | 支持 | 占用表使用原生 Python `msvcrt` 文件锁，会话脚本需要 Git Bash |

## 贡献与安全

- 先查已有 [Issue](https://github.com/5102a/personal-skills/issues) 与 [PR](https://github.com/5102a/personal-skills/pulls)。反馈时附脱敏示例、提交号、预期和实际结果。提案、复验和 PR 约定见[贡献指南](CONTRIBUTING.md)，另见[行为准则](CODE_OF_CONDUCT.md)。
- 脚本按本机权限运行，先审查代码和输入。请勿公开凭据、个人路径、内部域名和原始日志。
- 漏洞和凭据泄露请按[安全政策](SECURITY.md)私密上报。安全维护仅覆盖最新的 `main`。

## 方法来源

疑难诊断、测试先行、分开评审需求和工程质量等做法参考了 [Matt Pocock 的 Skills](https://github.com/mattpocock/skills) 和 [AI Hero 的任务导航](https://www.aihero.dev/skills)。本库按自己的授权边界、门禁和验收方式编写。

## 第三方名称与商标声明

本仓库文档中提及的第三方产品、工具与服务名称（包括但不限于 Claude Code、Codex、OpenCode、Trae、GitHub、Playwright、Figma、React、Webpack、Rspack 等）均归其各自所有者所有，仅用于兼容性与技术场景说明，不代表任何官方背书或关联关系。

## License

本项目基于 [MIT License](LICENSE) 开源。
