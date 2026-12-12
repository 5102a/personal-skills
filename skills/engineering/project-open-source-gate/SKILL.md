---
name: project-open-source-gate
description: 开源项目维护与 SDLC。评估仓库公开条件、历史扫描和发布制品，判 GO/NO-GO。优化 README 与贡献流程、组织与仓库设置、许可证、CI/CD、PR 审查与合码、发版、漏洞响应、运营和退役。排除单纯文案、局部修错和一般代码问答。
---

# Open Source Maintainer

工程判断不替代正式法律、商标或合规认证。

## 先限定任务

默认只读。核实项目、版本、角色、规则、负责人和回执。区分评估、拟稿、实施和复验。不要因审查自动发评论、审批、改规则、合并、签名、公开或部署。分清本人、外部贡献者和机器人，例外只在明确授权的项目与范围内生效。

只写宣传语、翻译、修单个错误或解释代码时直接处理。通用 AI 工程控制另选 `ai-native-engineering-control`。评测 Skill 改版用 `skill-evolution`。无需预装。

## 按任务读指南

专项只读相关行。全局体检或初始化先读[项目画像](references/project-assessment.md)，按需取证。可用 `scripts/assess.py` 离线清点，参数与局限见画像。

| 决策 | 指南 |
| --- | --- |
| 如何上手和参与 | [README 与文档](references/documentation.md) · [需求与开发](references/development.md) |
| 谁负责，规则是否生效 | [组织与贡献](references/governance.md) · [仓库设置](references/repository-settings.md) |
| 权利、漏洞与安全承诺 | [许可证与资产](references/licensing.md) · [安全响应](references/security.md) |
| 审查与合并 | [Review](references/code-review.md) · [分支与合码](references/branching-and-merge.md) |
| 验证与交付 | [CI/CD](references/ci-cd.md) · [版本与发布](references/release.md) |
| 反馈、支持与终止 | [持续维护](references/maintenance.md) · [弃用与归档](references/deprecation.md) |

**首次公开、扩大公开范围或要求公开准入复审**时，必须执行[完整公开门禁](references/open-source-readiness.md)。14 类逐项核对，缺证、扫描截断或阻断未清一律 `NO-GO`。全部成立才可 `GO`，仍需执行授权。日常体检不签发公开结论。

## 交付与复验

将仓库声明、平台生效规则和实际运行结果分别记录。未知写补证方式，不适用写依据。核对文档与实现、贡献流程与权限、测试对象与制品的矛盾。复用已有机制。

实施前冻结验收和恢复条件，按单一意图改动。禁止靠弱化标准使自己的改动通过。完成后复跑原场景和反例，核对真实版本与副作用。超时先对账。按需使用[维护回执](assets/templates/maintenance-report.md)，先给结论，再列证据、负责人和复验条件。
