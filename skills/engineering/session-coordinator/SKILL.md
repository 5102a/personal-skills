---
name: session-coordinator
description: 查看活跃任务、协调并行会话，跨客户端交给原项目会话执行并核验回执。不裁定文件占用。
---

# 会话交接

- **只看进度**。仅查原项目回执和会话历史。需要查活跃摘要时用 `bash scripts/list_active_sessions.sh --read-only`。不登记、续租、回收、收尾或派发。
- **“交给原项目会话做，别在这里执行”**。即使跨客户端，也优先复用唯一匹配的原会话。先读[跨客户端交接](references/handoff.md)，逐项核对项目、会话、负责人、版本、在制工作和回执。目录同名不能证明是同一项目。监督方按授权转交最少材料并只读验收，不代做、不另派第二个写入者。已发送、已接手、已验收分开报告。超时、身份不明、版本变化或正在写入时，先对账，不重复派发。
- **自己获准写入且需要协作**。按下文查看、登记和收尾，只管理自己的记录。会话摘要用于发现并行工作，文件占用另行核验。

## 1. 全局目录约定

- 根目录：`~/.agents/project-context/`
- 项目目录：`~/.agents/project-context/<project-slug>/`
- 活跃会话目录：`~/.agents/project-context/<project-slug>/active-sessions/`
- 过期回收目录：`~/.agents/project-context/<project-slug>/stale-sessions/`
- 回收脚本会跳过检查后已续约的记录。如果脚本被强制终止，或提示保留了 `.claimed.*` 文件，先核对其中的会话 ID 和活跃目录中的同名记录，再决定是否恢复。
- 模板文件：`~/.agents/project-context/templates/active-session.md`
- `AGENT_CONTEXT_HOME` 可覆盖状态根目录；未设置时固定使用 `~/.agents`。`AGENT_SESSION_ID` 是首选会话标识，旧的 `CODEX_THREAD_ID` 仅作兼容回退。

`<project-slug>` 的取值规则：

1. 常规 Git 仓库使用公共 `.git` 目录对应的仓库名，主检出和关联 worktree 共用同一项目标识。
2. Git 未返回常规公共 `.git` 目录时，使用仓库根目录名。非 Git 目录使用工作目录名。
3. 如需访问旧版按 worktree 目录名保存的记录，查看时传入旧项目名，写入或结束时可使用 `--project` 指定。

这样做的原因是它能跨仓库、跨 worktree 共享，不会像仓库内文件那样被 worktree 隔离。

注意：这里的跨 worktree 共享只用于“会话信息感知”和交接，不用于文件占用校验。同一项目的不同 worktree 拥有独立文件副本，不需要因为另一个 worktree 的会话范围重叠而执行 `agent-collab-claim` 避让；真正需要避让的是同一物理 worktree 内的同文件修改。

## 1.1 默认脚本

以下命令均位于本 skill 目录下的 `scripts/`：

- 只读查看有效会话用 `bash scripts/list_active_sessions.sh --read-only [项目名 [工作目录]]`。省略项目名时可传空字符串以指定工作目录。不会创建目录、登记会话或移动过期记录。
- 需要兼容旧版自动回收时用 `bash scripts/list_active_sessions.sh [项目名 [工作目录]]`。
- 登记或更新当前会话：`bash scripts/upsert_active_session.sh --task "一句话任务" --scope "模块/目录/文件" --next-step "最近一步"`
- 收尾当前会话：`bash scripts/finish_active_session.sh`
- 主动回收过期会话：`bash scripts/reap_stale_sessions.sh`

## 2. 何时使用

当满足下面任一条件时，优先使用这套机制：

- 进入非闲聊、非一次性极小查询的正常工作流，需要开始实质性探索、实现、测试或发布动作。
- 用户明确提到同项目多会话协作、交接、handoff、避免冲突。
- 已经发现同一项目下存在多个进行中的 Agent 会话。
- 任务会改多个模块、多个文件，且存在与其他会话冲突的可能。

只读审查、查询、分析和拟稿不登记、不续租、不清理，也不执行收尾。需要排查冲突时只用 `--read-only`。闲聊和无需协作的单步任务也无需登记。以下登记和收尾步骤适用于获准写入的协作任务。

## 3. 获准写入的协作工作流

### 开始前

1. 计算当前项目的 `project-slug`。
2. 运行 `list_active_sessions.sh --read-only`，查看 `active-sessions/` 目录里是否已有其他会话文件。
3. 先读已有会话摘要，再判断是否存在职责或文件范围冲突。
4. 在第一次实质工作前，运行 `upsert_active_session.sh` 自动创建或更新自己的会话文件。
5. 未加 `--read-only` 的 `list_active_sessions.sh`、`upsert_active_session.sh` 和 `finish_active_session.sh` 会顺手回收租约过期的残留会话，避免异常退出后长期挂在活跃列表里。

