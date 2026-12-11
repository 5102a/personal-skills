# Contributing to personal-skills

欢迎贡献通用、高复用、零业务耦合的 Agent Skill 与工具改进。所有变更均需遵循质量准入门禁与工程控制规范。

## 1. Skill 准入标准

完整细则见 [`docs/admission-gate.md`](docs/admission-gate.md)，核心要求如下：

1. **目录与命名**：放入受控分类 `skills/<category>/<skill-name>/SKILL.md`，目录名采用 `kebab-case`（≤ 48 字符）且跨分类全局唯一。
2. **契约与渐进式披露**：`SKILL.md` 必须包含合法 YAML frontmatter（`name`、`description`），硬上限 ≤ 350 行（超过 220 行建议将细则下沉至 `references/`），内部相对链接必须真实存在，且同步更新根 `README.md`。
3. **零业务耦合与安全脱敏**：严禁包含本机绝对路径、密钥/Token、内网域名或雇主专有产品/包名。
4. **复用性与边界**：明确「何时使用」与「何时不要使用」，附带可验证的检查清单或确定性脚本。

## 2. 本地一键验真

提交前在仓库根目录执行零参数质量门禁（包含结构、脱敏、语法与全部单测）：

```bash
python3 -B scripts/gate.py
# Windows PowerShell:
python -B scripts/gate.py
```

如需严格模式（Warning 也视为失败）：

```bash
python3 -B scripts/gate.py --strict
```

涉及 `ui-screenshot-compare` 的改动需预先安装依赖：

```bash
python3 -m pip install -r skills/frontend-qa/ui-screenshot-compare/requirements.txt
```

## 3. PR 规范与 Red/Green/Dispute 约定

1. **单一意图与分区隔离**：业务 Skill 改动与治理/门禁改动（`scripts/gate.py`、`scripts/meta_gate.py`、`.github/workflows/*`、`.github/CODEOWNERS`、`docs/admission-gate.md`、`docs/control-partition.md`）必须分开提交，禁止为让业务 PR 变绿而放宽门禁或添加抑制/跳过注释。
2. **Red / Green / Dispute**：
   - **Red**：涉及脚本行为或契约变更时，先给出可复现失败用例或断言。
   - **Green**：实现最小修复并附上真实执行命令、退出码与关键输出。
   - **Dispute**：若认为既有门禁规则或测试契约本身有误，先在 PR/Issue 中提出争议并由维护者确认，不直接绕过。
3. **干净工作区**：确保不提交 `__pycache__/`、`*.pyc`、`.DS_Store` 或临时产物。
4. **提交风格**：推荐使用 Conventional Commits（如 `feat(skills): ...`、`fix(ui-screenshot-compare): ...`、`docs: ...`、`chore(harness): ...`）。
