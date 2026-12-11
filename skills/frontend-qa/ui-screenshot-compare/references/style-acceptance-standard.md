# Observable Atomic Style Acceptance Standard

## Profile 1.1

Profile必须引用 `ui-atomic-metrics` / schema `1.1` / `ui-atomic-v1.3.1`。Unknown或v1.0 fail-closed。当前两个profile各有21个 verdict metrics；`text_background_color_delta_e00` 只能是无threshold/issue的non-verdict diagnostic。

## Entity And Ownership

角色固定排他：`canvas|container|control|text_line|icon|divider`。DAG固定为 A role-free geometry containment tree/geometry IDs → B leaf roles（priority `divider>text_line>icon`）→ C controls → D remaining containers → matching/atoms。Parent与ID先于role冻结，禁止循环。

Text_line只拥有 typography line geometry/visual height/foreground/glyph edge/glyph weight；background verdict归parent surface。字体大小截图证据是 matched text-line 可观察高度差，只能归因到 `font-size-or-rendering`；精确 CSS `font-size` 需可选 metadata。字重截图证据由 glyph ink coverage 与 glyph stroke width 共同表达，只能归因到 `font-weight-or-rendering`；精确 CSS `font-weight` 数值需可选 metadata 证实。Icon拥有 geometry/icon；container/control拥有 geometry/surface/border/shadow；divider拥有 geometry/border；canvas只拥有surface。Spacing仅适用 container/control/icon/divider siblings，固定排序中后一实体唯一报告相邻pair。

## Thresholds And Sampling

阈值不放宽：geometry、line geometry 与 visual height 均为 1/2px；visual height `<=1px` 才视为字体大小可比并运行字重。Foreground/surface/border/icon colors 1.5/3 deltaE00；web-web glyph/icon/border edge .75/1.5，Figma-Web 1.5/3。字重的 Web-Web ink coverage `.015/.04`、stroke width `.25/.75px`；Figma-Web 分别 `.04/.10`、`.75/1.5px`，用于吸收跨渲染器栅格化差异；其它以profile为准。

采样参数完全固定在registry/profile：Lab D65 squared-CIE76 two-cluster，p10/p90 deterministic seeds，最多8轮、`1e-6`收敛、cluster0 assignment tie、farthest-yx empty reset；AA在linear-sRGB投影取p95并clamp `[0,1.25]`。Glyph weight 使用二值 glyph-group bbox 内墨迹占比，以及 glyph foreground 的 L2 distance-transform radius type7 p75 ×2，至少16 foreground samples。Flat core erosion2px、minimum16；rings 2px；shadow Gaussian5/sigma1/reflect101、halo1..8px、8x8 bins并排除邻实体。Mask/distance transform只允许bbox-local/cache。

## Verdict, Category And Report

Required not_evaluated不覆盖proven fail。Atom顺序 `fail>warn>not_evaluated>pass`；issue_types只来自evaluated warn/fail metric。Category atom_count=0 => not_evaluated，否则同顺序worst；pass+not_evaluated=>not_evaluated。Overall partial按profile转warn。

Entity tree必须完整，parent存在或canvas null，summary精确重算。Primary issue按 severity、exceedance ratio、confidence、metric name固定tie-break；CSS family映射唯一，overlay编号一致。Confidence必须引用实际match/renderer evidence。

## Performance And Golden Release

每侧entities<=1000，K<=32E，`charged_local_pixel_visits<=4P`；local crop每次逐像素pass仅cache miss计费，cache hit不重复。复杂度 `O(P+ElogE+K+charged)`。

Golden门槛：single-variable expected tuple precision=recall=1.0；font-size 单变量必须使 visual-height 指标 Warn/Fail、成为该实体 primary issue，并使 ink/stroke 均 `not_evaluated:font_size_not_equivalent`；font-weight 单变量必须先使 visual-height Pass，再使 ink/stroke 均 evaluated 且至少一项 Warn/Fail；AA-only 时三项均 Pass；AA geometry/hard=0；divider precision/recall=1.0；page icon FP=0；real fixture role precision/recall>=.95、parent accuracy>=.95、hard precision=1.0/recall>=.95、entity count exact。缺annotation或只断言metric>0即失败。
