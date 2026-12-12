# Output Format

## CLI 摘要

原子模式默认向 stdout 打印完整报告。传入 `--summary` 时，只打印一行 JSON，磁盘上的完整报告、证据产物和退出码保持不变。可与 `--legacy-evidence` 同用，与纯像素模式 `--legacy` 互斥。

- `status` 为 `complete` 时退出码为 0，仍需查看 `overall_verdict` 和 `category_summary`（类别到裁决的映射）。`warn_count`、`fail_count`、`not_evaluated_count` 按原子计数，`issue_count` 为 Warn 与 Fail 原子数之和，可能与按实体聚合的 Top Issues 数量不同。
- `limitations` 列出限制代码。`risks` 保留 `fidelity_capture`、`scale_consistency`、`hard_signal_count`，以及独立的 `responsive_status`、`responsive_verdict`（未请求时为 null）。
- `blocked` 或 `error` 退出码为 2，裁决和原子计数为 null，分类与风险为空对象。`errors[]` 提供 gate、code 和 message。单侧实体数、单个实体候选数、总候选数超限分别返回 `entity_count_gate_exceeded`、`entity_candidate_gate_exceeded`、`candidate_complexity_gate_exceeded`，均属 `atomic_evidence` 阻塞。完整报告的错误 details 记录触发时的 count 和 limit。
- `report_path` 为本次 report.json 绝对路径，`report_sha256` 按文件原始字节计算。核对后按需读取完整字段和 artifacts。命令解析失败或输出目录保护拒绝写入时没有本次报告，不得复用旧结果。

## Stable JSON 1.1

默认写 `report.json`、`report.md`、整页标注 `comparison.png`、50% 对齐复核 `alignment-overlay.png`、透明纯差异 `difference-only.png`、组件细节 `comparison-components.png`；JSON仍保持完整1.1原子字段。`--debug-artifacts` 才写原始 aligned/side-by-side，`--legacy-evidence` 才写 `legacy-report.json/md`、`legacy-heatmap.png`、`legacy-defect-mask.png`。Artifacts字段只列本次真实生成文件。

所有variant含 `schema_version/report_variant/execution/limitations/extensions`。Complete还必须含 `profile/capture/coordinate_spaces/alignment/performance/entity_summary/entities/atoms/hard_signals/top_issues/category_summary/overall_verdict/artifacts`。v1.0与unknown field/type/enum fail-closed。

`entities[]` 是完整semantic tree：canvas parent=null，其余parent必须存在；双方所有matched/unmatched均列出。Summary counts/role counts从数组精确重算。Performance写P、charged visits/ratio、cache hits/misses、E、K/limit。

Metric使用evaluated/not_evaluated union。`text_background_color_delta_e00`仅可在diagnostics、无threshold且`affects_atomic_verdict=false`。Atom写8项typography required或registry对应集合、completeness、metric-derived issue_types、confidence evidence与verdict。Visual-height Top Issue 的 CSS family 固定为 `font-size`；字体大小不等价时它优先成为该实体 primary issue，字重两项必须 not_evaluated。字重两项 Top Issue 的 CSS family 固定为 `font-weight`。文本解释分别保持 `font-size-or-rendering` / `font-weight-or-rendering`，不能从截图声称精确 CSS 数值。Category写atom_count；0必为not_evaluated。

## Top Issues

每entity/severity一个primary metric，排序 `severity desc -> exceedance_ratio desc -> confidence desc -> metric_name asc`。Issue含编号、role/bbox、category、raw/normalized/threshold/verdict/exceedance/confidence、唯一CSS families和overlay label。Artifacts只是真实文件路径。

合法blocked最小示例：

```json
{"schema_version":"1.1","report_variant":"blocked","execution":{"status":"blocked","mode":"atomic","gates":[{"id":"profile","status":"blocked","details":["profile_metric_set_mismatch"]}],"errors":[{"code":"profile_metric_set_mismatch","gate":"profile","message":"v1.1 requires the exact 21-metric set","details":{}}]},"limitations":[],"extensions":{}}
```

## Two-level visualization

- `comparison.png` 是整体视图：画布是 actual 截图，因此 Top 10 leaf issue 先上溯到最近的 `container|control` 组件；没有组件祖先但存在 text-line 祖先时聚合到 text line，最后才回退 leaf 本身。按 display entity 去重并画 actual-side bbox。Atom 的 cross-side union bbox 只保留为度量 provenance，不得直接叠到 actual。`extensions.visualization.overview_regions` 记录 source/display entity 与最终 bbox；框颜色唯一映射 category，线宽表达 fail/warn，并在图内提供图例和完整 `UI-xxx`。
- `alignment-overlay.png` 是全局对齐复核：已平移裁剪的 reference/actual 各占 50%；完全重合的结构无重影，双边或重影表示对齐或布局仍有残余偏差。
- `difference-only.png` 是最终纯差异层：在全局对齐交集上执行逐通道绝对差，完全相同像素必须 alpha=0；非零差异以增强后的差值作为颜色、差异幅度作为 alpha。它负责定位 raw pixel difference，但不得绕过 renderer profile 的原子容差直接决定 verdict。
- `comparison-components.png` 是组件视图：对每个非 Pass category 最多选三个代表项，展示 reference、局部整数平移后的 actual、50% overlay、局部 diff、metric、阈值和 verdict；同 severity 下优先保留 control/icon，且分类中存在 control 异常时至少保留一个 control。样式 panel 必须复用对应 atom edge 类 metric 已记录的局部 transform，禁止渲染阶段重新估计；geometry panel 使用全局 aligned bbox 且不执行局部对齐。Panel 必须记录 shift/score/intersection/status；固定 1:1 像素，区域过大只居中裁剪，区域不足只居中补边，禁止 resize。低定位置信度但已有可观察差异的项可作为 `OBS-xxx` 组件证据，不升级为 Top Issue 或 hard signal。
- `extensions.visualization` 记录整体 issue IDs、组件 panels、颜色映射与 `pixel_policy`；其中必须有 `scale=1.0`、`resampling=false`、允许的 transform 和补边不参与 metric 声明。每个面板必须能通过 issue/entity/metric 反查 JSON。
- overview 与 component artifact 必须分离；不得用单张密集框图同时承担整页定位和局部样式解释。

## Optional responsive artifacts

提供 `--responsive-actual` 时额外写 `responsive-report.json`、`responsive-report.md`、`responsive-comparison.png`。主报告在 `extensions.responsive` 保留独立 status/verdict/checks，在 `artifacts` 记录真实路径；responsive verdict 不得覆盖 atomic overall verdict。响应式预览也只能 1:1 裁剪/补边，不能为了塞进面板缩放。至少两个 distinct viewport 才能 complete，否则 responsive status 为 `not_evaluated`。
