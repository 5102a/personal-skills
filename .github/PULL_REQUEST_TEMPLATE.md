## 变更目的

先按[贡献流程](https://github.com/5102a/personal-skills/blob/main/CONTRIBUTING.md#1-从使用反馈到复验)查重。已有反馈请关联原 Issue 或 PR。独立小修可直接提交，写明为何无需另开 Issue。新增 Skill 或重大调整请关联已有提案。安全问题只走[私密报告](https://github.com/5102a/personal-skills/blob/main/SECURITY.md)。

描述可复现场景、影响、现有能力能否覆盖以及为何选择此改动。

## 变更范围

- [ ] 普通 Skill 或文档，注明风险及影响范围
- [ ] [受保护治理路径](https://github.com/5102a/personal-skills/blob/main/docs/control-partition.md)，使用独立治理 PR 与提交

## 验证回执

- 写明验收条件、应保留的行为和改动前证据。
- 按[基线复验](https://github.com/5102a/personal-skills/blob/main/docs/admission-gate.md#pr-基线复验)核对目标与候选提交，[确认合并预览](https://github.com/5102a/personal-skills/blob/main/docs/admission-gate.md#核对实际测试版本)后再执行[完整质量检查](https://github.com/5102a/personal-skills/blob/main/docs/admission-gate.md#完整质量检查)。附实际版本、命令、退出码和脱敏结果。未执行项注明原因。
- 新增或重大修改 Skill 时，附[行为场景](https://github.com/5102a/personal-skills/blob/main/docs/skill-evals.md)的正例、近邻反例及边界例，说明客户端和实际结果。

## 使用后复验

说明如何复验或回退。已有反馈回填原记录，独立小修在本 PR 记录结果。

## 提交前核对

- [ ] 未新增检查抑制、测试跳过或未经确认的断言削弱
- [ ] 未提交个人路径、凭据、内部标识或临时产物
- [ ] 新增、重命名或删除 Skill 时已同步 README 索引
