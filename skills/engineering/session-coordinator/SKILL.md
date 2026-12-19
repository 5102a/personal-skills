---
name: session-coordinator
description: 查看活跃任务、协调并行会话，跨客户端交给原项目会话执行并核验回执。不裁定文件占用。
---

# 会话交接

- **只看进度**：仅查原项目回执和会话历史；查活跃摘要用 `bash scripts/list_active_sessions.sh --read-only`。不登记、续租、回收、收尾或派发。
- **“交给原项目会话做，别在这里执行”**：优先复用唯一匹配的原会话。先读 [跨客户端交接](references/handoff.md)，核对项目、会话、负责人、版本、在制工作和回执。已发送/已接手/已验收分开报告；超时、身份不明、版本变化或写入中先对账，不重复派发。
- **自己获准写入且需要协作**：按下列流程查看、登记和收尾，只管理自己的记录。文件占用另行核验。

## 1. 目录与默认脚本

状态根目录为 `~/.agents/project-context/<project-slug>/active-sessions/`（`AGENT_CONTEXT_HOME` 可覆盖，首选 `AGENT_SESSION_ID`，`CODEX_THREAD_ID` 仅作兼容回退）。`project-slug` 默认取公共 `.git` 对应仓库名（无则返回根目录名）；跨 worktree 共享仅用于会话感知与交接，**不是文件锁**。`.claimed.*` 残留、模板路径及旧版 `--project` 兼容细则见 [session-lifecycle.md](references/session-lifecycle.md)。

以下命令位于本 skill 的 `scripts/`：

- 只读查看：`bash scripts/list_active_sessions.sh --read-only [项目名 [工作目录]]`（兼容旧版自动回收则去掉 `--read-only`）
- 登记/更新：`bash scripts/upsert_active_session.sh --task "一句话任务" --scope "模块/目录/文件" --next-step "最近一步"`
- 收尾当前会话：`bash scripts/finish_active_session.sh`（暂停加 `--status paused --next-step "恢复入口"`）
- 回收过期会话：`bash scripts/reap_stale_sessions.sh`

## 2. 何时使用

- 实质性探索/实现/测试/发布，或明确提到多会话协作、handoff、避免冲突、多模块并行修改。
- 只读审查、查询、分析和拟稿不登记、不续租、不清理、不收尾；查冲突只用 `--read-only`。

## 3. 获准写入的协作流程

完整步骤（续租租约、分项目任务书字段、`.md.lock` 锁冲突处理与模板示例）见 [session-lifecycle.md](references/session-lifecycle.md)：

1. **开始前**：算 `project-slug` → 跑 `list_active_sessions.sh --read-only` → 读摘要判断冲突类型（同物理 worktree 避让，跨 worktree 仅提示集成风险）→ 跑 `upsert_active_session.sh` 登记自己。
2. **进行中**：范围/风险变化时重跑 `upsert_active_session.sh` 覆盖更新并续租（不手改 Markdown）。
3. **暂停与接手**：`--next-step` 写清最后核验时间与时区、结果/阻塞、证据位置、失效条件与恢复入口（仅含脱敏材料）；接手前重核负责人、版本和最新回执，外部结果未知先对账。
4. **结束时**：仅在自己已登记、完成或明确移交后跑 `finish_active_session.sh`（暂停用 `--status paused`）。

## 4. 文件规则与边界

- 单会话一文件（以会话 ID 命名），30 秒可读完，建议含 `session_id`、`task`、`scope`、`status`、`conflicts`、`next_step`、`updated_at`、`expires_at`。更新/收尾短暂占用 `.md.lock`，强制中断留锁须先核归属。
- 活跃看板只记“当前谁在做什么”，不放正式规则/设计方案/大段日志，不替代历史 session 记录，也不是文件占用锁。

## 5. 交付前校验

- 转交按原清单逐项说明去向、接手回执、验收证据或阻塞；未确认项保持待对账。
- 并行写入前已用 `list_active_sessions.sh --read-only` 排查范围冲突；仅协作写入会话已登记并在收尾时关闭/暂停。
- 未把长篇设计方案或聊天流水塞进活跃会话摘要文件。
