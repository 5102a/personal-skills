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

### 调整角色

单独提交[角色配置](../.github/scripts/pr-review-roles.json)的改动。保留仓库标识和表中三个配置键，按需要调整显示名称与关注点。评审读取基线版本的配置，当前 PR 无法修改自己的审查规则。

评审环境中，正确性与边界使用 `PR_REVIEW_MODEL` 和 `PR_REVIEW_EFFORT`。技能触发与分发与修复复验使用 `PR_REVIEW_SECONDARY_MODEL` 和 `PR_REVIEW_SECONDARY_EFFORT`。第二组中未配置的项分别沿用第一组的对应值。启用自动修复前，请核对本机接收端认可的模型与推理强度。
