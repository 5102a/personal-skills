# Contributing to personal-skills

欢迎贡献通用、高复用、零业务耦合的 Agent Skill 与工具改进。所有变更均需遵循质量准入门禁与工程控制规范。

## 1. 从使用反馈到复验

1. **记录场景。** 缺陷、误触发或执行低效用现有 [Bug Report](.github/ISSUE_TEMPLATE/bug_report.md)，新增能力或重大调整用 [Skill Proposal](.github/ISSUE_TEMPLATE/skill_proposal.md)。提供可脱敏复现的输入、实际结果、影响及已知频率。安全问题按 [SECURITY.md](SECURITY.md) 私下报告。
2. **确定改动。** 先复现，再查近邻 Skill 是否能覆盖。根据影响和可验证证据决定修复、改进现有能力、合并或新增。资料不足时在原 Issue 写清缺什么，收到新证据后再评估。
3. **定义验收。** 改动前写明预期结果和必须保留的行为。PR 关联原 Issue，附修复前证据与改动后的复验结果。可稳定复现的问题加回归用例。新增或重大调整按行为场景验收。
4. **使用后复验。** 再次遇到原场景时，在原 Issue 补实际版本、结果和影响。复现未消除或出现退化时重开。确认替代能力覆盖原场景后，再通过 PR 合并或退役，并同步入口和索引。

有跨项目复用价值的 Skill 问题，可用 [Skill 自我演进](skills/meta/skill-evolution/SKILL.md) 在本地串联实际观察、候选回放和真实复验。对外仅提交已脱敏的复现及结论。

## 2. Skill 准入标准

完整细则见 [`docs/admission-gate.md`](docs/admission-gate.md)，核心要求如下：

1. **目录与命名**：放入受控分类 `skills/<category>/<skill-name>/SKILL.md`，目录名采用 `kebab-case`（≤ 48 字符）且跨分类全局唯一。
2. **契约与渐进式披露**：`SKILL.md` 必须包含合法 YAML frontmatter（`name`、`description`），硬上限 ≤ 350 行（超过 220 行建议将细则下沉至 `references/`），内部相对链接必须真实存在，且同步更新根 `README.md`。
3. **零业务耦合与安全脱敏**：严禁包含本机绝对路径、密钥/Token、内网域名或雇主专有产品/包名。
4. **复用性与边界**：先检查已有 Skill，并明确何时使用、何时避免使用与验收产物。新增或重大修改时，记录应触发、相似但不触发、边界处理三类[行为场景](docs/skill-evals.md)及实际结果。

新增 Skill 时同时更新 README 索引，并在 [行为评测目录](docs/skill-evals.md)为该 Skill 补一行。正例、近邻反例、边界例各一列，每列用 `输入 → 可观察判据`，便于仓库回归测试检查覆盖。

## 3. 本地验证

在仓库根目录使用 Python 3.12、Bash 和 Node.js 22，安装 CI 使用的依赖并运行以下检查。Windows 上可将 `python3` 换成 Python 3.12 的 `python`，软链安装测试需要支持 POSIX 软链的 Bash 环境。

```bash
python3 -m pip install PyYAML==6.0.3 -r skills/frontend-qa/ui-screenshot-compare/requirements.lock.txt
python3 -B scripts/gate.py --strict
python3 -B -m unittest discover -s tests -p 'test_*.py'
bash tests/test_install.sh
bash -ec 'shopt -s nullglob; for script in skills/*/*/tests/test_*.sh; do bash "$script"; done'
```

## 4. PR 规范与 Red/Green/Dispute 约定

1. **单一意图与分区隔离**：业务 Skill 改动与[受保护治理路径](docs/control-partition.md)分开提交并分别开 PR，禁止为让业务 PR 变绿而放宽门禁或添加抑制/跳过注释。
2. **Red / Green / Dispute**：
   - **Red**：涉及脚本行为或契约变更时，先给出可复现失败用例或断言。
   - **Green**：实现最小修复并附上真实执行命令、退出码与关键输出。
   - **Dispute**：若认为既有门禁规则或测试契约本身有误，先在 PR/Issue 中提出争议并由维护者确认，不直接绕过。
3. **干净工作区**：确保不提交 `__pycache__/`、`*.pyc`、`.DS_Store` 或临时产物。
4. **提交风格**：推荐使用 Conventional Commits（如 `feat(skills): ...`、`fix(ui-screenshot-compare): ...`、`docs: ...`、`chore(harness): ...`）。
