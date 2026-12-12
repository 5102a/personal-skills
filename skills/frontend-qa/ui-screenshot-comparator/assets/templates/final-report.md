# UI 原子样式验收报告

**当前状态**

<complete: pass | complete: warn | complete: fail | complete: not_evaluated | blocked | error>

- Report variant：<complete | blocked | error>
- Gate / errors：<failed gate and structured errors; none when complete>

**核心结论**

<一句话说明 overall verdict、是否可用于当前验收，以及最重要的原子偏差。>

> 默认用于人工验收辅助；只有完成项目级校准与 annotation gate 后，才可作为 CI hard gate。

**验收上下文**

- Profile：<profile_name>，schema <version>，<absolute path>，sha256 <hash>
- Metric registry：<registry id / schema / algorithm version / path / hash>
- 截图：<reference> vs <actual>（两者均为必需输入）
- Renderer：<reference renderer> vs <actual renderer>
- Viewport / DPR：<known values | unknown>
- Capture unknowns / penalties：<fonts, locale, theme, color-profile, renderer, ...>
- 可选 metadata：<missing | partial | complete | invalid>；<对定位/归因的影响>
- 阈值：<v0.1 uncalibrated | calibrated profile/version>

**对齐与原始证据**

- 原始尺寸：<reference_width>x<reference_height> vs <actual_width>x<actual_height>
- 对齐：`dx=<shift_x>, dy=<shift_y>`，相关性 <alignment_score>
- 有效交集：<intersection_width>x<intersection_height>，覆盖率 <overlap_ratio>
- 同尺度门禁：<pass | blocked>；诊断 resample 是否进入 metrics：<必须为 false>
- Fidelity capture：<raw dimensions pass | warn；超过0.5%时 browser recapture recommended>
- 局部样式对齐：<matched entity bbox 内最多 ±4px；status / shift / score / overlap；edge metric 与组件面板复用同一 transform>
- 说明：局部对齐不改变 geometry position/spacing；未通过门禁时回退 bbox-local identity evidence。

**原子结果**

- Entity tree：<canvas parent=null；其余 parent 均存在；summary counts/roles 精确一致>
- 性能：<charged_local_pixel_visits / P / ratio；cache hits/misses；K <= 32E>
- Category aggregation：<0 atom 必须 not_evaluated；其余 worst atom>

| Verdict | Entity role / ID | Parent / match confidence | Atom / completeness | Hard signals / issue types | Evidence |
|---|---|---|---|---|---|
| <fail/warn/pass/not_evaluated> | <role / entity id + bbox> | <parent / cost / threshold / confidence> | <subtype; evaluated/required; raw -> normalized; thresholds> | <semantic signal / metric-derived issues> | <raw + normalized refs> |

**Top issues（按 entity 去重，仅展示前 10 条高可信问题）**

| 编号 | Entity role / bbox | Primary category | Failed metric raw / threshold / confidence | Suggested CSS property families | Overlay |
|---|---|---|---|---|---|
| <UI-001> | <role / aligned bbox> | <category> | <name: raw/normalized; thresholds; exceedance; confidence> | <唯一映射的 color / width / ...> | <label 1> |

Artifact 使用真实文件路径；禁止 `comparison.png#...` 伪 anchor。编号必须与 overlay label 映射一致。
低于 medium match confidence 或存在 renderer/role 争议的候选只保留在 JSON diagnostics，不进入本表，也不单独形成 semantic hard signal。

**类别汇总**

- Geometry：<pass/warn/fail/not_evaluated + atom counts + unverified properties>
- Typography：<pass/warn/fail/not_evaluated + atom counts + unverified properties>
- Surface/background：<pass/warn/fail/not_evaluated + atom counts + unverified properties>
- Border/radius：<pass/warn/fail/not_evaluated + atom counts + unverified properties>
- Shadow/effect：<pass/warn/fail/not_evaluated + atom counts + unverified properties>
- Icon：<pass/warn/fail/not_evaluated + atom counts + unverified properties>

**未验证项与限制**

- <不可从截图唯一反推的属性或归因；不得写成 Pass。>
- <未确认 capture 条件、metadata source errors、supplemental projection 缺口、mask 或 renderer 风险。>

**结果产物**

- 原子验收 JSON：<report.json>
- 整体缺陷标注图：<comparison.png；category 图例 + Top 10 区域>
- 全局 50% 对齐复核：<alignment-overlay.png>
- 透明纯差异层：<difference-only.png>
- 组件细节图：<comparison-components.png；每个非 Pass 分类最多三个 reference/aligned-actual/overlay/diff 面板>
- 可选响应式：<responsive-report.json/md + responsive-comparison.png；独立 verdict，不比较跨 viewport absolute position>
- 人工摘要：<report.md>
- 可选 debug：<side-by-side.png / aligned-reference.png / aligned-actual.png>
- 可选 legacy evidence：<legacy-report.json/md / legacy-heatmap.png / legacy-defect-mask.png>

**明确结论**

<引用 profile blocking rule 说明为何得到当前 verdict；说明能证明的可观察事实，以及不能证明的实现属性。>
