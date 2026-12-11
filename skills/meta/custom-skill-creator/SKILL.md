---
name: custom-skill-creator
description: 创建、改造或审查通用 Agent Skill（兼容 Claude Code、Codex、OpenCode、Trae 等客户端）。用于把任意可复用能力设计成渐进式披露、分层路由、阶段门控、稳定输出模板和脚本化执行入口；不绑定特定仓库、项目、业务域或历史背景。
---

# Custom Skill Creator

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

1. Read `references/pipeline-gates.md` and complete the inversion gate.
2. Decide whether the target is a single skill or a layered skill family, and whether it is context-neutral or intentionally context-bound.
3. Read `references/design-rules.md` only for the design dimensions needed.
4. Use `assets/templates/` for stable file shapes.
5. Use `scripts/scaffold_skill.py` when creating a new skill directory.
6. Use `scripts/validate_skill.py` before reporting completion.
7. Final output follows `assets/templates/final-report.md`.

## Design Contract

- `SKILL.md` contains trigger, routing, boundaries, modes, and where to read next.
- `references/` contains rules, contracts, style, gates, state models, and target-specific facts only when the target skill explicitly needs them.
- `scripts/` contains repeatable execution and validation details.
- `assets/templates/` contains stable output or file templates.
- Do not create README, CHANGELOG, quick reference, install guide, or other auxiliary documents.
- A generic creator skill must not mention a concrete repository, company, product, service, host, dataset, release train, or prior incident as a default assumption.
- If creating a context-bound skill, keep that context inside the target skill; do not leak it into this creator's reusable rules or templates.

## Final Quality Gate

Before final response, verify:

- required frontmatter exists
- progressive disclosure is explicit
- output templates live under `assets/`
- execution details are in `scripts/` when repeatable
- multi-step tasks have stage gates
- unclear costly or mutating operations require confirmation
- generic skill text is free of unintended repository, project, company, service, host, or historical-background coupling
