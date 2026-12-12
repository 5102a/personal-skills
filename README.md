# personal-skills

个人通用 Agent Skills 沉淀仓库，聚焦**跨项目、跨设备、零业务耦合**的高频研发与协作工作流，配套细分分类体系与自动化质量准入门禁，适用于 Claude Code、Codex、OpenCode、Trae 等主流 Agent 客户端。

## 目录结构

```text
personal-skills/
├── README.md
├── docs/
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

## 分类与 Skill 清单（5 大类 · 17 个）

### 1. `engineering/` — 工程方法论与多 Agent 协作
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`grill`](skills/engineering/grill/SKILL.md) | 需求、方案、架构动手前轻量压测对齐（Fast / Standard / Deep 三档） | `references/`, `assets/`, `scripts/` |
| [`yagni-ladder`](skills/engineering/yagni-ladder/SKILL.md) | 写码/重构前的 7 级极简实现决策阶梯，防止过度设计 | `SKILL.md` |
| [`design-audit-implement`](skills/engineering/design-audit-implement/SKILL.md) | 审视方案与实现偏差 → 收敛最终态设计 → 落地并验证的完整闭环 | `SKILL.md` |
| [`agent-collaboration`](skills/engineering/agent-collaboration/SKILL.md) | 多 Agent 共享同一 worktree 时的文件/符号占用登记与冲突避让 | `scripts/`, `tests/` |
| [`session-coordination`](skills/engineering/session-coordination/SKILL.md) | 跨并行 Agent 会话共享上下文、查看活跃会话与交接（handoff） | `scripts/`, `tests/` |
| [`project-open-source-gate`](skills/engineering/project-open-source-gate/SKILL.md) | Open Source Maintainer，开源项目 SDLC 体检、文档与治理、审查合码、CI、发布维护和公开准入 | `SKILL.md` + [分场景指南与离线体检](skills/engineering/project-open-source-gate/references/project-assessment.md) |
| [`ai-native-engineering-control`](skills/engineering/ai-native-engineering-control/SKILL.md) | 新项目构建或存量项目改造 AI-Native 工程控制系统：只读体检、最小核心落地、痛点触发升级、实测探针（指导 SOP，需因地制宜） | `references/`, `assets/` |

### 2. `frontend-qa/` — 前端规范、性能与视觉验收
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`js-ts-coding-guidelines`](skills/frontend-qa/js-ts-coding-guidelines/SKILL.md) | JavaScript / TypeScript 编写、重构、类型建模与低耦合代码评审规范 | `SKILL.md` |
| [`browser-perf-optimization`](skills/frontend-qa/browser-perf-optimization/SKILL.md) | Web 性能基线采集 → 优化实现 → 对比验证的端到端闭环 | `scripts/`, `references/`, `assets/`, `tests/` |
| [`ui-screenshot-compare`](skills/frontend-qa/ui-screenshot-compare/SKILL.md) | 对同一 UI 状态的两张截图执行原子级样式差异验收 | `scripts/`, `references/`, `assets/`, `tests/` |

### 3. `git-workflow/` — Git 工作流与防错
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`single-commit-rebase`](skills/git-workflow/single-commit-rebase/SKILL.md) | 带本地备份 ref 与脏工作区保护的单提交 rebase 流程 | `SKILL.md` |
| [`safe-git-fast-forward-sync`](skills/git-workflow/safe-git-fast-forward-sync/SKILL.md) | 保护未提交改动的前提下安全快进同步主分支 | `tests/` |
| [`git-dirty-worktree-bucketing`](skills/git-workflow/git-dirty-worktree-bucketing/SKILL.md) | 只读分桶并核对待审、冲突及已有暂存，按需导出 NUL 字面路径清单 | `scripts/`, `tests/` |

### 4. `writing/` — 技术方案与协作写作
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`technical-proposal-writing`](skills/writing/technical-proposal-writing/SKILL.md) | 通用技术方案、架构设计、RFC / ADR 与实施计划编写及自审 | `references/` |
| [`work-writing-style`](skills/writing/work-writing-style/SKILL.md) | 一线工程协作写作风格基线（直接、平实、证据匹配、分场景表达） | `SKILL.md` |

### 5. `meta/` — Skill 元能力与自身治理
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`custom-skill-creator`](skills/meta/custom-skill-creator/SKILL.md) | 将口头 SOP 沉淀为渐进式披露、去耦合、可移植 Skill 的元技能 | `references/`, `assets/`, `scripts/`, `requirements.txt` |
| [`skill-evolution`](skills/meta/skill-evolution/SKILL.md) | 将实际使用反馈转为版本对照、回归与真实复验 | `scripts/`, `tests/` |

遇到 Skill 漏检、误报或越界时，使用 [Skill 自我演进](skills/meta/skill-evolution/SKILL.md) 冻结验收并记录脱敏回执。

## 安装与跨设备同步

```bash
# 查看全部可用分类与 Skill
./scripts/install.sh --list

# 安装全部 Skill 到 ~/.agents/skills（默认扁平软链，兼容主流客户端）
./scripts/install.sh

