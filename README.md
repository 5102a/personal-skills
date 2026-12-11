# personal-skills

个人通用 Agent Skills 沉淀仓库，聚焦**跨项目、跨设备、零业务耦合**的高频研发与协作工作流，配套细分分类体系与自动化质量准入门禁，适用于 Claude Code、Codex、OpenCode、Trae 等主流 Agent 客户端。

## 目录结构

```text
personal-skills/
├── README.md
├── docs/
│   └── admission-gate.md         # 分类规范与 4 层质量准入门禁
├── scripts/
│   ├── gate.py                   # 自动化准入门禁校验脚本（L1 结构 / L2 脱耦安全 / L3 可执行）
│   └── install.sh                # 按全量 / 分类 / 名称一键软链安装脚本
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

## 分类与 Skill 清单（5 大类 · 16 个）

### 1. `engineering/` — 工程方法论与多 Agent 协作
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`grill`](skills/engineering/grill/SKILL.md) | 需求、方案、架构动手前轻量压测对齐（Fast / Standard / Deep 三档） | `references/`, `assets/`, `scripts/` |
| [`yagni-ladder`](skills/engineering/yagni-ladder/SKILL.md) | 写码/重构前的 7 级极简实现决策阶梯，防止过度设计 | `SKILL.md` |
| [`design-audit-implement`](skills/engineering/design-audit-implement/SKILL.md) | 审视方案与实现偏差 → 收敛最终态设计 → 落地并验证的完整闭环 | `SKILL.md` |
| [`agent-collaboration`](skills/engineering/agent-collaboration/SKILL.md) | 多 Agent 共享同一 worktree 时的文件/符号占用登记与冲突避让 | `scripts/` |
| [`session-coordination`](skills/engineering/session-coordination/SKILL.md) | 跨并行 Agent 会话共享上下文、查看活跃会话与交接（handoff） | `scripts/` |
| [`project-open-source-gate`](skills/engineering/project-open-source-gate/SKILL.md) | 私有项目公开前的证据化 GO/NO-GO 门禁与阻断修复清单 | `SKILL.md` |
| [`ai-native-engineering-control`](skills/engineering/ai-native-engineering-control/SKILL.md) | 新项目构建或存量项目改造 AI-Native 工程控制系统：只读体检、最小核心落地、痛点触发升级、实测探针（指导 SOP，需因地制宜） | `references/`, `assets/` |

### 2. `frontend-qa/` — 前端规范、性能与视觉验收
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`js-ts-coding-guidelines`](skills/frontend-qa/js-ts-coding-guidelines/SKILL.md) | JavaScript / TypeScript 编写、重构、类型建模与低耦合代码评审规范 | `SKILL.md` |
| [`browser-perf-optimization`](skills/frontend-qa/browser-perf-optimization/SKILL.md) | Web 性能基线采集 → 优化实现 → 对比验证的端到端闭环 | `scripts/`, `references/`, `assets/` |
| [`ui-screenshot-compare`](skills/frontend-qa/ui-screenshot-compare/SKILL.md) | 对同一 UI 状态的两张截图执行原子级样式差异验收 | `scripts/`, `references/`, `assets/`, `tests/` |

### 3. `git-workflow/` — Git 工作流与防错
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`single-commit-rebase`](skills/git-workflow/single-commit-rebase/SKILL.md) | 带本地备份 ref 与脏工作区保护的单提交 rebase 流程 | `SKILL.md` |
| [`safe-git-fast-forward-sync`](skills/git-workflow/safe-git-fast-forward-sync/SKILL.md) | 保护未提交改动的前提下安全快进同步主分支 | `SKILL.md` |
| [`git-dirty-worktree-bucketing`](skills/git-workflow/git-dirty-worktree-bucketing/SKILL.md) | 大型脏工作区只读分桶（提交 / 他方流程 / 排除），产出可执行文件清单 | `SKILL.md` |

### 4. `writing/` — 技术方案与协作写作
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`technical-proposal-writing`](skills/writing/technical-proposal-writing/SKILL.md) | 通用技术方案、架构设计、RFC / ADR 与实施计划编写及自审 | `references/` |
| [`work-writing-style`](skills/writing/work-writing-style/SKILL.md) | 一线工程协作写作风格基线（直接、平实、证据匹配、分场景表达） | `SKILL.md` |

### 5. `meta/` — Skill 元能力与自身治理
| Skill | 用途 | 配套资源 |
| --- | --- | --- |
| [`custom-skill-creator`](skills/meta/custom-skill-creator/SKILL.md) | 将口头 SOP 沉淀为渐进式披露、去耦合、可移植 Skill 的元技能 | `references/`, `assets/`, `scripts/` |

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

## 质量准入门禁（零参数一键验真）

完整规则见 [`docs/admission-gate.md`](docs/admission-gate.md)。所有 PR 与主干推送均由 GitHub Actions 自动执行门禁，本地提交前直接运行零参数命令即可完成全量结构、脱敏、语法与单测校验：

```bash
# macOS / Linux / WSL
python3 -B scripts/gate.py

# Windows PowerShell
python -B scripts/gate.py

# 严格模式（Warning 也视为失败）
python3 -B scripts/gate.py --strict
```

如需在本地额外拦截专有敏感词（不暴露到远程仓库），可在仓库根目录创建 `.gate-denylist.local.txt`（已加入 `.gitignore`，每行一条正则），`gate.py` 会自动加载校验。

## 平台支持矩阵

| 平台 | 质量门禁 (`scripts/gate.py`) | Skill 软链安装 (`scripts/install.sh`) | `ui-screenshot-compare` | `browser-perf-optimization` | `agent-collaboration` / `session-coordination` |
| --- | --- | --- | --- | --- | --- |
| **macOS** | 完整支持 | 完整支持 | 完整支持 (Python 3.11+) | 完整支持 (Node 18+ & Playwright) | 完整支持 |
| **Linux** | 完整支持 | 完整支持 | 完整支持 (Python 3.11+) | 完整支持 (Node 18+ & Playwright) | 完整支持 |
| **Windows (WSL)** | 完整支持 | 完整支持 | 完整支持 | 完整支持 | 完整支持 |
| **Windows 原生** | 完整支持（需 Git Bash 校验 `.sh`） | 受限（依赖 `bash` 与 POSIX 软链） | 完整支持 | 完整支持 | 受限（`agent-collaboration.py` 依赖 POSIX `fcntl` 文件锁，`session-coordination` 依赖 `bash`） |

## 第三方名称与商标声明

本仓库文档中提及的第三方产品、工具与服务名称（包括但不限于 Claude Code、Codex、OpenCode、Trae、GitHub、Playwright、Figma、React、Webpack、Rspack 等）均归其各自所有者所有，仅用于兼容性与技术场景说明，不代表任何官方背书或关联关系。

## 贡献与安全

- 贡献指南与 PR 约定见 [`CONTRIBUTING.md`](CONTRIBUTING.md)
- 行为准则见 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
- 安全漏洞私密上报方式见 [`SECURITY.md`](SECURITY.md)

## License

本项目基于 [MIT License](LICENSE) 开源。
