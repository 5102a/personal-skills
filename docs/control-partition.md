# Control Partition & Risk Routing

本文件定义 `personal-skills` 仓库的**受保护内核边界**、**可替换黑盒边界**、**风险路由**与 **Red/Green/Dispute 薄契约**。

## 1. 受保护状态内核与门禁路径（Owner: `@5102a`）

以下路径决定质量标尺、防改闸元门禁、CI 权限边界与宿主机安装安全，均受 [`.github/CODEOWNERS`](../.github/CODEOWNERS) 保护：

- `scripts/gate.py` — 质量准入与单测总门禁
- `scripts/meta_gate.py` — 防改闸 / 防抑制 / 防削弱断言元门禁
- `scripts/install.sh` — 宿主机软链安装与卸载脚本（触及 `~/.*/skills` 状态）
- `skills/meta/custom-skill-creator/scripts/validate_skill.py` — 创建器和门禁共用的结构校验
- `tests/**` — 仓库级门禁与安装器回归测试
- `.github/workflows/**` — CI 流水线与权限配置
- `.github/CODEOWNERS` — 所有权边界
- `docs/admission-gate.md`、`docs/control-partition.md` — 门禁与分区规范
- `LICENSE`、`SECURITY.md` — 许可与安全报告政策

**硬规则**：上述路径的改动必须与业务 Skill 改动分开提交并分别开 PR，使用治理提交前缀（`chore(harness):` / `ci:` / `build(gate):`）并经维护者确认。PR 的元门禁以目标分支版本运行，比较 PR 实际 base 和 head。候选变更仍由质量门禁与回归测试验证。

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
2. 核对当前生效保护和规则集。检查本仓 `pull_request` 事件的 `Skill Admission Gate` 工作流及日志，确认 `gate` 实际从该 base 取出元门禁并检查到该 head，完整测试检出了对应的组合提交。核实 `CI Complete` 对应的全部业务作业均已执行成功。`Agent Review Complete` 是唯一必需的评审检查。核对[评审记录](pr-review.md#合入前检查)中的基线、提交和签发来源。云端作业 `PR Review Gate` 在两路评审、发布及适用的复验通过后签发结果。云端无法完成评审时，先修复所有明确缺陷，再核对同一版本的两份独立报告、签名、文件内容、合并预览、完整 CI 和讨论状态。必需检查缺报、排队、跳过、取消或失败均阻断。处理完讨论和变更请求。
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
