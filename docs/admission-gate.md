# Skill 分类规范与质量准入门禁

本规范定义 `personal-skills` 仓库的**目录分类体系**与 **4 层质量准入门禁**，目标是让个人 Skill 库长期保持「高复用、零耦合、低噪音、可自动校验」，避免演变成无人维护的僵尸 Skill 垃圾场。

---

## 一、细分分类体系（Taxonomy）

所有 Skill 按单一主职责归入 `skills/<category>/<skill-name>/`，**禁止在 `skills/` 根目录散放**；同时要求 `<skill-name>` **跨分类全局唯一**（确保软链挂载到 `~/.agents/skills/` 等扁平目录时无冲突）。

| 分类目录 | 定位与覆盖范围 | 典型示例 |
| --- | --- | --- |
| `engineering/` | 跨语言通用工程方法论、需求压测、方案审视、多 Agent 协作与防过度设计 | `grill`, `yagni-ladder`, `design-audit-implement`, `agent-collaboration`, `session-coordination` |
| `frontend-qa/` | 前端语言规范、Web 性能优化闭环、UI 视觉验收与录制分析 | `js-ts-coding-guidelines`, `browser-perf-optimization`, `ui-screenshot-compare` |
| `git-workflow/` | Git 分支同步、单提交 rebase、大型脏工作区分桶与提交防错 | `single-commit-rebase`, `safe-git-fast-forward-sync`, `git-dirty-worktree-bucketing` |
| `writing/` | 通用技术方案、架构文档、RFC/ADR 与工程协作写作风格 | `technical-proposal-writing`, `work-writing-style` |
| `meta/` | Skill 设计、重构、质量审查与自身治理元能力 | `custom-skill-creator` |

> **分类扩展原则**：仅当某新领域出现 ≥ 2 个长期高频 Skill 且现有 5 类均无法自然容纳时，才新增分类并同步更新 `scripts/gate.py` 白名单。

---

## 二、四层质量准入门禁

前三层由 [`scripts/gate.py`](../scripts/gate.py) 与 GitHub Actions（[`.github/workflows/skill-gate.yml`](../.github/workflows/skill-gate.yml)）自动强校验，**任一 Hard 项失败即阻断合入**；第四层用于人工准入与定期淘汰。

### Layer 1：结构与契约门禁（Hard Fail）
1. **分类受控**：必须位于受控白名单分类下（`skills/<category>/<skill-name>/SKILL.md`）。
2. **命名与唯一性**：目录名为小写短横线 `^[a-z0-9]+(-[a-z0-9]+)*$`（≤ 48 字符），跨分类全局唯一。
3. **Frontmatter 契约**：`SKILL.md` 必须包含合法 YAML frontmatter，`name` 与目录名完全一致，`description` 长度在 `20 ~ 600` 字符之间且写清用途与触发条件。
4. **渐进式披露预算**：`SKILL.md` 行数硬上限 **≤ 350 行**（超过 **220 行**触发 Warning，提示将长模板/细则下沉至 `references/`）。
5. **内部链接完整**：`SKILL.md` 引用的所有相对路径（`references/`、`scripts/`、`assets/`）必须真实存在。
6. **无脏产物 & 索引同步**：禁止 `.DS_Store`、`__pycache__`、`*.pyc`、`node_modules`、单文件 > 2 MiB；每个 Skill 必须在根 `README.md` 清单中登记。

### Layer 2：脱耦与安全脱敏门禁（Hard Fail）
1. **零本机路径硬编码**：禁止 `/Users/<name>/`、`/home/<name>/`、`C:\Users\<name>\` 等个人路径。
2. **零密钥与凭据泄露**：拦截私钥块、常见 API Key / GitHub PAT / 云 AK 及私密会话/应用 ID。
3. **零公司/项目耦合**：拦截常见内网域名特征，并支持在本地创建被 `.gitignore` 忽略的 `.gate-denylist.local.txt`（每行一个正则）额外拦截公司/个人敏感词，既保证强脱敏又不把敏感词暴露进公开仓库。
4. **模型中立提示（Warning）**：检测硬编码特定商业模型版本（如 `gpt-5.4`），建议改为能力描述（如“强推理子 Agent”）。

### Layer 3：可执行与可验证门禁（Hard Fail）
1. **脚本静态检查**：所有 `.py` 通过 `ast.parse`（不产生字节码污染）、`.sh` 通过 `bash -n`（Windows 下自动优先定位 Git Bash 并转换 POSIX 路径）、`.js/.mjs` 通过 `node --check`。
2. **CLI 烟测与全量单测**：自动对关键 Python CLI 执行 `--help` 烟测，并默认执行所有 `skills/**/scripts/test_*.py` 与 `skills/**/tests/test_*.py`，所有 Python 子进程强制注入 `PYTHONDONTWRITEBYTECODE=1`。

### 防改闸元门禁（`scripts/meta_gate.py`）
PR 阶段由 [`scripts/meta_gate.py`](../scripts/meta_gate.py) 对变更 diff 自动拦截：新增检查抑制（`noqa` / `type: ignore` / `eslint-disable` 等）、新增测试跳过、测试文件净断言减少，以及未声明治理意图的受保护门禁路径修改。分区边界见 [`docs/control-partition.md`](control-partition.md)。

### Layer 4：人工准入评审与生命周期治理（Review Checklist）
新增或重大修改 Skill 前，必须全部满足以下 5 项：
1. **复用性门槛**：至少在 **2 个不同项目/场景**中真实复现，或属于明确高频通用工作流；一次性踩坑不入库。
2. **去重性检查**：与现有 Skill 场景重叠度 > 50% 时，优先增强既有 Skill，不另起炉灶。
3. **触发边界清晰**：明确「何时触发」与「何时不要触发」，避免在 Agent 路由时误抢上下文。
4. **可验证产出**：包含明确交付标准、自检清单或确定性脚本，不收录空泛口号。
5. **定期淘汰**：连续 90 天零调用或已被更优方案替代的 Skill，及时迁出或归档，保持仓库精悍。

---

## 三、本地运行门禁

```bash
# 默认零参数一键验真（含全量结构/脱敏/语法/CLI 烟测/全部单测）
python3 -B scripts/gate.py

# 严格模式（Warning 也视为不通过）
python3 -B scripts/gate.py --strict

# 仅跳过单测（用于文档快速预览）
python3 -B scripts/gate.py --skip-tests

# JSON 输出（便于脚本集成）
python3 -B scripts/gate.py --json

# PR 防改闸元门禁校验
python3 -B scripts/meta_gate.py --base main
```
