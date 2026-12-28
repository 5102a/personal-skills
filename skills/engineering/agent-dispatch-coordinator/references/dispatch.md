# 逐对核验，再决定是否另行派发

按 [AgentOS main 5ae128964448f6b7eadedc418c6a3608388e20bb](https://github.com/5102a/AgentOS/blob/5ae128964448f6b7eadedc418c6a3608388e20bb/docs/orca-preview.md) 核对。预览恒为 `execution_allowed=false`、`dispatch=false`，非空 candidate 只表示参数可表达。不得从预览自动生成启动调用。

## 模型白名单与契约映射

先取得本机目录核验许可。使用当前会话对应的 Orca 可执行文件，以下以 `orca` 表示。仅在获准的本机环境查询，确认 agent 可启动后再查其型号。

```bash
orca skills get orchestration
orca agent installed --json --environment local
orca agent models --agent "$id" --json --environment local
```

由负责人或指定维护者把现行目录的 `id`、`efforts[].value` 与独立核准证据逐对核实。不得从展示名、默认配置、路由或自报生成白名单。若发现目录需另启会话，先停，另核一次许可、合成隔离环境和预算。版本、绑定、入口或计费变化立即撤下旧记录再核。

`verified_catalog` 默认空，仅传当次有效子集。每行恰含五个字符串 `client, model, effort, provider_model_id, provider_effort`。后两项须逐字等于 model、effort。目标缺失、重复、跨型号复用、错档或混入未核准行均阻断。只读上限如下，执行仍需另核实际订阅、窗口、服务端并发、任务权限和零额外费用。

| 路由客户端 | 型号与档位 | 参数与限制 |
| --- | --- | --- |
| codex | `gpt-6.3-astra` 的 medium / high / xhigh / max | `--agent codex --model gpt-6.3-astra --effort <level>`，openai 原厂，codex 池。不读 runtime 默认 `high`，必须按路由结果显式透传 `--effort`。persistent 全禁，不折算 max |
| agy | `gemini-4-neon` 的 medium / high / xhigh | `--agent antigravity --model <provider_model_id> --effort <同档>`，ID 原样，Extra 对应 xhigh |
| agy | `gemini-helium` 的 medium / high / xhigh | 同上，ID 原样，XHigh 对应 xhigh |
| omp | 全禁 | 本机 Orca 无原生 omp 入口，绑定还有 `1214` 后缀差异。禁删后缀、改派 kimi 或使用 `@worker` |
| vela | 全禁 | `recommendation_only=true` 且无 `--agent vela`，禁改派 omp 或 claude |

### Antigravity 六对与排除项

- 上表两款各三档已核准可入只读目录，`candidate.agent="antigravity"`。按[合成样例](../assets/examples/cases.json)解析后的字面 ID 核对，禁拼接强度、改写版本标点或套用别名。low / max / persistent 及未知档一律阻断。
- 两款均归 google，合用 agy 池的 `gemini-weekly / gemini-5h`，同厂合票，不能互作独立原厂。另核 `useG1Credits=false`，为真阻断预览，缺失不能证明禁用。
- `gemini-4-carbon`、`gemini-4-hydrogen`、`gemini-pro-orchestrator-neon`、`gemini-pro-orchestrator` 在 v1 白名单外，全禁。
- `claude-opus-5-5`、`claude-sonnet-5-5` 均为 anthropic，独立计入 third 池的 `3p-weekly / 3p-5h`，全禁。严禁借用 Google 授权或额度。
- 评审同时核 `expected_scope.author` 和 `expected_scope.author_model`。按实际客户端与型号确认原厂，再交叉核对 provider_model_id、池和 `planning.excluded_vendors`。只报 agy 或第三方作者即停，详见[准入](admission.md)。

## 获准后的本机手动操作

本人裁定全员公约优先于 Orca 指南“仅用户点名才传 `--model`”的默认规则。按 AgentOS 精确传 `--model --effort`，不自行改选。先确认允许实际启动、建立子树、读取范围与设置行为，核对当前版本的 `orca skills get orchestration` 和 `worker-start --help`。仅预演、未获准或无法确认隔离时不要执行。

用文件工具写[任务单](../assets/templates/spec.md)，禁止 heredoc。核实仓库 ID、允许的基线和唯一名称。下例适用于本机 Bot 为其 Item 中已接手的问题启动新任务。非 Item 任务省略 `--item`，未关联问题省略 `--for`，不得伪造编号。已有可继续的工作按[生命周期](records.md)处理。

```bash
orca orchestration worker-start --environment local \
  --worktree new-child --repo "id:$repo_id" --name "$name" --base-branch "$base" \
  --agent "$agent" --model "$provider_model_id" --effort "$provider_effort" \
  --spec-file "$spec_file" --item "$item" --for "$message_id" --json --full
```

核对返回的 Run、Task、Dispatch、实际位置、工作树和基线，检查 setup、ready、问题关联及模型强度回显。`--full` 仅 ready 退出 0，仍须另证接手。关联可能失败而启动成功。缺字段留未知，禁止因此重复启动。

异常先保留脱敏阶段、已发生影响和残留资源。用 `orca orchestration dispatch-show --environment local --task "$task_id"` 对账。遇 failedStage 或结果不明，读取 `orca skills get orchestration --reference recovery-and-cleanup`，仅按该版恢复指示及本轮授权处理。没有 failedStage 时仅按 CLI 明示处理。超时、静默和无法验证存活均不能证明退出。禁止擅换请求 ID、重试、清理或新开替代席。
