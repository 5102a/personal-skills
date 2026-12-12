# Contributing to personal-skills

欢迎贡献通用、高复用、零业务耦合的 Agent Skill 与工具改进。所有变更均需遵循质量准入门禁与工程控制规范。

## 1. 从使用反馈到复验

先查已开放和已关闭的 [Issue](https://github.com/5102a/personal-skills/issues) 与 [PR](https://github.com/5102a/personal-skills/pulls)。对照症状、版本和复现条件，确认有没有人在处理。同一问题沿用原记录。

| 情况 | 从哪里开始 | 在哪里复验 |
| --- | --- | --- |
| 已有反馈或提案 | 在原记录补证据，PR 关联原 Issue 或 PR | 在原记录补实际版本、结果与影响。复发时可重开已关闭的 Issue 或请维护者重开。原 PR 已合并时，在原 PR 补证据，另提关联的修复 PR |
| 没有现成记录的独立小修 | 可直接提 PR，说明问题、影响、验收条件和无需另开 Issue 的理由 | 在该 PR 记录结果 |
| 新缺陷、漏选、误触发或执行低效，需要跟踪 | 提交 [Bug Report](.github/ISSUE_TEMPLATE/bug_report.md)，附脱敏输入、实际结果、影响和已知频率 | 修复 PR 关联该 Issue，复验结果回填同一处 |
| 新 Skill 或重大调整 | 先用 [Skill Proposal](.github/ISSUE_TEMPLATE/skill_proposal.md) 说明场景、近邻、取舍和三类行为样例。已有等价提案时沿用 | 在原提案确认验收标准，再由实现 PR 给出证据 |
| 漏洞、凭据或敏感信息 | 只走 [私密报告](SECURITY.md) | 留在私密线程，不在公开 PR 或 Issue 引用敏感细节 |

先复现，再判断能否复用相邻 Skill。改动前写明预期结果和必须保留的行为。PR 附修复前证据、命令和改后结果，可稳定复现的问题加回归用例。资料不足时说明缺什么。确认替代能力覆盖原场景后，再通过 PR 合并或退役，并同步入口和索引。

有跨项目复用价值的 Skill 问题，可用 [Skill 自我演进](skills/meta/skill-evaluator/SKILL.md) 在本地串联实际观察、候选回放和真实复验。对外仅提交已脱敏的复现及结论。

## 2. Skill 准入标准

完整细则见 [`docs/admission-gate.md`](docs/admission-gate.md)，核心要求如下：

1. **目录与命名**：放入受控分类 `skills/<category>/<skill-name>/SKILL.md`，目录名采用 `kebab-case`（≤ 48 字符）且跨分类全局唯一。
2. **契约与渐进式披露**：`SKILL.md` 必须包含合法 YAML frontmatter（`name`、`description`），硬上限 ≤ 350 行（超过 220 行建议将细则下沉至 `references/`），内部相对链接必须真实存在，且同步更新根 `README.md`。
3. **零业务耦合与安全脱敏**：严禁包含本机绝对路径、密钥/Token、内网域名或雇主专有产品/包名。
4. **复用性与边界**：先检查已有 Skill，并明确何时使用、何时避免使用与验收产物。新增或重大修改时，记录应触发、相似但不触发、边界处理三类[行为场景](docs/skill-evals.md)及实际结果。

新增 Skill 时同时更新 README 索引，并在 [行为评测目录](docs/skill-evals.md)为该 Skill 补一行。正例、近邻反例、边界例各一列，每列用 `输入 → 可观察判据`，便于仓库回归测试检查覆盖。

## 3. 本地验证

从仓库根目录按[准入指南](docs/admission-gate.md#三本地运行门禁)执行。复验 PR 时先用[目标分支的元门禁](docs/admission-gate.md#pr-基线复验)检查已提交的差异，[核对实际测试版本](docs/admission-gate.md#核对实际测试版本)，再按[完整质量检查](docs/admission-gate.md#完整质量检查)安装依赖并运行严格门禁、仓库回归、安装器及各 Skill 的 Bash 测试。外部候选在无敏感凭据的隔离环境中验证。

记录实际 base、head、命令、退出码和脱敏结果。基线或内容变化时重新验证。审批和合并按[单人维护规则](docs/control-partition.md#单人维护期间如何合并)执行。

### 复现单技能副本损坏

在当前检出根目录使用 Bash、Python 3.12 和 PyYAML 6.0.3。这个例子只修改临时副本。先验证规范名只选中一个入口，再模拟辅助脚本内容变化。正常副本应通过，损坏副本应报告 `version mismatch`，恢复原文件后应再次通过。

```bash
python -B - <<'PY'
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as tmp:
    source = Path("skills/engineering/open-source-maintainer")
    target = Path(tmp) / source.name
    shutil.copytree(source, target)
    cmd = [sys.executable, "-B", "scripts/skill_profiles.py",
           "--skill", source.name,
           "--installed", tmp, "--exact"]
    first = json.loads(subprocess.check_output(cmd))
    assert first["count"] == 1 and first["skills"][0]["name"] == source.name
    unknown = subprocess.run(cmd + ["--skill", "not-a-catalog-skill"], capture_output=True)
    assert unknown.returncode == 2 and b"unknown skills" in unknown.stderr
    helper = target / "scripts/assess.py"
    helper.write_bytes(b"changed\n")
    bad = subprocess.run(cmd, capture_output=True)
    assert bad.returncode == 2 and b"version mismatch" in bad.stderr
    assert helper.read_bytes() == b"changed\n"
    helper.unlink()
    partial = subprocess.run(cmd, capture_output=True)
    assert partial.returncode == 2 and b"version mismatch" in partial.stderr
    shutil.copyfile(source / "scripts/assess.py", helper)
    assert json.loads(subprocess.check_output(cmd)) == first
    print("PASS", first["skills"][0]["version"])
PY
```

反馈时附提交号、环境、选择器、各步结果和首个偏差。不要上传真实安装目录。涉及选路问题时，另附未点名输入、可见候选、实际加载证据和执行副作用，无法观测的项目写明未知。

## 4. PR 规范与 Red/Green/Dispute 约定

1. **单一意图与分区隔离**：业务 Skill 改动与[受保护治理路径](docs/control-partition.md)分开提交并分别开 PR，禁止为让业务 PR 变绿而放宽门禁或添加抑制/跳过注释。
2. **Red / Green / Dispute**：
   - **Red**：涉及脚本行为或契约变更时，先给出可复现失败用例或断言。
   - **Green**：实现最小修复并附上真实执行命令、退出码与关键输出。
   - **Dispute**：若认为既有门禁规则或测试契约本身有误，先在 PR/Issue 中提出争议并由维护者确认，不直接绕过。
3. **干净工作区**：确保不提交 `__pycache__/`、`*.pyc`、`.DS_Store` 或临时产物。
4. **提交风格**：推荐使用 Conventional Commits（如 `feat(skills): ...`、`fix(ui-screenshot-comparator): ...`、`docs: ...`、`chore(harness): ...`）。
