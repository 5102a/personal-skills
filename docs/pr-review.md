# How to read a PR review

[简体中文](#如何阅读评审结果)

GitHub Actions publishes one summary. Two reviewers independently read the visible diff. Each new inline finding names the roles that reported it. Check the commit in the summary before acting.

| Role and configuration key | Scope |
| --- | --- |
| Correctness and edge cases (`correctness`) | Trace failure conditions from the diff. Check input boundaries, error paths and missing tests. |
| Skill selection and distribution (`project`) | Compare similar requests that should and should not select a skill. If the diff does not show the distributed files, the maintainer must inspect the package. |
| Fix verification (`verification`) | Only after both initial reviews find no new issues on the new commit, compare eligible earlier findings with the fix. Leave discussions open when evidence is incomplete. |

The checks are static. A pending result requires a maintainer to investigate. Comments do not count as votes.

For example, two roles may flag the same missing file on the same line. An identical finding can appear under both roles and count once in the total.

### Before merging

`main` requires a current pull request, including for administrators. No second approval is required for the sole maintainer's own PR. Every required check must match the latest revision. Resolve every conversation in GitHub.

- **PR Review Gate** waits for both roles and publication of the result. Each push needs a fresh decision. A queued run, a canceled job, missing evidence or a pending result blocks the merge. Closing a thread cannot substitute for verification.
- **CI Complete** checks the actual business jobs for this run and attempt. Inspect the failing job before retrying. For a transient error, rerun all jobs. If the base changed, update the branch and review the new revision.
- Large text changes are split at file or line boundaries. Both roles must account for every part. The review budget is 60 files, 8,000 added and deleted lines combined and up to eight parts of 48,000 encoded bytes each. The first limit reached applies. A missing patch, excluded content or incomplete result keeps the gate closed. Split oversized changes by responsibility and verify any omitted material separately.
- Only eligible, ready PRs from the maintainer in this repository use the credentialed review workflow. Forks never receive those credentials. Contact the maintainer for independent review when the automated workflow cannot cover a contribution. A comment, label or approval cannot turn an incomplete run into a passing check.

### Adjust the roles

Edit the [role definitions](../.github/scripts/pr-review-roles.json) in a separate change. Keep the repository identifier and the three keys above. Change each role’s display name and focus as needed. Reviews use the base revision, so a PR cannot change its own review rules.

In the review environment, Correctness and edge cases uses `PR_REVIEW_MODEL` and `PR_REVIEW_EFFORT`. Skill selection and distribution and Fix verification use `PR_REVIEW_SECONDARY_MODEL` and `PR_REVIEW_SECONDARY_EFFORT`. Each missing secondary setting inherits its primary counterpart. Before enabling automatic fixes, verify that the local client accepts the selected models and reasoning levels.

## 如何阅读评审结果

GitHub Actions 发布一份汇总。两名评审各自阅读可见差异，每项新增行内意见会标明报告它的角色。处理前请先核对汇总对应的提交。

| 角色和配置键 | 关注点 |
| --- | --- |
| 正确性与边界（`correctness`） | 从差异推断触发条件，检查输入边界、错误路径和缺失的测试。 |
| 技能触发与分发（`project`） | 对照应触发和不应触发技能的相似请求。若差异未展示分发文件，应由维护者检查实际分发包。 |
| 修复复验（`verification`） | 只有新提交的两路初审均未发现新问题时，才对照符合条件的原意见与修复差异。证据不足时保持讨论开放。 |

以上均为静态检查。结果待定时，由维护者补充核查。评论不计作投票。

例如，两名评审可能在同一行指出同一个文件缺失。完全相同的意见可以同时归在两个角色下，在汇总中只计一次。

### 合入前检查

所有人向 `main` 合入都要经过 PR，管理员同样受约束。单人维护期间，本人提交无需第二人批准。所有必需检查都要对应最新版本，并在 GitHub 上解决全部讨论。

- **PR Review Gate** 等待两路独立评审和结果发布。每次推送都要取得新的结论。排队、取消、证据不全或待复核都会阻断合入。单独关闭讨论不能代替修复复验。
- **CI Complete** 核对这次运行和尝试中实际完成的各项业务检查。先看失败作业。遇到临时故障时重跑全部作业。如果基线已变，请更新分支并重新评审。
- 大型文本差异按文件或行分片，两路都需覆盖每一片。最多 60 个文件，增删合计最多 8,000 行，最多 8 片，每片编码后不超过 48,000 字节。先触及的限制生效。补丁缺失、内容被排除或结论不完整时，门禁保持关闭。请按职责拆分超限改动，单独核实遗漏材料。
- 只有维护者在同仓发起且已就绪的合格 PR 才进入带凭据的评审流程。Fork 不会获得这些凭据。自动评审无法覆盖时，请联系维护者安排独立复核。评论、标签和批准都不能将不完整的评审变成通过。

### 调整角色

单独提交[角色配置](../.github/scripts/pr-review-roles.json)的改动。保留仓库标识和表中三个配置键，按需要调整显示名称与关注点。评审读取基线版本的配置，当前 PR 无法修改自己的审查规则。

评审环境中，正确性与边界使用 `PR_REVIEW_MODEL` 和 `PR_REVIEW_EFFORT`。技能触发与分发与修复复验使用 `PR_REVIEW_SECONDARY_MODEL` 和 `PR_REVIEW_SECONDARY_EFFORT`。第二组中未配置的项分别沿用第一组的对应值。启用自动修复前，请核对本机接收端认可的模型与推理强度。
