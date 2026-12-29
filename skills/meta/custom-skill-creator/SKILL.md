---
name: custom-skill-creator
description: 创建、审查或改造可跨项目复用的 Agent Skill。执行原业务另选。
---

# 自定义技能创建

## Use When

- 用户要求创建、重构、审查或标准化一个 Agent skill。
- 需要把口头 SOP、工程流程或业务目标沉淀为可复用 skill。
- 需要判断 skill 是否符合渐进式披露、输出模板、门控、脚本化执行等规范。
- 需要把已有背景相关 skill 去耦合，改造成可移植、上下文中立的通用 skill。

## Do Not Use When

- 用户只是要执行现有业务流程；应使用对应业务 skill。
- 用户要写普通项目文档，不需要转成 Agent skill。
- 用户要安装官方/第三方 skill；优先使用系统 `skill-installer`。

## Standard Flow

1. Read [the creation gates](references/pipeline-gates.md). Search existing skills and decide whether to reuse, revise, or create one.
2. Define the trigger, scope, inputs, and expected result. Before drafting, write a realistic trigger example, a similar request that should stay out of scope, and an execution or failure-boundary example.
3. Read [the design rules](references/design-rules.md) for the decisions at hand. When reviewing instructions, use the [instruction audit](references/design-rules.md#instruction-audit) to test what each proposed cut changes. Start with a single skill and add references, scripts, or templates when the workflow needs them.
4. For a new directory, run `python -B scripts/scaffold_skill.py --help` for the command syntax. The scaffold creates a draft `SKILL.md`. The scripts require Python 3.10+ and PyYAML. Install the [pinned dependency](requirements.txt) in the Python environment used to run them.
5. Complete the draft, remove its marker, and run `python -B scripts/validate_skill.py <skill-dir>`. Then run the relevant acceptance examples, using an isolated environment for mutating actions.
6. Use [the final report](assets/templates/final-report.md) to record structural results and actual behavior evidence separately, and follow [the output format](references/output-format.md) for the reply sections.

## Design Contract

- `SKILL.md` contains trigger, routing, boundaries, modes, and where to read next.
- `references/` contains rules, contracts, style, gates, state models, and target-specific facts only when the target skill explicitly needs them.
- `scripts/` contains repeatable execution and validation details.
- `assets/templates/` contains stable output or file templates.
- Do not create README, CHANGELOG, quick reference, install guide, or other auxiliary documents.
- A generic creator skill must not mention a concrete repository, company, product, service, host, dataset, release train, or prior incident as a default assumption.
- If creating a context-bound skill, keep that context inside the target skill; do not leak it into this creator's reusable rules or templates.

## 可选的使用反馈

当 Skill 会反复用于跨项目判断，或误判会带来明显返工时，在创建时约定一个可观察的结果和一个近邻反例，并在真实任务中核对实际加载的版本。确有可复现缺口时，记录版本、脱敏场景、预期与实际结果、证据摘要及后续复验条件。例如结构校验通过的指令在真实会话中误选了目标分支，应沿用旧验收标准回放原失败和近邻反例，并由独立评审确认候选行为。已安装 `skill-evaluator` 时可按需用它管理证据，只读任务在答复中提供摘要。

## Final Quality Gate

Before final response, verify:

- required frontmatter exists
- progressive disclosure is explicit
- output templates live under `assets/`
- execution details are in `scripts/` when repeatable
- multi-step tasks have stage gates
- unclear costly or mutating operations require confirmation
- generic skill text is free of unintended repository, project, company, service, host, or historical-background coupling
