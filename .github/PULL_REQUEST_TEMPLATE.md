安全问题只走[私密报告](https://github.com/5102a/personal-skills/blob/main/SECURITY.md)。请勿在公开 Issue 或 PR 披露细节。
Report security issues only through [private channels](https://github.com/5102a/personal-skills/blob/main/SECURITY.md). Keep details out of public issues and PRs.

<!-- 用一种语言替换花括号。只勾选属实项，标注未测或不适用的原因。Fill in one language. Check only verified items and explain omissions. -->

[场景与评审模板 / PR and review templates](https://github.com/5102a/personal-skills/blob/main/docs/pr-review.md#templates) · [贡献指南 / Contributing](https://github.com/5102a/personal-skills/blob/main/CONTRIBUTING.md)

## 变更目的 / Purpose

- [查重与提案 / Prior work](https://github.com/5102a/personal-skills/blob/main/CONTRIBUTING.md#1-从使用反馈到复验) — {原 Issue、PR 或提案，独立小修说明免开 Issue 的理由 / link or reason for a direct fix}
- {复现场景、影响、现有能力的缺口与选取本方案的原因 / scenario, impact, gap and rationale}

## 变更范围 / Scope

选择一项，移除另一项。 / Choose one and remove the other.

- [ ] 普通 Skill 或文档 / Routine Skill or documentation change
- [ ] [受保护治理路径 / Protected controls](https://github.com/5102a/personal-skills/blob/main/docs/control-partition.md)，使用独立治理 PR 和独立提交 / Separate governance PR and commit
- {涉及的文件、影响范围与风险 / files, impact and risk}

## 验证回执 / Evidence

- {base SHA} → {head SHA}
- {未测或不适用的检查及原因，无则填“无” / List untested or inapplicable checks and reasons, or write “none”}

- {若涉及治理，附独立治理 PR、独立提交和独立评审链接，标明待补证据 / For governance, link the separate PR, commit and independent review. Mark any pending evidence.}
- {验收条件、保留行为、改前证据 / acceptance criteria, preserved behavior and baseline}
- [基线 / Base](https://github.com/5102a/personal-skills/blob/main/docs/admission-gate.md#pr-基线复验) → [合并预览 / Merge preview](https://github.com/5102a/personal-skills/blob/main/docs/admission-gate.md#核对实际测试版本) → [完整检查 / Full checks](https://github.com/5102a/personal-skills/blob/main/docs/admission-gate.md#完整质量检查) — {实测合并预览 SHA、命令、退出码、脱敏结果及未测原因 / tested merge SHA, commands, exit codes, sanitized results and gaps}
- [新增或重大修改 Skill / New or major Skill changes](https://github.com/5102a/personal-skills/blob/main/docs/skill-evals.md) — {提案链接，正例、近邻反例、边界例及客户端实测 / proposal and client results for positive, near-miss and boundary cases}

## 使用后复验 / Follow-up

- {复验或回退步骤，已有反馈回填原记录，独立小修记录在本 PR / retest or rollback, report on the original issue or here for a direct fix}

## 提交前核对 / Checklist

- [ ] 无新增检查抑制、测试跳过或未经确认的断言削弱 / No new suppressions, skipped tests or unreviewed weaker assertions
- [ ] 无个人路径、凭据、内部标识和临时产物 / No private paths, credentials, internal identifiers or temporary files
- [ ] 新增、改名或删除 Skill 时同步双语 README 索引 / Update both README indexes for additions, renames or removals
