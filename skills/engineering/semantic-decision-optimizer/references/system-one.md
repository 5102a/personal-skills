# System One MCP 1.2.0

先用客户端工具清单核对版本与字段。以下是 MCP `tools/call` 的 `params`，在已连接客户端选择相应工具并传入 `arguments` 即可。示例互相独立，按需选一个。请求可能转发给外部服务并计费，先确认外发授权、在途记录和预算。工具缺失时保留原判断路径。

## 单问

单选用 2–12 个互斥且不重复的选项，按返回的 `choice` 原文匹配。建议只给明确要求新增能力的内容打“功能建议”，原有功能失效归“故障”，其他或混合意图交复核。客观状态需另查证。

```json
{"name":"choose_one","arguments":{"state":"希望可以按颜色查找。","question":"按主要意图将反馈分给一个队列","options":["功能建议（新增能力）","故障（已有能力失效）","其他"]}}
```

单一命题读 `answer`。当 `p_yes` 恰为 0.5 时为 null，低于 0.5 时为 false。否定结果也可能有很高的 `confidence`。

```json
{"name":"decide_yes_no","arguments":{"state":"能否在列表里加个收藏按钮？","proposition":"这条反馈提出了新功能需求"}}
```

程度用 2–12 个由低到高的不同锚点。核对返回的 `levels`，连续 `score` 范围是 0 到等级数减一。1.6 可与事先校准的界线比较，不能当数组下标或置信度。

```json
{"name":"score_levels","arguments":{"state":"这个功能我有点用不惯。","question":"评价措辞的负面程度","levels":["无负面表达","委婉不满","强烈批评"]}}
```

先检查 `isError`，成功时读 `structuredContent`，兼容客户端可解析 `content[0].text` 的同一份 JSON。检查实际模型、字段完整性和 `needs_review`。该版本置信度缺失、低于 0.8 或判断有歧义时建议复核，项目可更严格。概率分布可缺省。不要用分数或标签补造置信度。`elapsed_ms` 只覆盖工具内耗时，缺少 `cost_usd` 表示费用未知。

## 同材料多问和条件分支

以下首轮同时判断意图与语气。只有可靠命中故障才需要第二轮定位启动阶段。若本地要求比工具更严格的阈值，先单独执行首轮，再由调用方按本地条件决定是否补问。

```json
{
  "name": "decision_batch",
  "arguments": {
    "items": [
      {
        "id": "note",
        "state": "每次打开都闪退，实在太糟糕了！",
        "questions": [
          {
            "id": "kind",
            "question": "按主要意图将反馈分给一个队列",
            "options": [
              "功能建议（新增能力）",
              "故障（已有能力失效）",
              "其他"
            ]
          },
          {
            "id": "tone",
            "question": "评价措辞的负面程度",
            "levels": [
              "无负面表达",
              "委婉不满",
              "强烈批评"
            ]
          },
          {
            "id": "startup",
            "proposition": "故障发生在启动时",
            "when": {
              "ref": "kind",
              "op": "eq",
              "value": "故障（已有能力失效）"
            }
          }
        ]
      }
    ],
    "parallelism": 1
  }
}
```

- 每批 1–8 份材料，每份 1–6 题。材料 ID 批内唯一，题目 ID 在材料内唯一，均用英文字母开头，后续限 ASCII 字母、数字、下划线或短横线，最长 32 字符。每份无条件题合并一次，命中条件的题合并为第二次。发送前按最坏情况算，整批最多 8 次请求。`parallelism` 可选 1–3，默认 2。
- `when.ref` 只指向同材料中在前的无条件题。布尔或分类原文用 `eq`，连续分数用 `gte` 或 `lt`。至少两个无条件是非题可用材料级 `combine` 取 `all`、`any` 或 `consensus`，仅在全部可靠且符合组合约束时用 `combined`。同模型多问不构成独立证据。
- 已知缺证、冲突、不适用时优先本地短路。材料级 `evidence` 为 `missing`、`conflict` 或 `not_applicable` 可跳过该材料的上游推理。`high_risk` 仍会发送，不能用它拦截敏感输入。
- 先核对整批错误与 `needs_review`，按材料和题目 ID 检查 `items[].results[]` 的状态及复核提示。保留可靠答案，未命中为 `not_applicable`，前题不可靠为 `blocked`，都不能当作否。部分失败仍可能正常返回。遵循材料 `advice`，如 `lm_review`、`human_review`、`check_usage`。
- 用材料 `receipts` 与题目 `wave` 对账。一次请求只记一次费用，包括失败尝试。整批 `calls` 是尝试数，`known_cost_usd` 是已知小计，`cost_usd` 为 null 时停发核账，在途请求仍可能计费。勿把汇总与分项重复相加。
