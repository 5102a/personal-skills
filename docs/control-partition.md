# Control Partition & Risk Routing

本文件定义 `personal-skills` 仓库的**受保护内核边界**、**可替换黑盒边界**、**风险路由**与 **Red/Green/Dispute 薄契约**。

## 1. 受保护状态内核与门禁路径（Owner: `@5102a`）

以下路径决定质量标尺、防改闸元门禁、CI 权限边界与宿主机安装安全，均受 [`.github/CODEOWNERS`](../.github/CODEOWNERS) 保护：

- `scripts/gate.py` — 质量准入与单测总门禁
- `scripts/meta_gate.py` — 防改闸 / 防抑制 / 防削弱断言元门禁
- `scripts/skills_token_budget.py`、`tests/token-baseline.json`、[`docs/skills-token-budget.md`](skills-token-budget.md) 均属治理分区 G，分别负责双编码计量、逐技能文档指纹、预算与复验规则。工作流固定依赖并校验缓存。预算硬顶为 718，646 为运营警戒线。按三步分开审查。G 先注册精确目标指纹、双编码计数、理由和期限，S 再落地已审内容，G 最后将目标固化为新单态并删除过渡项。
- `scripts/rollback_drill.py`、[`docs/install.md`](install.md) — G 分区保护回滚演练脚本及安装恢复说明。
- `scripts/install.sh` — 宿主机软链安装与卸载脚本（触及 `~/.*/skills` 状态）
- `scripts/skills_cli.py` — G 分区治理控制入口：Skill CLI 的调度与控制面，与业务 Skill 改动分开提交
- `scripts/skill_eval.py`、`scripts/skill_profiles.py`、`scripts/skill_contracts.py`、`scripts/skills_routing.py`、`scripts/skills_trace.py`、`scripts/benchmark.py`、`scripts/skill-names.tsv` — C 分区评测、路由、追踪与基准契约
- `contracts/**` — C 分区共享契约面（registry、schema、proposal 等跨切片共享契约）
- `skills/meta/custom-skill-creator/scripts/validate_skill.py` — 创建器和门禁共用的结构校验
- `tests/**` — 仓库级门禁与安装器回归测试
- `.github/workflows/**` — CI 流水线与权限配置
- `.github/scripts/**` — CI 评审辅助脚本与脱敏检查对象
- `.github/CODEOWNERS` — 所有权边界
- `.harness/skills.json` — Skill 合同与版本清单
- `.harness/shell-test-allowlist.json` — shell 测试默认拒绝政策的维护者显式放行清单（见 [`docs/admission-gate.md#shell-测试准入政策`](admission-gate.md#shell-测试准入政策)）
- `docs/admission-gate.md`、`docs/control-partition.md` — 门禁与分区规范
- `docs/skill-evals.md`、`docs/pr-review.md` — 评测题面与独立评审约定
- `LICENSE`、`SECURITY.md` — 许可与安全报告政策

**硬规则**：上述路径的改动必须与业务 Skill 改动分开提交并分别开 PR，使用治理提交前缀（`chore(harness):` / `ci:` / `build(gate):`）并经维护者确认。治理路径、评测/合同路径与 `skills/**` 业务改动三者不得混合在同一 PR 中；`meta_gate.py` 会报告 `mixed_governance_and_skills`。分区判定按**改名前后路径的并集**进行，因此跨分区 rename 同时触及两类分区，同样被确定性拒绝。PR 的元门禁以目标分支版本运行，比较 PR 实际 base 和 head。候选变更仍由质量门禁与回归测试验证。

## 2. 可替换黑盒边界

以下路径属于可独立演进、可整块替换或回滚的黑盒范围：

- `skills/<category>/<skill-name>/**` — 单个 Skill 的指令、参考文档、模板、辅助脚本与单测，受保护的共用校验脚本除外
- `README.md` 中的 Skill 索引条目与使用说明

## 3. 风险路由表

| 风险等级 | 变更范围 | 必需本地验证 | 必需治理约束 |
| --- | --- | --- | --- |
| **Low** | 单 Skill 文档/模板、`README.md` | `python3 -B scripts/gate.py --strict` | 常规 PR 审查 |
| **Medium** | Skill 可执行脚本、测试、依赖清单 | `python3 -B scripts/gate.py --strict` + `meta_gate.py` | 禁止新增抑制/跳过注释或净减少断言 |
| **High** | 受保护门禁、CI、CODEOWNERS、`install.sh` | `gate.py --strict` + `meta_gate.py` + 实测探针 | 独立治理 PR 与提交，按下文由 `@5102a` 审查确认 |

### 单人维护期间如何合并

本流程适用于 `5102a/personal-skills` 的 `main`。所有变更都走 PR。先确认来源，再选择审查路径。维护者要检查完整差异、治理影响和验证回执。

- **本人改动**。维护者 `@5102a` 是唯一写入者，且已核实本人提交的全部来源时，平台不要求第二人批准。管理员同样受保护规则约束。保留独立复核和全部必需检查，不代批，不直接推送主线。
- **外部贡献、机器人和混合来源**。由有资格的维护者按 CODEOWNERS 和实际来源独立审阅。带凭据的评审不处理 fork。代推、转开 PR、摘取提交或更换署名均不改变原始来源。身份不明或评审覆盖不完整时停止合并。

合并前逐项复核，任何一项缺证都暂停。

1. 确认 PR 已退出草稿且无冲突。记录目标 `main`、PR 的 base、head 和待合并结果。检查来源仓库、作者、逐笔提交和最终差异。按[基线复验](admission-gate.md#pr-基线复验)确认分区和测试判据，治理变更仍需独立 PR、提交和维护者确认。
2. 核对主线保护和生效规则。检查本仓 `pull_request` 事件的 `Skill Admission Gate` 日志，确认 `gate` 从实际 base 读取元门禁并检查到当前 head，完整测试使用对应的合并预览。确认 `gate` 和 `CI Complete` 均已执行成功。缺报、排队、跳过、取消和失败均阻断。解决所有评审讨论和变更请求。自动评审暂停期间无需等待机器人。若重新启用评审要求，按[合入前检查](pr-review.md#合入前检查)核对 `Agent Review Complete` 的来源及对应版本。
3. 合入前重读两个分支。只在目标仍是已验基线、候选是已验 head 且 Git 树与已测组合相同时，通过 GitHub PR 的合入接口提交。自动合入使用绑定完整 head 的 squash。基线、来源、内容或规则发生变化时重新评审和验证。禁止强推。
4. 在维护回执记录 PR、来源判断、独立复核、检查链接、最终提交及主线结果。确认平台记录为已合并且主线内容一致。主线检查失败时暂停后续合并，按相同门禁修复或回退。

可用以下只读命令交叉核对，另查分支保护、工作流检出版本与未解决的讨论。将 `PR` 设为当前编号。

```bash
gh pr view "$PR" -R 5102a/personal-skills --json author,isDraft,baseRefOid,headRefOid,commits,reviewDecision,mergeable,statusCheckRollup
gh pr checks "$PR" -R 5102a/personal-skills
gh api "repos/5102a/personal-skills/pulls/$PR" --jq '[.base.sha, .head.sha, .merge_commit_sha]'
```

## 4. Red / Green / Dispute 薄契约

- **Red**：修 Bug 或改脚本契约前，先给出可复现失败命令/用例。
- **Green**：仅以真实执行的命令、退出码与关键输出作为通过凭据；禁止为了变绿而修改受保护门禁或削弱测试。
- **Dispute**：若认为既有门禁规则或测试断言本身有误，先提 Issue/PR 说明争议点并等维护者裁决，不私自绕过。
