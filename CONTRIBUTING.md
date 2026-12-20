# Contributing to personal-skills

欢迎贡献通用、高复用、零业务耦合的 Agent Skill 与工具改进。首次贡献先查重，再从最新 `main` 建分支。按[准入标准](#2-skill-准入标准)改动并[本地验证](#3-本地验证)，最后[提交和开 PR](#4-pr-规范与-redgreendispute-约定)。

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

### 创建分支

一个分支解决一个问题。分支短名用 `类型/主题`，恰好一个 ASCII 斜杠 `/`，不加作者或工具名前缀。主题用小写英文字母和数字，至少含一个字母，词间用单个连字符。Git 的 `refs/heads/` 和远端显示的 `origin/` 不属于短名。

修复核验范围用 `fix/profile-scope`，新增选择器用 `feat/skill-selector`，更新分支说明用 `docs/branch-naming`。不要写成 `fix/profile/scope`、`fix/123` 或 `docs/branch_naming`。名称应避免个人信息。

在干净检出中操作。下例假设 `origin` 指向本仓。使用 fork 时，从上游的 `main` 建分支，推送到自己的 fork。

```bash
git fetch origin main
git switch --no-track -c docs/contributor-workflow origin/main
```

## 2. Skill 准入标准

完整细则见 [`docs/admission-gate.md`](docs/admission-gate.md)，核心要求如下：

1. **目录与命名**：放入受控分类 `skills/<category>/<skill-name>/SKILL.md`，目录名采用 `kebab-case`（≤ 48 字符）且跨分类全局唯一。
2. **契约与渐进式披露**：`SKILL.md` 必须包含合法 YAML frontmatter（`name`、`description`），硬上限 ≤ 350 行（超过 220 行建议将细则下沉至 `references/`），内部相对链接必须真实存在，且同步更新根 `README.md`。
3. **零业务耦合与安全脱敏**：严禁包含本机绝对路径、密钥/Token、内网域名或雇主专有产品/包名。
4. **复用性与边界**：先检查已有 Skill，并明确何时使用、何时避免使用与验收产物。新增或重大修改时，记录应触发、相似但不触发、边界处理三类[行为场景](docs/skill-evals.md)及实际结果。

变更技能清单、命令、权限或限制时，同步更新 [English](README.md) 和 [简体中文](README.zh-CN.md) 两版首页并核对链接。新增 Skill 时在 [行为评测目录](docs/skill-evals.md)为该 Skill 补一行。正例、近邻反例、边界例各一列，每列用 `输入 → 可观察判据`，便于仓库回归测试检查覆盖。

### 写代码和脚本

- 按[对象与职责](docs/skill-naming.md#一眼看懂职责)命名，目录与 YAML 的 `name` 一致。把触发条件和排除场景写进 `description`，例如 `bug-diagnostician` 处理故障排查，单纯评审方案另选。入口保留操作顺序，细节用相对路径链接到本技能的 `references/`。
- Python 函数用 `snake_case`，参数解析和退出处理留在 `main()`。例如 [分组核验](scripts/skill_profiles.py) 的 `report()` 返回数据或抛出异常，CLI 成功时输出 JSON，非法选择或指纹不符时向标准错误报告并退出 2。核验时不执行客户端副本中的代码。
- Bash 引用路径变量时加双引号，失败时保留非零状态。按[安装器](scripts/install.sh)的实际行为验收，未知目标返回 1，遇到同名冲突可输出 `[preserve]` 并返回 0。测试还要核对链接目标和原文件内容。新增 `test_*.sh` 默认拒绝，请优先编写 Python 测试或按[shell 测试准入政策](docs/admission-gate.md#shell-测试准入政策)走两阶段放行。
- 依赖变动同步对应清单和已有锁文件。用合成输入、临时目录和隔离的 `HOME` 测试写入，用 `TemporaryDirectory` 或 `trap` 清理自己创建的资源。日志只留脱敏复现信息，不提交 `__pycache__/`、`*.pyc`、`.DS_Store` 或临时产物。

## 3. 本地验证

从仓库根目录按[准入指南](docs/admission-gate.md#三本地运行门禁)执行。复验 PR 时先用[目标分支的元门禁](docs/admission-gate.md#pr-基线复验)检查已提交的差异，[核对实际测试版本](docs/admission-gate.md#核对实际测试版本)，再按[完整质量检查](docs/admission-gate.md#完整质量检查)安装依赖并运行严格门禁、仓库回归、安装器及各 Skill 的 Bash 测试。外部候选在无敏感凭据的隔离环境中验证。

开发时可先用 `python -B -m unittest discover -s tests -p test_skill_profiles.py` 聚焦核验工具。严格门禁 `python -B scripts/gate.py --strict --jobs 2 --timings` 不含仓库级测试和 Bash 行为测试。提交后按上面的完整流程复验。记录实际 base、head、命令、退出码和脱敏结果。失败时附首个偏差和未执行项，基线或内容变化时重新验证。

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

### 提交标题

分支和提交的类型可选 feat、fix、docs、refactor、test、chore、ci、build、perf、style、revert。普通提交按 [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) 写 `type(scope): summary`，范围可省略，填写时不能为空。允许在冒号前加 `!`，例如 `feat(profiles)!: 调整核验输出`。冒号后用一个空格，再写非空的中英文摘要。用 `feat` 增加能力、`fix` 修正行为、`docs` 更新说明。写明可观察的变化，例如 `fix(profiles): 拒绝未知技能名`，避免 `fix: update`。按需在正文说明原因、风险和恢复办法。破坏性变化在页脚用 `BREAKING CHANGE:` 说明影响。

**治理 PR 单独提交。** 修改[受保护路径](docs/control-partition.md)时，PR 内每笔非合并提交都要以 `chore(harness):`、`ci:` 或 `build(gate):` 开头。例如 `chore(harness): 覆盖副本损坏后的恢复`。只改 PR 标题或写 `test: 补回归` 无法通过。[元门禁](scripts/meta_gate.py)按 [PR 基线复验](docs/admission-gate.md#pr-基线复验)检查短名与新增提交的标题结构。按 Git 亲本排除合并提交，机器人没有身份豁免。摘要是否清晰、改动是否单一由评审者判断。保留已发布历史。

### 从提交到合入

1. **Red / Green / Dispute**。改脚本行为或契约先复现失败，再做最小修复，复跑原例和正常近邻。涉及输入、权限或写入时加相应反例。会改变安装状态时附中断、恢复和前后内容核对结果。判据有争议先在 Issue 或 PR 说明并等维护者确认，禁止放宽门禁、削弱断言或添加抑制和跳过注释。
2. 核对暂存差异后提交，推送分支，按 [PR 模板](.github/PULL_REQUEST_TEMPLATE.md)向 `main` 开 PR。治理与业务 Skill 分开提交、分开开 PR。以下示例只提交本指南。

   ```bash
   git add -- CONTRIBUTING.md
   git diff --cached --check
   git diff --cached
   git commit -m "docs: 说明贡献分支、提交和脚本验证流程"
   git push -u origin HEAD
   ```

3. [CI](.github/workflows/skill-gate.yml) 在 PR 上用目标版本的元门禁检查差异，再验证合并预览。确认 `gate` 和 `CI Complete` 均已成功，审查和讨论已处理，按[单人维护规则](docs/control-partition.md#单人维护期间如何合并)合入。合后核对 `main` 的实际提交和检查结果。

### 如何回应自动评审

各角色的分工、结果解读和调整方法见[评审角色与配置](docs/pr-review.md)。

**自动评审已暂停。** 请解决未关闭的讨论并等待必需业务检查通过。下面的机器人流程仅在启用自动评审时适用。

维护者本人从本仓提交的 PR 准备好评审后，[云端机器人](.github/workflows/pr-agent-review.yml)会检查本次差异中的技能触发条件、引用和分发契约。调整触发范围时，请给出应触发和不应触发的相邻用例。

机器人在可定位的问题行上留言，并在 PR 中更新同一份汇总。本机 Codex 核验并提交符合条件的小修复后，可用维护者账号回复仍开放的机器人讨论。本机离线时云端仍会评审，修复和答复会延后。

推送后会重新评审。机器人只能关闭自己发起且复验通过的讨论。有人手动回复时，请在原讨论中附上修复提交和检查结果，由维护者核实并关闭。自动评论不计为批准。没有回执、结果为 `pending` 或基线变化时，维护者需对照当前基线与头提交核查完整差异、治理影响和测试记录。工作流完成或没有评论均不能证明评审通过。来自 fork 的贡献仍由维护者评审。
