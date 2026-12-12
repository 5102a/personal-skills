# Pipeline Gates

## Input/Profile

两张同一状态截图必需；renderer/profile mismatch error，verified capture mismatch blocked。Alignment 及任何后续验收只允许原图上的整数 translation 与共同交集 crop；禁止 resize、缩放归一化、拉伸、旋转、透视或非刚性配准。Profile必须schema1.1、registry1.1、`ui-atomic-v1.3.1`，精确21 verdict metrics；v1.0或残留text-background threshold必须fail-closed。

全局 translation 使用原始 Sobel edge map 的 FFT normalized cross-correlation 搜索最大结构重叠，再在候选附近用原图 pixel/edge score 精排。必须输出 `alignment-overlay.png`（50% alpha blend）供人工检查重影。组件样式证据可在 matched entity bbox 内执行第二次最多 ±4px 的局部整数 translation；同一 transform 必须同时进入 edge 类样式 metric 与组件面板，且带 score/overlap/boundary 门禁。Geometry position/spacing 始终取局部对齐前坐标。

## Entity/Matching

严格执行 A role-free geometry tree/IDs → B `divider>text_line>icon` → C control → D container。角色排他，冲突记录；glyph primitive不产生hard signal。Matched-parent+role分桶，按registry规范化cost；K<=32E，超过blocked，不截断。Missing/extra只允许role-confidence>=.8 semantic entity。

## Sampling/Ownership

Profile的clustering/AA/flat/ring/shadow/glyph-weight参数必须全部被report回写。Text background只作diagnostic；background归parent surface。字体大小由 matched text-line 可观察高度独立验收；只有两侧高度差 `<=1 aligned_px` 时才允许字重裁决，否则两项字重必须 `not_evaluated:font_size_not_equivalent`。字重不能由颜色深浅或 metadata 单独判定。Spacing仅由后一相邻eligible sibling拥有。同一entity metric只能出现一次。

## Verdict/Output

Required not_evaluated不擦除fail；issue_types只来自warn/fail metric。Category零atom=not_evaluated，否则worst。Complete report必须有完整tree、精确summary、performance accounting、atoms/hard/top issues/category/overall/artifacts；primary metric tie-break和overlay编号必须确定。

组件与响应式可视化同样禁止缩放：只可 1:1 平移、裁剪或补边。组件必须输出 reference/aligned actual/50% overlay/diff，并记录 local shift/score/bounds；展示补边不得进入 metric。纯差异图必须让相同像素完全透明，只显示非零绝对差异。Report 必须写 `extensions.visualization.pixel_policy.scale=1.0`、`resampling=false`。

## Performance/Golden

每侧entity<=1000、K<=32E、charged-local visits<=4P；计数为cache miss上每个local pixel pass，cache hit为0。Golden发布门槛：single-variable tuple P/R=1.0；AA geometry/hard=0；real role P/R>=.95、parent>=.95、hard precision1.0/recall>=.95、entity count exact。任一不达即blocked。