# 按分类安装到多个客户端
./scripts/install.sh --targets agents,claude,codex --category engineering,git-workflow

# 仅安装指定 Skill
./scripts/install.sh --targets agents,codex grill yagni-ladder js-ts-coding-guidelines
```

Windows 原生 Git Bash 安装需要创建目录软链接的权限。权限不足时安装失败。安装器会保留普通文件、普通目录及指向仓库外的同名链接。

整库安装后，可执行 `python3 -B scripts/skill_eval.py --installed ~/.agents/skills` 核对所有入口和内容版本。只验证目录，实际触发须在目标客户端确认。脚本不修改安装目录。

### 按角色核验

共享目录可先选 `personal` 两项。研发目录按需加 `engineering`、`coordination`、`frontend`、`governance` 或 `maintainer`。`manual-git` 仅限明确调用，无法核实宿主支持时保留为按路径读取的本地工具。完整分组见 [分组清单](scripts/skill_profiles.py)。

```bash
python3 -B scripts/skill_profiles.py --profile personal --profile engineering
python3 -B scripts/skill_profiles.py --profile personal --installed ~/.agents/skills --exact
```

重复 `--profile` 会取并集，省略时列出全部。安装核验只读，逐项比较完整技能的版本指纹。`--exact` 还核对该目录的其他一级入口是否意外暴露本仓库技能，包括同名别名。客户端会合并多个来源时，还要在各自的实际工作目录检查最终可见列表。

## 质量准入门禁

在仓库根目录使用 Python 3.12、Bash 和 Node.js 22，安装 CI 使用的依赖并运行以下检查。Windows 上可将 `python3` 换成 Python 3.12 的 `python`，软链安装测试需要支持 POSIX 软链的 Bash 环境。

```bash
python3 -m pip install PyYAML==6.0.3 -r skills/frontend-qa/ui-screenshot-compare/requirements.lock.txt
python3 -B scripts/gate.py --strict
python3 -B -m unittest discover -s tests -p 'test_*.py'
bash tests/test_install.sh
bash -ec 'shopt -s nullglob; for script in skills/*/*/tests/test_*.sh; do bash "$script"; done'
```

`gate.py` 检查 Skill 结构、敏感内容特征、脚本语法、关键 CLI 和 Skill 内 Python、Node.js 单测。仓库级回归与 Bash 测试单独运行。CI 还使用目标分支的元门禁检查 PR 实际提交的变更。详见[准入规范](docs/admission-gate.md)和[行为评测](docs/skill-evals.md)。

如需在本地额外拦截专有敏感词（不暴露到远程仓库），可在仓库根目录创建 `.gate-denylist.local.txt`（已加入 `.gitignore`，每行一条正则），`gate.py` 会自动加载校验。

## 验证实际收益

[行为评测与基准](docs/skill-evals.md)给出离线盲评、三组对照和完整 CLI 复测方法。可在隔离环境中按任务选择以下入口。

- 只查看会话时，使用 `list_active_sessions.sh --read-only`，保留原自动回收模式。
- 只读分桶使用 `bucket.py REPO`，未明确的路径留在待审桶。
- 截图工具添加 `--summary` 即可返回简短回执和完整报告指纹，磁盘产物保持不变。
- 经授权登记的任务用 `evidence.py stats --paired-only` 对照，缺陷回放记录不充当真实任务分母。

## 平台支持矩阵

| 平台 | 质量门禁 (`scripts/gate.py`) | Skill 软链安装 (`scripts/install.sh`) | `ui-screenshot-compare` | `browser-perf-optimization` | `agent-collaboration` / `session-coordination` |
| --- | --- | --- | --- | --- | --- |
| **macOS** | 完整支持 | 完整支持 | 完整支持 (Python 3.11+) | 完整支持 (Node 18+ & Playwright) | 完整支持 |
| **Linux** | 完整支持 | 完整支持 | 完整支持 (Python 3.11+) | 完整支持 (Node 18+ & Playwright) | 完整支持 |
| **Windows (WSL)** | 完整支持 | 完整支持 | 完整支持 | 完整支持 | 完整支持 |
| **Windows 原生** | 支持 Python 门禁（优先用 Git Bash 校验 `.sh`） | 受限（依赖 `bash` 与 POSIX 软链） | 完整支持 | 完整支持 | 占用表使用原生 Python `msvcrt` 文件锁，会话脚本需要 Git Bash |

## 第三方名称与商标声明

本仓库文档中提及的第三方产品、工具与服务名称（包括但不限于 Claude Code、Codex、OpenCode、Trae、GitHub、Playwright、Figma、React、Webpack、Rspack 等）均归其各自所有者所有，仅用于兼容性与技术场景说明，不代表任何官方背书或关联关系。

## 贡献与安全

- 反馈问题、提出需求、跟进复验与 PR 约定见 [`CONTRIBUTING.md`](CONTRIBUTING.md)
- 行为准则见 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
- 安全漏洞私密上报方式见 [`SECURITY.md`](SECURITY.md)

## License

本项目基于 [MIT License](LICENSE) 开源。
