<!-- 用一种语言替换花括号。只勾选属实项，标注未测或不适用的原因。Fill in one language. Check only verified items and explain omissions. -->

[场景与评审模板 / PR and review templates](https://github.com/5102a/personal-skills/blob/main/docs/pr-review.md#templates) · [贡献指南 / Contributing](https://github.com/5102a/personal-skills/blob/main/CONTRIBUTING.md) · [安全问题私报 / Report privately](https://github.com/5102a/personal-skills/blob/main/SECURITY.md)

## 变更目的 / Purpose

- [查重与提案 / Prior work](https://github.com/5102a/personal-skills/blob/main/CONTRIBUTING.md#1-从使用反馈到复验) — {原 Issue、PR 或提案，独立小修说明免开 Issue 的理由 / link or reason for a direct fix}
- {复现场景、影响、现有能力的缺口与选取本方案的原因 / scenario, impact, gap and rationale}

## 变更范围 / Scope

- {Skill、文档或治理的范围和风险 / skills, docs or governance and risk} · [治理改动独立提交与开 PR / Separate governance PR and commits](https://github.com/5102a/personal-skills/blob/main/docs/control-partition.md)

## 验证回执 / Evidence

- {验收条件、保留行为、改前证据 / acceptance criteria, preserved behavior and baseline}
- [基线 / Base](https://github.com/5102a/personal-skills/blob/main/docs/admission-gate.md#pr-基线复验) → [合并预览 / Merge preview](https://github.com/5102a/personal-skills/blob/main/docs/admission-gate.md#核对实际测试版本) → [完整检查 / Full checks](https://github.com/5102a/personal-skills/blob/main/docs/admission-gate.md#完整质量检查) — {base/head SHA、实测版本、命令、退出码、脱敏结果及未测原因 / revisions, commands, exits, sanitized results and gaps}
- [新增或重大修改 Skill / New or major Skill changes](https://github.com/5102a/personal-skills/blob/main/docs/skill-evals.md) — {提案链接，正例、近邻反例、边界例及客户端实测 / proposal and client results for positive, near-miss and boundary cases}

## 使用后复验 / Follow-up

- {复验或回退步骤，已有反馈回填原记录，独立小修记录在本 PR / retest or rollback, report on the original issue or here for a direct fix}

## 提交前核对 / Checklist

- [ ] 无新增检查抑制、测试跳过或未经确认的断言削弱 / No new suppressions, skipped tests or unreviewed weaker assertions
- [ ] 无个人路径、凭据、内部标识和临时产物 / No private paths, credentials, internal identifiers or temporary files
- [ ] 新增、改名或删除 Skill 时同步双语 README 索引 / Update both README indexes for additions, renames or removals
