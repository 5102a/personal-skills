# 回执、验收与真实影响

## 只按证据推进

| 状态 | 最少证据 | 不可推断 |
| --- | --- | --- |
| 推荐/规划 | 目标、阶段、版本、路由号、时效、原准入与规划缺口 | 不证明已派发 |
| 已派发 | 可核对的 Run、Task、Dispatch 与启动回执 | 单列已发送、ready、实际接手及各自证据，缺证据写未知 |
| 已返回 | 对应 Dispatch 的 worker_done、outcome、产物版本、验证及遗留项 | succeeded 可包含测试失败，不能自动填 pass |
| 已验收实绩 | 验收人按原标准逐项核同版产物、实测结果和副作用 | 未测留空，记录许可与计量证据分别核实 |

按[回执模板](../assets/templates/receipt.md)留存必要事实。核对实际执行客户端、型号和强度，不能用推荐代填。无权写记录时仅交接。未决验收标待验，不能因等待而虚构结果。

## 三项生命周期检查

1. 同阶段补充、连续修正先对账，沿用原 Dispatch 入口。仅原协调者在仍获准时用 `orca orchestration send --to "dispatch:$dispatch_id" --subject '同阶段修正' --body-file "$delta_file"`。已结束任务可能生成后续 Task，核对 follow_up、reopened 或 started_fresh 与新旧关联，禁止重复 worker-start。
2. 新目标、独立子任务、换阶段（含独立验收），或证据、权限、可用性、预算实质改变，由协调者[重新选型](route.md)。过期结果不能继续派发。盲审用全新隔离上下文，禁复用作者会话。
3. `--spec` 或任务单必须写“你是已受派的单轮执行者。禁止递归调用 agentos route、转派或启动子 Agent。遇阻向协调者报告。”验收时核任务单、工具轨迹和派发回执。查到递归或越界即停止并交负责人，缺证据写未知。

## feedback 只登记可归属的真实轮次

先核 `agentos feedback --help`、本轮申报许可与实际项目、任务、轮次。项目和任务为位置参数，省略 `--round` 默认最近一轮，不能确认对应关系就停。示例仅在所有字段已实证时使用。

```bash
agentos feedback "$project" "$task" --round "$round" --result "$result" \
  --model "$actual_model" --effort "$actual_effort" --pool "$actual_pool" \
  --type "$kind" --size "$size" --reworks "$reworks" --seconds "$seconds" --json
```

- `--result` 限 pass（验收通过）、fail（验收失败）、rework（退回返工）、pending（撤销结论）。不为尚未验收的推荐写 pending。`--reworks` 为累计次数，含本轮，返工时为正数。`--seconds` 为核实的总秒数。
- `--model` 限实际白名单 ID。`--effort` 限 medium/high/xhigh/max/persistent，`--pool` 限 codex/agy/go02/go03/go04/go05/omp。登记枚举不解除预览和派发限制。
- `--type` 限 architecture/build/research/review/batch，`--size` 限 small/medium/large。可选 `--focus` 限 swarm/iterative/critical/system/debug/visual/frontend/interaction/maintenance/performance/integration/backend/tests。
- 只有计量池一致、区间闭合、起止读数有效且递增有序、无重置断点、重叠、多任务或其他使用，实耗全属本任务，才可 `--confirm-usage`。不得同时传手报的 `--week-pp` 或 `--short-pp`（百分点）。不明则省略用量。按实际轮次对账，不按 panel 席数重复回填。

## runtime 三级归口

先查 `agentos runtime status`，核对 worktree 与主仓 Git 身份、space 根目录、enabled、实际客户端、任务及写入窗口。仅补记未被记录的真实影响，单次预览无需补记。

1. 子工作树单独登记且启用，准入实际客户端并允许本次申报时，优先用子树 space。
2. **仅子树未单独登记**且同仓身份已核、主仓 space `enabled=true`、允许真实执行客户端、本轮明确准许归口主仓并允许写申报，才用主仓 space。
3. 子树停用不得绕道主仓。无合格登记、主仓停用、无许可、客户端不符、身份不清、禁写窗口或申报失败时，只在交接注明登记状态、未补记原因、实际影响与验证。禁试写、自行注册、启用、扩权或改策略。

```bash
agentos runtime report "$space" "$effect" "$label" --agent "$client" --task "$task" --result "$result"
```

类别限 install/config/file/process/network/publish/artifact/verify/other，结果限 ok/failed/denied/partial。使用短脱敏标识，不冒用 orca、不伪造主仓路径。客户端申报不能证明 SDK 执行、宿主观测或新增授权。
