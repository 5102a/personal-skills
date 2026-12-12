---
name: agent-collaboration
description: 同一物理 worktree 多会话的文件、行或符号占用，冲突和测试归因。跨工作树交接另选。
---

# Agent Collaboration

这个 skill 提供轻量协作协议：用 worktree 级 `collab.json` 记录当前会话声明占用的文件、行范围、符号和语义意图，让多个 agent 会话在同一物理 worktree 下尽量避免同时修改同一位置或同一语义边界。

核心边界：占用表解决“同一份本地文件被多个会话同时修改”的协作提示问题。同一项目的不同 worktree 拥有不同本地文件副本，默认不共享占用表，也不需要因为另一个 worktree 声明了同名路径而阻塞修改。它不是强制内核锁；跨文件语义冲突仍需要 review 和测试暴露。

## 数据位置

- worktree 状态：`~/.agents/project-context/<worktree-slug>/collab.json`
- `<worktree-slug>` 默认取“当前 Git worktree 根目录名 + worktree 绝对路径 hash”。
- `AGENT_CONTEXT_HOME` 可覆盖状态根目录；未设置时固定使用 `~/.agents`。
- `AGENT_SESSION_ID` 是首选会话标识，未设置时依次兼容 `SESSION_ID` 和 `CODEX_THREAD_ID`；`AGENT_TASK` 优先于旧的 `CODEX_TASK`。
- 只有显式传入 `--project` 时，才会主动把多个目录合并到同一个状态目录；不要把它用于不同 worktree 的默认文件占用协同。
- `collab.json` schema v2 保留 `owned_paths` 兼容旧流程，同时以 `owned_claims` 记录 `mode`、`ranges`、`symbols`、`intent` 和行范围内容 hash。

## 命令

以下命令默认在本 skill 目录下按相对路径 `scripts/...` 执行（实际调用时解析到当前 skill 所在目录的 `scripts/`）。

Windows 原生 Python 可直接执行 `python scripts/agent-collaboration.py status`，其余子命令为 `claim`、`release` 和 `test-preflight`，参数与对应 Bash 入口相同。状态表读写在 Windows 使用 `msvcrt` 字节锁，在 POSIX 使用 `flock`。锁只保护状态表，锁获取失败时应检查错误并重试。

查看当前协作状态：

```bash
bash scripts/agent-collab-status
bash scripts/agent-collab-status --verbose
```

修改文件前声明文件级占用。无精细参数时默认 `mode=file`，会与同文件任何其他 claim 产生硬冲突：

```bash
bash scripts/agent-collab-claim src/foo.rs tests/foo.rs
bash scripts/agent-collab-claim --mode file \
  --intent "批量调整运行时安全日志展示" \
  --intent-type behavior-change \
  src/foo.rs tests/foo.rs
```

声明行范围、符号和语义意图。传入精细参数时每次只声明一个文件：

```bash
bash scripts/agent-collab-claim src/foo.rs \
  --lines 120:180 \
  --symbol function:build_context:118:191 \
  --intent "调整 context budget fallback" \
  --intent-type behavior-change
```

声明模式：

- `--mode file`：文件独占，适合格式化、批量重构或很难限定范围的修改。
- `--mode scoped`：按行范围和符号判断，适合明确局部改动。
- `--mode advisory`：只提示不阻塞，适合探索、阅读或低风险声明。
- 默认 `--mode auto`：无精细参数时等价 `file`；有 `--lines`、`--symbol`、`--intent` 或 `--intent-type` 时等价 `scoped`。

语义类型：

```text
behavior-change, refactor, test, docs, api-contract, state-schema, config, build, dependency, security
```

释放当前会话占用：

```bash
bash scripts/agent-collab-release
```

清理指定会话占用：

```bash
bash scripts/agent-collab-release --session-id <session-id>
```

测试前归因预检：

```bash
bash scripts/agent-collab-test-preflight
```

## 行为规则

1. 非只读开发任务开始前先查看当前 worktree 的 status。
2. 修改文件前必须 claim。能明确范围时优先声明 `--lines`、`--symbol` 和 `--intent-type`；范围不清、会格式化或会批量移动代码时使用文件级 claim。
3. claim 返回 `status: conflict` 说明同一物理 worktree 内其他会话已占用同一文件级边界、重叠行范围或同一符号；不要直接编辑该位置。
4. claim 返回 `status: warning` 不阻塞，但表示同文件存在 advisory、高风险语义类型或精度不足，应先确认是否真的互不影响。
5. 测试前运行 test-preflight，区分本会话 owned paths、external dirty paths、out-of-scope dirty hunks 和 stale claims。
6. 如果 preflight 发现本会话已修改的文件不在 owned paths，补 claim 时不要再用默认 scoped/auto；直接用 `--mode file` 重新声明该已脏文件，否则既有 dirty hunks 仍可能被判为 out-of-scope。
7. 收尾时 release 当前会话占用。
8. 异常退出的会话会在 lease 过期后由 status、claim 或 test-preflight 自动回收。

## 冲突等级

- `conflict`：同文件文件级 claim、行范围重叠或符号重叠；命令返回非 0。
- `warning`：同文件 advisory、任一方高风险语义类型，或 scoped claim 缺少可判定范围；命令返回 0，但需要人工确认。
- `ok`：没有检测到冲突或 warning。
- `stale_claims`：声明时保存的行范围内容 hash 与当前文件不一致，说明行范围可能漂移或已被修改；需要结合实际 diff 判断是否重新 claim。

## 边界

- 这是协作提示和轻量文件占用表，不是强制内核锁。
- 它能规避同一物理 worktree 内的同文件、重叠行范围和同符号并发编辑；跨 worktree 的集成、分支、推送或跨文件语义冲突仍需要代码审查和测试暴露。
- 行号不是稳定身份。工具会保存声明时的内容 hash 并提示 stale，但无法自动证明代码移动后的语义等价。
- `test-preflight` 依赖 Git 工作树、状态和两份 diff。任一检查失败（包括非 Git 目录）会输出 `attribution: unknown`、`git_error` 并返回 1。已取得的路径和变更块仅供参考，修复后重新预检。Git 命令成功但没有变更块时，只能按路径提示。
- 直接在共享 worktree 跑测试时，测试环境包含所有会话改动；preflight 只能提示归因风险，不能完全隔离外部改动。

## 交付前校验

- 改动文件前已执行 `agent-collab-claim` 且未忽略 `conflict` 返回码。
- 测试前已执行 `agent-collab-test-preflight`，确认本会话 owned paths 与外部 dirty paths 边界清晰。
- 任务结束或移交时已执行 `agent-collab-release` 释放当前会话占用。
