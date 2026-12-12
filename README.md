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
| [`project-open-source-gate`](skills/engineering/project-open-source-gate/SKILL.md) | 私有项目公开前的证据化 GO/NO-GO 门禁与阻断修复清单 | `SKILL.md` |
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

## 平台支持矩阵

| 平台 | 质量门禁 (`scripts/gate.py`) | Skill 软链安装 (`scripts/install.sh`) | `ui-screenshot-compare` | `browser-perf-optimization` | `agent-collaboration` / `session-coordination` |
| --- | --- | --- | --- | --- | --- |
| **macOS** | 完整支持 | 完整支持 | 完整支持 (Python 3.11+) | 完整支持 (Node 18+ & Playwright) | 完整支持 |
| **Linux** | 完整支持 | 完整支持 | 完整支持 (Python 3.11+) | 完整支持 (Node 18+ & Playwright) | 完整支持 |
| **Windows (WSL)** | 完整支持 | 完整支持 | 完整支持 | 完整支持 | 完整支持 |
| **Windows 原生** | 支持 Python 门禁（优先用 Git Bash 校验 `.sh`） | 受限（依赖 `bash` 与 POSIX 软链） | 完整支持 | 完整支持 | 受限（`agent-collaboration.py` 依赖 POSIX `fcntl` 文件锁，`session-coordination` 依赖 `bash`） |

## 第三方名称与商标声明

本仓库文档中提及的第三方产品、工具与服务名称（包括但不限于 Claude Code、Codex、OpenCode、Trae、GitHub、Playwright、Figma、React、Webpack、Rspack 等）均归其各自所有者所有，仅用于兼容性与技术场景说明，不代表任何官方背书或关联关系。

## 贡献与安全

- 反馈问题、提出需求、跟进复验与 PR 约定见 [`CONTRIBUTING.md`](CONTRIBUTING.md)
- 行为准则见 [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
- 安全漏洞私密上报方式见 [`SECURITY.md`](SECURITY.md)

## License

本项目基于 [MIT License](LICENSE) 开源。
