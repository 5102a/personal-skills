# 联合准入与只读映射

依据 [AgentOS 正式契约](https://github.com/5102a/AgentOS/blob/5ae128964448f6b7eadedc418c6a3608388e20bb/docs/orca-preview.md) 与同版 `examples/orca_preview.py`。以 `8e8895284534874a37735f89b36bc9161006e848` 为初版，按 main `5ae128964448f6b7eadedc418c6a3608388e20bb` 更新六对 AGY 映射与作者回避。

纯函数 `preview(route, *, expected_scope, verified_catalog, now)` 不读取环境、文件、网络或时钟，不修改输入。输出 `schema: "agentos.orca.preview/v1"`，恒定 `execution_allowed=false`、`dispatch=false`。`candidate` 仅供人工核对，不能启动、登记或作为授权。Orca 是协调入口，不加入路由候选。

## 非空 candidate 必须全部满足

1. 同一次新查询的 `agentos.route/v1`，`mode=="observe"`，`route_id` 为正整数。无 `events/origin/history/history_error/options` 字段。拒绝重名键、非有限数、布尔代数字、拼接与类型转换。先按同版输入 Schema 核结构，再验以下条件。
2. `scope` 为 `project` 或 `task` 且与可信 `expected_scope.scope` 一致。协调者独立绑定原请求、项目、任务与返回值，编号本身不能证明归属。仅核准本次独立执行、数据和预算且确认工作树隔离后，分别显式给 `external_authorized=true` 和 `worktree_isolated=true`。Unix 秒满足 `at <= now < selection.until`。
3. `kind` 限 build、batch、architecture、research、review。下文 planning 指 `selection.planning`。`selection.status=="ok"` 且 `planning.admission_status=="ok"`。`selection.shortfall`、`planning.shortfall`、`planning.admission_shortfall` 必须存在且为 0。各层其余明确缺口也全为 0，其他准入状态均为 ok。
4. `selection.mode` 为 one 或 auto，`selection.count` 和 `planning.target` 均为 1。唯一方案、唯一 `scope=="full"` 原席、唯一排名，无席号或阶段。`planning.status=="recommended"`，模式与类型相同，`ranked[0].rank==1` 且 `basis=="screened"`。逐项对照 `selected[].parts[]` 的 client、model、effort、pool、scope、role、seat、images、fit、capacity、projected，字段有无、值与类型都须一致。原席 basis 若有也须 screened，精确指定的型号、强度必须满足。
5. `selection.blocked` 未限制本席客户端、型号或 `模型@池`。不要连带否决其他型号。band 限 available/selective/reserve，capacity 限 ample/selective/tight。projected 仅含周余 week 与可选短窗 short，均在 0–100，AGY 必有 short。`selected[0].preference` 和 `selection.wait` 必须同为 null 或均为 0–100 分且 `preference - wait >= 2`。0 有效，分数不是秒。
6. 顶层和规划 `execution_allowed=false`，规划 `automatic_substitution=false`、`alternatives=[]`。各层不得允许执行、派发、自动替换、钱包、额外点数、付费回退或重试。`recommendation_only`、`confirmation_required`、`isolated` 为真、非订阅资金、非空 standbys 或任一硬阻断都停止。
7. 按[映射表](dispatch.md)逐对命中独立核准的 `verified_catalog`。核对原席与排名中的 provider_model_id、provider_effort、原厂和池，禁止冲突。排名必须声明正确原厂。`planning.excluded_vendors` 须为已知原厂列表且不含候选。`hard_blockers==[]` 才能展示参数对象。

独立评审另从可信实绩同时提供 `expected_scope.author` 与 `expected_scope.author_model`。按精确 `(client, model)` 识别原厂。作者只支持 Codex 的指定型号或 AGY 六对覆盖的两款 Google 型号。核对 expected_scope、route、selection、planning 中所有作者声明。仅报 agy、第三方型号、冲突、作者原厂未列入 `planning.excluded_vendors` 或候选同厂均阻断。不能从代理名、池或推荐反推作者。

## 何时保留规划并停止

- `candidate=null` 的情形包括 wait、partial（即使 shortfall 为 0）、hold、generic、过期、未知状态和契约漂移（如 `execution_allowed==true`）。等待时说明限制及窗口或证据更新后的重查条件。hold 交负责人确认。禁止用 conditional、alternatives、standbys 补位。
- top/team/panel/packet 都无单席候选。按原顺序展平原席为 `seats`，另存规划 `ranked`。保留 `panel` 与 `packet` 的 waves、初评、终评、视觉、原厂、总席缺口。包的 seats、status、shortfall 单列，unverified 原样保留。任一 packet 标记均只展示。
- 仅交接封闭输出 Schema 允许的脱敏字段。原 status、shortfall 与 planning_status、planning_shortfall 分列，缺值留 null。席位缺原厂声明或绑定冲突时 vendor 留 null，不计票。禁止转交完整路由、目录或原始错误。

## execution_blockers 精确分级

顶层数组必需，另核 `selection.panel.execution_blockers`。保留顶层顺序，panel 复制项不重复。位置或结构错误用 `invalid_blockers`。逐字匹配，不修剪、不按前缀放行。未知字符串用 `unknown_execution_blocker` 硬阻断，不回显原文。

### A 类 advisory_blockers

仅 observe 下以下两项原文透传。仍须独立确认外部许可与隔离才可预览。其他模式一律硬阻断。原生调用和读取限制继续有效。

1. `角色未开放原生调用`
2. `工作区读取未开放`

### B 类 hard_blockers

任一命中即停止，包括工作树未授权。

1. `缺少可靠的任务类型，请指定 --type`
2. `涉及授权或外部变更，交还负责人确认`
3. `仅建议使用已授权的本地工具`
4. `媒体单独核价，核实授权、入口、规格与期限`
5. `仅考虑已获准的专用判断入口，核实费用与最小输入`
6. `独立审查需确认原作者，使用 --author`
7. `未登记或已停用的项目`
8. `未配置工厂角色，仅供项目规划`
9. `工作树未获得角色授权`
10. `通用估算，未检查具体项目`
11. `指定模型或强度冲突，需确认`
12. `任务未处于进行中`
13. `本地快照不可用，仅提供订阅目录建议`
14. `仅限隔离材料的条件建议，未验证单次隔离环境与禁超额证明`
15. `仅提供选型，未核验本次执行许可及服务端并发`
16. `未核验项目角色`

## 合成样例复算

在上述固定版本的 AgentOS 仓库根目录，用 Python 标准库运行下段，按提示输入[样例文件](../assets/examples/cases.json)的本地位置。每例从独立副本开始，set 按点路径覆盖。反例直接测试纯函数拒绝异常输入。workflow 另按[回执规则](records.md)人工判读，不产生实际调用。

```python
import copy, json
from pathlib import Path
from examples.orca_preview import preview

path = Path(input("cases.json 路径 > "))
with open(path, encoding="utf-8") as source:
    data = json.load(source)
for case in data["preview"]:
    args = copy.deepcopy(data["base"])
    for key, value in case["set"].items():
        obj = args
        *parents, field = key.split(".")
        for part in parents:
            obj = obj[int(part)] if isinstance(obj, list) else obj[part]
        obj[field] = value
    out = preview(**args)
    assert all(out[k] == v for k, v in data["invariants"].items()), case["id"]
    assert out["candidate"] == case["candidate"], case["id"]
    assert out["status"] == args["route"]["selection"]["status"], case["id"]
    assert len(out["ranked"]) == len(out["seats"]) == 1, case["id"]
    assert out["hard_blockers"] == case["hard"], case["id"]
    assert out["advisory_blockers"] == args["route"]["execution_blockers"][:2], case["id"]
    assert case.get("redact", "") == "" or case["redact"] not in json.dumps(out, ensure_ascii=False)
```
