# Contributing to personal-skills

欢迎贡献通用、高复用、零业务耦合的 Agent Skill 与工具改进。所有变更均需遵循质量准入门禁与工程控制规范。

## 1. Skill 准入标准

完整细则见 [`docs/admission-gate.md`](docs/admission-gate.md)，核心要求如下：

1. **目录与命名**：放入受控分类 `skills/<category>/<skill-name>/SKILL.md`，目录名采用 `kebab-case`（≤ 48 字符）且跨分类全局唯一。
2. **契约与渐进式披露**：`SKILL.md` 必须包含合法 YAML frontmatter（`name`、`description`），硬上限 ≤ 350 行（超过 220 行建议将细则下沉至 `references/`），内部相对链接必须真实存在，且同步更新根 `README.md`。
3. **零业务耦合与安全脱敏**：严禁包含本机绝对路径、密钥/Token、内网域名或雇主专有产品/包名。
4. **复用性与边界**：先检查已有 Skill，并明确何时使用、何时避免使用与验收产物。新增或重大修改时，记录应触发、相似但不触发、边界处理三类[行为场景](docs/skill-evals.md)及实际结果。

## 2. 本地验证

在仓库根目录使用 Python 3.12、Bash 和 Node.js 22，安装 CI 使用的依赖并运行以下检查。Windows 上可将 `python3` 换成 Python 3.12 的 `python`，软链安装测试需要支持 POSIX 软链的 Bash 环境。

```bash
python3 -m pip install PyYAML==6.0.3 -r skills/frontend-qa/ui-screenshot-compare/requirements.lock.txt
python3 -B scripts/gate.py --strict
python3 -B -m unittest discover -s tests -p 'test_*.py'
bash tests/test_install.sh
```

## 3. PR 规范与 Red/Green/Dispute 约定

1. **单一意图与分区隔离**：业务 Skill 改动与[受保护治理路径](docs/control-partition.md)分开提交并分别开 PR，禁止为让业务 PR 变绿而放宽门禁或添加抑制/跳过注释。
2. **Red / Green / Dispute**：
   - **Red**：涉及脚本行为或契约变更时，先给出可复现失败用例或断言。
   - **Green**：实现最小修复并附上真实执行命令、退出码与关键输出。
   - **Dispute**：若认为既有门禁规则或测试契约本身有误，先在 PR/Issue 中提出争议并由维护者确认，不直接绕过。
3. **干净工作区**：确保不提交 `__pycache__/`、`*.pyc`、`.DS_Store` 或临时产物。
4. **提交风格**：推荐使用 Conventional Commits（如 `feat(skills): ...`、`fix(ui-screenshot-compare): ...`、`docs: ...`、`chore(harness): ...`）。