### 进行中

- 当任务目标、改动范围或风险发生明显变化时，及时更新会话文件。
- 推荐直接再次运行 `upsert_active_session.sh` 覆盖写入，不要手改 Markdown。
- 每次覆盖写入都会续租当前会话；默认 `in_progress` 租约 6 小时，`paused` 租约 7 天，也可以用 `--lease-seconds` 显式指定。
- 如果发现和其他会话重叠，先区分重叠类型：同一物理 worktree 的同文件修改需要避让；不同 worktree 只作为集成、分支、推送或语义冲突风险提示，不要求文件占用让路。

### 暂停与接手

暂停时用 `--next-step` 在一行内写明最后核验时间和时区、当时的结果或阻塞、证据位置、失效条件和恢复时先查什么。只引用接手方可访问的脱敏材料。`updated_at` 和 `expires_at` 记录会话更新与租约，续租不会延长事实的有效期。

有分项目任务书时，在 `--task` 简记需求 ID 和修订号，`--scope` 标出适用项目与改动范围，`--next-step` 引用现行决策和对应版本的回执，缺证标未验。若新决策取代旧版，注明受影响范围和待复验项。接手时回到原任务书核对适用性，正式决策和回执保留在原处。

接手先查当前负责人、版本和最新回执。条件变化时重验受影响的结论。外部操作结果未知时先对账，不能凭旧摘要重试或推定授权。

### 结束时

- 仅在自己已登记、任务完成或接手方明确确认接手后，默认运行 `finish_active_session.sh` 删除当前会话文件。
- 如果只是暂时停下，运行 `finish_active_session.sh --status paused --next-step "恢复入口"`，把状态改成 `paused` 并写清楚恢复入口。
- 如果你习惯写 `--status completed`，脚本会把它兼容成 `closed`；后续仍优先显式写 `closed` 或直接不传 `--status`。
- 如果怀疑之前有异常中断留下的脏会话，也可以单独运行 `reap_stale_sessions.sh` 主动清理；它会把过期文件移到 `stale-sessions/`，而不是直接丢弃。

## 4. 文件规则

- 一个活跃会话只对应一个文件。更新和收尾会短暂占用对应的 `.md.lock` 目录。发生冲突时先核对写入方与最新状态。强制中断可能留下锁，确认归属且无写入者后再按授权处理，不能直接抢锁。
- 文件名直接用会话 ID，避免重名和歧义。
- 内容保持短小，目标是 30 秒内让另一个会话看懂。
- 不写长篇推理，不复制完整聊天记录，不粘贴大段代码。

建议字段：

- `session_id`
- `task`
- `scope`
- `status`
- `conflicts`
- `next_step`
- `updated_at`
- `expires_at`

## 5. 推荐模板

优先复用 `~/.agents/project-context/templates/active-session.md`。

最小示例：

```md
# Active Session

- session_id: 019d4d73-ae51-7dc2-ada4-7972a4c830c0
- task: 为自动化任务补充回复能力
- scope: `src/services/automation_service.rs`, `tests/message_service_flow.rs`
- status: in_progress
- conflicts: 可能与消息主链改造会话同时修改 `message_service` 相关流程
- next_step: 2026-04-02 17:20 +08:00 用例失败，见 CI #42。仅适用该提交，先比对当前 HEAD 和最新运行再修复
- lease_seconds: 21600
- updated_at: 2026-04-02 17:30 CST
- expires_at: 2026-04-02 23:30 CST
```

## 6. 边界

- 正式规则、架构结论、长期方案不要写在这里，应进入仓库文档或 OpenSpec。
- 这个目录主要承载“当前谁在做什么”，不是“为什么这样设计”的权威来源。
- 当用户只是想了解历史会话，应优先看真正的 session 记录，而不是活跃会话看板。
- 活跃会话看板不是文件锁；不同 worktree 的同名路径重叠不能直接视为文件占用冲突。

## 7. 交付前校验

- 转交时按原清单逐项说明去向、接手回执、验收证据或阻塞。未确认的项目保持待对账。
- 涉及并行写入时，已用 `list_active_sessions.sh --read-only` 排查范围冲突。仅参与写入的协作会话通过 `upsert_active_session.sh` 登记当前会话。
- 仅对自己登记的会话，在收尾时运行 `finish_active_session.sh`（完成则关闭，暂停则 `--status paused` 并写清 `--next-step`）。
- 未把长篇设计方案或聊天流水塞进活跃会话摘要文件。
