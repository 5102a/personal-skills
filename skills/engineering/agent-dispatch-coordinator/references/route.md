# 从目标到一次选型

## 先识别工作

查当前负责人、已有 Dispatch、在途产物、基线和占用范围。每个能单独验收的交付物写一行，列目标、输入版本、依赖、允许改动、预算、验收证据和停止条件。共享写入或依赖未解时串行。连续修正先[核对原派发](records.md)，已有可用结果且要求未变就沿用。

摘要限 1–4000 字，建议 80–200 字。只写匿名任务类型、规模、材料类别、实际动作和约束。剔除原话、代码、真实路径、文件、业务内容、账号与凭据。关键词匹配可能把“不发布、不删除”中的动词当作行动，误触 `hold` 或 `wait`。纯设计任务可写“比较两种接口方案，产物限文字清单，保持系统现状”。完整禁令仍放在本地任务单。真实外部变更、权限、费用和本地限定必须保留。已命中保护时报告并核实，禁止改写风险或改 `--type` 求放行。

## 三种查询入口

仅协调者在许可内使用。变量须先核实，以下三选一。始终带 `--no-score --json`，不得自行 `--decide` 或调用外部评分。查询可能刷新额度、写脱敏历史。只读预演不执行查询。

```bash
~/.local/bin/agentos route "$project" "$task" --type build --select one --no-score --json
printf '%s' "$summary" | ~/.local/bin/agentos route "$project" --stdin --type architecture --no-score --json
printf '%s' "$summary" | ~/.local/bin/agentos route --stdin --type research --size small --no-score --json
```

依次对应已登记进行中任务、建任务前的项目、无项目的通用知识或指示。任务位置参数与摘要互斥。`generic` 只估算。查询失败、缺号、历史写入失败或无项目归属时，保留缺口，禁拿旧记录补派。

| 目标 | 替换类型及附加参数 | 核验 |
| --- | --- | --- |
| 方案 | `--type architecture` | 约束、备选及取舍，独立设计可用 panel |
| 实现 | `--type build` | 基线、可写范围和回归 |
| 排错 | `--type build --focus debug` | 复现、根因和复测，debug 不是类型 |
| 调研 | `--type research` | 信息范围、来源和不确定性 |
| 批处理 | `--type batch` | 数量、抽检及失败清单 |
| 独立评审或验收 | `--type review --author "$author" --select one` | 实际作者与型号已核，跨原厂回避 |
| 媒体 | `--type media` | 硬阻断，人工核价、入口、规格、期限和授权 |
| 本地固定检查 | `--type local` 或 `--local-only` | 硬阻断，只能另用获准本地工具 |

按实情选 `--size small/medium/large` 之一。核对返回的 kind、范围、模式、约束、状态、缺口与窗口，再按[联合条件](admission.md)判断。`auto` 可能组合，`--select top -n 3` 列候选，`--select team -n 2` 规划协作。比较同类实绩、能力、共享额度、重置、成本、并发和交接开销。规划排名不能替代准入。

## 独立盲审

路由 `--author` 传实际原客户端，预览另给 `expected_scope.author` 和 `author_model`。作者型号或真实原厂不明即停。单席不加 panel 专用选项。多席示例按已批准的评审方法选其一。

```bash
~/.local/bin/agentos route "$project" "$task" --type review --author "$author" --select panel -n 3 --reserve-final --vendor-policy strict --evidence method --exclude-vendor "$other_vendor" --no-score --json
~/.local/bin/agentos route "$project" "$task" --type review --author "$author" --select panel -n 2 --evidence images --read-only-packet --no-score --json
```

- `-n` 为初评上限 1–7，默认 5。`--reserve-final` 另留独立原厂终评。`--vendor-policy prefer` 默认跨厂优先，缺席才允许同厂不同基础模型，按原厂合票。`strict` 严格一厂一席。仅有额外回避时用可重复的 `--exclude-vendor`。
- `--evidence method` 审方法或实现，`images` 须实际看图，`mixed` 须允许混合。确有对应隔离区才加 `--panel-space "${project}-blind"`，核对双层角色交集。只读包只适用于已登记任务的独立评审。
- 普通席看 `selection.selected[0].parts` 和 `selection.panel.waves`。包单看 `selection.planning.packet.seats` 和包内 `waves`。分别保留状态与缺口，替补不计席。`--max-parallel` 是上限，不能证明真实并发。均不据此启动。
- 每批前重查，逐席核身份、一次许可、禁超额和同版无历史只读包，不读仓库或工作树，不派原任务。隐藏作者结论和他席意见，初评各自封卷后才匿名交叉复核。读图席或要求的独立终评不足时不得定案。
