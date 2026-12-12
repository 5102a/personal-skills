# personal-skills

这里收录 19 个可跨项目复用的 Agent Skill，覆盖研发、协作、前端验收和写作。使用前请核对[客户端扫描目录和调用限制](docs/install.md#客户端差异)。

首次使用可先[固定一个提交并安装单个 Skill](docs/install.md)，已有安装可直接[核验版本](docs/install.md#只读核验)或[升级与回退](docs/install.md#升级回退和卸载)。

## 按任务选择

| 当前任务 | 从这里开始 | 何时换入口 |
| --- | --- | --- |
| 需求还有关键取舍 | `requirements-clarifier` | 决定已定，写 RFC 或分解实施计划用 `technical-proposal-writer` |
| 实现与预期不符 | `design-reviewer` 对照需求和工程规范 | 复现不稳定或根因有多种解释时用 `bug-diagnostician` |
| 实现可独立验收的行为 | `test-first-developer` | 只评估是否需要抽象时用 `complexity-reviewer` |
| 多个会话同时推进 | `session-coordinator` 交接状态 | 在同一工作树编辑前用 `worktree-coordinator` 检查占用 |
| 任务反复返工 | `engineering-controls-auditor` 核查环境 | 能复现 Skill 漏判时用 `skill-evaluator`，确认缺少可复用能力后用 `custom-skill-creator` |

名称统一为“对象 + 职责”，见[命名规则和旧名迁移表](docs/skill-naming.md)。安装脚本接受旧名，客户端点名调用请使用新名。已有链接请按迁移表处理。两个 Git 写操作入口仅在明确调用时使用。

## 目录结构

```text
personal-skills/
├── README.md
├── docs/
│   ├── install.md                # 固定版本、跨机安装与回退
│   ├── admission-gate.md         # 分类与准入规范
│   ├── control-partition.md      # 治理边界与风险分级
│   └── skill-evals.md            # 代表性 Skill 行为评测
├── scripts/
│   ├── skill_eval.py             # 选路盲评、答卷校验与安装指纹检查
│   ├── skill_profiles.py       # 分组清单与安装范围核验
│   ├── benchmark.py              # 两个本地快照的成对 CLI 对照
│   ├── gate.py                   # Skill 准入门禁（结构、脱耦、可执行）
│   ├── meta_gate.py              # PR 治理边界检查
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

## 分类与 Skill 清单（5 大类 · 19 个）

### 1. `engineering/` — 工程方法论与多 Agent 协作
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`requirements-clarifier`](skills/engineering/requirements-clarifier/SKILL.md) | 需求、方案、架构动手前轻量压测对齐（Fast / Standard / Deep 三档） | `references/`, `assets/`, `scripts/` |
| [`bug-diagnostician`](skills/engineering/bug-diagnostician/SKILL.md) | 偶发故障、性能回归与多种可能根因的对照诊断 | `SKILL.md` |
| [`test-first-developer`](skills/engineering/test-first-developer/SKILL.md) | 测试驱动开发（TDD），按公开行为逐轮验证失败、实现和重构 | `SKILL.md` |
| [`complexity-reviewer`](skills/engineering/complexity-reviewer/SKILL.md) | 写码/重构前的 7 级极简实现决策阶梯，防止过度设计 | `SKILL.md` |
| [`design-reviewer`](skills/engineering/design-reviewer/SKILL.md) | 审视方案与实现偏差 → 收敛最终态设计 → 落地并验证的完整闭环 | `SKILL.md` |
| [`worktree-coordinator`](skills/engineering/worktree-coordinator/SKILL.md) | 多 Agent 共享同一 worktree 时的文件/符号占用登记与冲突避让 | `scripts/`, `tests/` |
| [`session-coordinator`](skills/engineering/session-coordinator/SKILL.md) | 跨并行 Agent 会话共享上下文、查看活跃会话与交接（handoff） | `scripts/`, `tests/` |
| [`open-source-maintainer`](skills/engineering/open-source-maintainer/SKILL.md) | Open Source Maintainer，开源项目 SDLC 体检、文档与治理、审查合码、CI、发布维护和公开准入 | `SKILL.md` + [分场景指南与离线体检](skills/engineering/open-source-maintainer/references/project-assessment.md) |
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
| [`single-commit-rebaser`](skills/git-workflow/single-commit-rebaser/SKILL.md) | 带本地备份 ref 与脏工作区保护的单提交 rebase 流程 | `SKILL.md` |
| [`fast-forward-synchronizer`](skills/git-workflow/fast-forward-synchronizer/SKILL.md) | 保护未提交改动的前提下安全快进同步主分支 | `tests/` |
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
| [`skill-evaluator`](skills/meta/skill-evaluator/SKILL.md) | 将实际使用反馈转为版本对照、回归与真实复验 | `scripts/`, `tests/` |

遇到 Skill 漏检、误报或越界时，使用 [技能效果评测](skills/meta/skill-evaluator/SKILL.md) 冻结验收并记录脱敏回执。

## 安装与跨设备同步

从受信任的仓库根目录开始。第一个示例仅安装开源维护 Skill 到 `~/.agents/skills`。请先确认目标客户端会读取该目录。只想试用时可在独立用户目录操作。

### 预览、安装和卸载一个 Skill

在 Bash 中逐步执行。预览不写入目录，也不测试软链权限。看到 `[preserve]` 请先核对同名内容的来源，安装器会保留它。

```bash
bash scripts/install.sh --dry-run --targets agents open-source-maintainer
bash scripts/install.sh --targets agents open-source-maintainer
test -L "$HOME/.agents/skills/open-source-maintainer" && test "$HOME/.agents/skills/open-source-maintainer" -ef skills/engineering/open-source-maintainer
```

末行退出 0 表示 Bash 看到指向本仓对应目录的软链。重复安装同一链接会显示 `[skip]`。更新仓库后链接指向新内容。接下来[验收客户端](#验收客户端)。

**仅在需要撤销安装时**执行以下两条命令。移动或删除仓库前，先在原位置按名卸载。

```bash
bash scripts/install.sh --dry-run --uninstall --targets agents open-source-maintainer
bash scripts/install.sh --uninstall --targets agents open-source-maintainer
```

只会移除目标路径与本次选择一致的软链，保留源目录、其他 Skill、普通文件和目录。检查输出中的 `Unlinked` 或保留原因。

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

### 其他安装范围

```bash
# 查看全部可用分类与 Skill
./scripts/install.sh --list

# 安装全部 Skill 到 ~/.agents/skills（默认扁平软链，兼容主流客户端）
./scripts/install.sh

# 按分类安装到多个客户端
./scripts/install.sh --targets agents,claude,codex --category engineering,git-workflow

# 仅安装指定 Skill
./scripts/install.sh --targets agents,codex requirements-clarifier complexity-reviewer js-ts-reviewer
```

整库安装后，可执行 `python3 -B scripts/skill_eval.py --installed ~/.agents/skills` 核对所有入口和内容版本。只验证目录，实际触发须在目标客户端确认。脚本不修改安装目录。

### 按角色核验

共享目录可先选 `personal` 两项。研发目录按需加 `engineering`、`coordination`、`frontend`、`governance` 或 `maintainer`。`manual-git` 仅限明确调用，无法核实宿主支持时保留为按路径读取的本地工具。完整分组见 [分组清单](scripts/skill_profiles.py)。

```bash
python3 -B scripts/skill_profiles.py --profile personal --profile engineering
python3 -B scripts/skill_profiles.py --profile personal --installed ~/.agents/skills --exact
```

只检查一个入口时，用 `--skill open-source-maintainer` 代替 `--profile personal`。重复同类选择器会取并集，两种都省略时列出全部。安装核验只读，逐项比较完整技能的版本指纹。`--exact` 还核对该目录的其他一级入口是否意外暴露本仓库技能，包括同名别名和遗留的旧名副本。客户端会合并多个来源时，还要在各自的实际工作目录检查最终可见列表。

## 质量准入门禁

在仓库根目录按[本地门禁指南](docs/admission-gate.md#三本地运行门禁)准备 Python 3.12、Bash 和 Node.js 22。复验 PR 时先做[可信基线检查](docs/admission-gate.md#pr-基线复验)，核对[实际测试版本](docs/admission-gate.md#核对实际测试版本)，再执行[完整质量检查](docs/admission-gate.md#完整质量检查)。

`python3 -B scripts/gate.py --strict` 覆盖结构、敏感内容特征、脚本语法、关键 CLI 和 Skill 内 Python、Node.js 测试。CI 在同一运行器上用 `--jobs 2 --timings` 记录套件耗时。仓库级回归、安装器与 Bash 测试单独运行。行为验收见[行为评测](docs/skill-evals.md)。

如需在本地额外拦截专有敏感词（不暴露到远程仓库），可在仓库根目录创建 `.gate-denylist.local.txt`（已加入 `.gitignore`，每行一条正则），`gate.py` 会自动加载校验。

## 验证实际收益

[行为评测与基准](docs/skill-evals.md)给出离线盲评、三组对照和完整 CLI 复测方法。可在隔离环境中按任务选择以下入口。

- 只查看会话时，使用 `list_active_sessions.sh --read-only`，保留原自动回收模式。
- 只读分桶使用 `bucket.py REPO`，未明确的路径留在待审桶。
- 截图工具添加 `--summary` 即可返回简短回执和完整报告指纹，磁盘产物保持不变。
- 经授权登记的任务用 `evidence.py stats --paired-only` 对照，缺陷回放记录不充当真实任务分母。

## 方法来源

疑难诊断、测试先行、分开评审需求和工程质量等做法参考了 [Matt Pocock 的 Skills](https://github.com/mattpocock/skills) 和 [AI Hero 的任务导航](https://www.aihero.dev/skills)。本库按自己的授权边界、门禁和验收方式编写。

## 平台支持矩阵

| 平台 | 质量门禁 (`scripts/gate.py`) | Skill 软链安装 (`scripts/install.sh`) | `ui-screenshot-comparator` | `web-performance-optimizer` | `worktree-coordinator` / `session-coordinator` |
| --- | --- | --- | --- | --- | --- |
| **macOS** | 完整支持 | 完整支持 | 完整支持 (Python 3.11+) | 完整支持 (Node 18+ & Playwright) | 完整支持 |
| **Linux** | 完整支持 | 完整支持 | 完整支持 (Python 3.11+) | 完整支持 (Node 18+ & Playwright) | 完整支持 |
| **Windows (WSL)** | 完整支持 | 完整支持 | 完整支持 | 完整支持 | 完整支持 |
| **Windows 原生** | 支持 Python 门禁（优先用 Git Bash 校验 `.sh`） | 需要原生软链权限，可[独立复制](#windows-无软链权限时) | 完整支持 | 完整支持 | 占用表使用原生 Python `msvcrt` 文件锁，会话脚本需要 Git Bash |

## 第三方名称与商标声明

本仓库文档中提及的第三方产品、工具与服务名称（包括但不限于 Claude Code、Codex、OpenCode、Trae、GitHub、Playwright、Figma、React、Webpack、Rspack 等）均归其各自所有者所有，仅用于兼容性与技术场景说明，不代表任何官方背书或关联关系。

## 贡献与安全

- 反馈问题、提出需求、跟进复验与 PR 约定见 [`CONTRIBUTING.md`](CONTRIBUTING.md)
- 行为准则见 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
- 安全漏洞私密上报方式见 [`SECURITY.md`](SECURITY.md)

## License

本项目基于 [MIT License](LICENSE) 开源。
