# Atomic Metric Registry

## Identity And Compatibility

- `registry_id`: `ui-atomic-metrics`
- `schema_version`: `1.1`
- `algorithm_version`: `ui-atomic-v1.3.1`

本文件是 entity、matching、style ownership、metric、report 和性能门禁的唯一权威。Profile/report 必须精确引用三元组。v1.0 必须 `unsupported_schema_version` fail-closed；v1.1 旧 profile 若仍含 `text_background_color_delta_e00` threshold 也必须 `profile_metric_set_mismatch`，不得静默消费。

## Canonical Inputs

Canonical 输入为两张同尺度 aligned screenshots、valid/ignore mask 与可选 metadata。颜色统一解码为 sRGB，计算颜色距离前转 CIE Lab D65；luminance/滤波使用 linear-sRGB `Y=.2126R+.7152G+.0722B`。空间只用 `aligned_px`；bbox 为半开 `{x,y,width,height}`。Alignment、matching、metric 与 artifact 全部禁止 resize；唯一允许的空间变换是整数平移和原图共同交集裁剪，展示不足时可补边但补边不进入 metric。

全局整数 translation 以 Sobel edge map 的 FFT normalized cross-correlation 估计最大重合，再用原图 pixel/edge score 精排；50% alpha blend 只提供可视复核。组件样式证据在 matched entity 的两侧原始 bbox 内，以 entity mask 排除邻近内容后最多搜索 ±4px integer translation，并把同一 transform 同时用于 edge 类样式 metric 与组件面板；mask 完全一致走 shift=0 快路径，低分、低重叠或命中边界时回退 bbox-local identity evidence 并记录 `not_evaluated`。position/spacing/anchor 等 geometry metric 固定使用局部对齐前的 `aligned_px` 坐标。纯差异层使用 `abs(reference-actual)`；相同像素透明，非零差异可视化，不单独贡献 verdict。

### Finite sample estimator

所有p10/p90/p95/median统一使用 `sorted_linear_interpolation_type7`，禁止依赖库默认。Finite samples升序为`x[0..n-1]`：n=0=>not_evaluated；n=1=>任意q返回x[0]；n>=2时`h=(n-1)q,j=floor(h),g=h-j,result=(1-g)x[j]+g*x[min(j+1,n-1)]`。Median固定q=.5。NaN/Inf触发`nonfinite_sample` contract error，不能静默丢弃；vector median逐channel使用同一estimator。

## A-B-C-D Role DAG

Role 固定且排他：`canvas|container|control|text_line|icon|divider`。不得跨 phase 回写前序结果。

### Phase A: primitives and role-free geometry tree

1. 生成bbox-local/sparse raw edge、closed contour、flat candidate、glyph component；kind order固定`closed_contour=0,flat_surface=1,glyph_group=2,raw_edge=3`。
2. Proposal mask必须非空且bbox width/height>0。Anchor为mask foreground pixel center算术均值：`ax=sum(x+.5)/n,ay=sum(y+.5)/n`。按`(y,x,width,height,kind_order,ay,ax)`贪心合并IoU>=.9且四条bbox edge最大delta<=1px的proposal；union mask/bbox后重算anchor，group kind沿用最早项。
3. Parent是半开bbox包含anchor且面积严格大于child bbox的最小geometry node；tie-break`(area,y,x,width,height,kind_order,ay,ax,proposal_index)`，无候选则canvas。Proposal index是merge后按`(y,x,width,height,kind_order,ay,ax)`的zero-based顺序。
4. Geometry ID在role前按root preorder生成，siblings使用同一tuple再以proposal index收尾，格式`<side>:g<6-digit-index>`。后续tie-break只用冻结ID。

### Phase B: leaf roles

对未占用 geometry/glyph groups按固定 priority `divider -> text_line -> icon` 判定；同候选多命中时取 priority 最前者并记录 `role_conflict_resolved`，不得多角色。

| role | evidence components | fixed confidence / accept |
|---|---|---|
| divider | `aspect,thickness,continuity`，唯一公式见下 | `.40*aspect+.30*thickness+.30*continuity >=.80` |
| text_line | `baseline,overlap,gap,projection`，唯一公式见下 | `.40*baseline+.30*overlap+.20*gap+.10*projection >=.75` |
| icon | `compactness,closed,area_bound,extent_bound,nontext`，唯一公式见下 | `.30*compactness+.25*closed+.20*area_bound+.15*extent_bound+.10*nontext >=.75`且bound/nontext均1 |

Glyph grouping：components按 `(bottom_y,x,width,height)`；join条件 baseline distance `<=max(2,.25*median_height)`、vertical overlap/min-height `>=.5`、gap `<=max(4,1.5*median_height)`。Join cost `.5*baseline_norm+.3*(1-overlap)+.2*gap_norm`，tie用 line最小 `(y,x)`。至少两个 glyph，或 metadata 与连续投影双重佐证。Page/full geometry 永不 icon；glyph component 永不单独 hard signal。

上表score的唯一normative展开如下；所有输出最终clamp `[0,1]`，任何required mask为空或w/h/area/parent维度为0则role rejected：

- `long_axis_covered_ratio=occupied_long_axis_bins/long_side`，input=`raw_edge ∪ flat_foreground` local mask；bin为长轴整数列/行，至少1 foreground pixel即occupied。
- `closed_coverage=unique_contour_pixel_count/max(2*(w+h)-4,1)`，input是一像素8-connected traced contour；trace回到start且前驱相同才closed。
- Divider input mask固定为bbox-local `raw_edge ∪ flat_foreground`，divider bbox为该mask foreground pixels的tight half-open bbox。Mask为空或bbox width/height任一为0 => role rejected。`width>=height`（相等时也选horizontal）则orientation=horizontal、`long=width,short=height`；否则vertical、`long=height,short=width`。唯一公式：`aspect_score=clamp(((long/short)-8)/8,0,1)`；`thickness_score=clamp((3-short)/2,0,1)`，分母明确为2 aligned_px；`continuity_score=clamp(occupied_long_axis_bins/long,0,1)`。任何除数<=0均reject，不返回score。
- Text：input=`glyph_group_union_mask`；`median_height=type7(q=.5)`；`dispersion=(max(bottom)-min(bottom))/median_height`；baseline=`1-dispersion/.25`。相邻glyph overlap=`max(0,min(bottoms)-max(tops))/min(heights)`，overlap score=`type7(q=.5)`；gap score=`1-max(nonnegative_adjacent_gaps)/max(4,1.5*median_height)`；projection=`occupied_x_bins/line_bbox_width`。少于2 glyph且无双重佐证则rejected。
- Icon input=`filled_closed_contour`，无closed contour则Phase-A proposal mask；`compactness_score=(mask_area/bbox_area)/.15`；closed为closed且coverage>=.80；area-bound为`mask_area/parent_bbox_area<=.05`；extent-bound为`max(w/parent_w,h/parent_h)<=.35`；nontext iff text role rejected。四个binary component固定0/1。

### Phase C: controls

仅对未占用geometry node，input=Phase-A union mask：`bounded=1` iff mask_area/geometry_parent_bbox_area<=.25；`aspect=w/h,compact=clamp(1-abs(log(aspect))/log(4),0,1)`；`child=1` iff有Phase-B text_line/icon descendant；`contour=closed_coverage`，无closed contour为0。Confidence=`.35*bounded+.25*compact+.25*child+.15*contour`，要求>=.75且bounded=child=1；分母0则rejected。

大画布中的 Badge/Tag/Pill 不得因 page-level `.004P` 最小面积被丢弃：`16<=width<=240`、`12<=height<=80`、长宽比<=8 的 compact flat surface 可进入 geometry proposals；compact closed contour 还要求 contour-area/bbox-area>=.45 且 closed-coverage>=.55。若候选与已接受 icon proposal IoU>=.80，保持 icon 优先，不进入 compact control 分支。只有包含 text_line/icon semantic child 的候选才可成为 control，纯色紧凑干扰块不得成为 control。

### Phase D: remaining containers and canvas

未占用geometry node：`contour=closed_coverage`；flat-core Lab samples逐channel取type7 median，sample到median Lab的deltaE00再取type7 q=.5为`flat_core_spread`，`flat=clamp(1-flat_core_spread/2,0,1)`，不足16 samples则flat=0；`containment=1` iff包含semantic descendant。Confidence=`.45*contour+.35*flat+.20*containment`，要求>=.65。Root canvas confidence=1；其它分母0则rejected。

## Entity Matching

先 canvas，再 matched parent bucket内 `container|control`，最后 bucket内 `text_line|icon|divider`，只匹配同 role。每个量定义如下：

- `center_delta = hypot((cx_r-pr.x)/pr.w-(cx_a-pa.x)/pa.w, (cy_r-pr.y)/pr.h-(cy_a-pa.y)/pa.h)/sqrt(2)`；分母为各自 matched parent width/height。
- `size_delta = (abs(w_r/pr.w-w_a/pa.w)+abs(h_r/pr.h-h_a/pa.h))/2`。
- Matching cost 中可将 actual bbox 数值映射到 reference parent：`x'=pr.x+(x_a-pa.x)*pr.w/pa.w`、`y'=pr.y+(y_a-pa.y)*pr.h/pa.h`、`w'=w_a*pr.w/pa.w`、`h'=h_a*pr.h/pa.h`，仅用于寻找对应实体，绝不生成变换图像或贡献尺寸 verdict；`shape_delta=1-IoU(ref_bbox,mapped_actual_bbox)`。Canonical 尺寸 verdict 只使用双方原图检测 bbox 在 `aligned_px` 中的 raw width/height delta。
- `style_delta` 是双方 role evidence component vector 的 mean absolute delta；每 component 已在 `[0,1]`，分母为 component count。
- `order_delta=abs(ref_sibling_index-act_sibling_index)/max(max(ref_count,act_count)-1,1)`。

Container/control cost=`.40*center+.30*size+.20*shape+.10*style`，accept `<=.25`；leaf cost=`.40*center+.25*size+.15*shape+.10*style+.10*order`，accept `<=.35`。Icon candidate 进入 cost 前还必须通过可见形状门禁：各自 tight local mask 以原始 1:1 像素居中到32x32，过大则中心裁剪、过小则补零，四周目标 padding 为2px；以3x3 kernel dilation吸收 renderer stroke/AA 差异，binary IoU 必须 `>=.35`。禁止缩放 mask，否则不是同一元素，不得仅因位置接近而匹配。Candidate先按 `(matched_parent_pair,role)` 分桶，x-center排序并以 cost lower-bound对应的 center窗口枚举；每 reference最多32个 feasible candidates，若真实 feasible 数超过32则 gate blocked，禁止截断。K为通过语义门禁后枚举的候选且 `K<=32E`；sort `(cost,ref_geometry_id,act_geometry_id)` 后 greedy one-to-one。复杂度 `O(E log E+K)`。

Match confidence=`clamp(1-cost/threshold,0,1)*min(role_confidence)`。Canonical matched ID按 accepted match的 ref geometry ID排序生成 `entity:m<6-digit-index>`；单侧 unmatched分别为 `entity:r...|entity:a...`。只有 unmatched role confidence `>=.80` semantic entity可 missing/extra；canvas/primitive/glyph永不产生。

## Style Ownership

同一 `(entity_id,metric_name)` 只出现一次：

| role | atom ownership |
|---|---|
| canvas | `surface.canvas` |
| container/control | `geometry.box`; applicable `geometry.spacing`,`surface.solid`,`border.outline`,`shadow.outer` |
| text_line | `typography.line`（line geometry + visual height + foreground + glyph edge + glyph weight） |
| icon | `geometry.box`; applicable `geometry.spacing`; `icon.vector_like` |
| divider | `geometry.box`; applicable `geometry.spacing`; `border.divider` |

`geometry.spacing` 只适用于 matched `container|control|icon|divider` siblings。Sibling按 `(y,x,width,height,geometry_id)`；只测相邻 pair，**后一实体**是唯一 owner并报告 metric，前一实体不报告。无前序 matched sibling则 atom not_applicable，避免重复与漏检。

| subtype | required metrics |
|---|---|
| geometry.box | `entity_position_delta_aligned_px`,`entity_size_delta_aligned_px` |
| geometry.spacing | `entity_spacing_delta_aligned_px` |
| typography.line | `text_line_anchor_delta_aligned_px`,`text_line_box_size_delta_aligned_px`,`text_baseline_delta_aligned_px`,`text_visual_height_delta_aligned_px`,`text_foreground_color_delta_e00`,`glyph_edge_distance_aligned_px`,`glyph_ink_coverage_ratio_delta`,`glyph_stroke_width_delta_aligned_px` |
| surface.canvas/surface.solid | `surface_core_color_delta_e00`,`surface_coverage_ratio_delta` |
| border.outline | `border_edge_distance_aligned_px`,`radius_edge_distance_aligned_px`,`border_core_color_delta_e00` |
| border.divider | `border_edge_distance_aligned_px`,`border_core_color_delta_e00` |
| shadow.outer | `shadow_offset_delta_aligned_px`,`shadow_extent_delta_aligned_px`,`shadow_opacity_profile_rmse` |
| icon.vector_like | `icon_edge_distance_aligned_px`,`icon_core_color_delta_e00` |

`text_background_color_delta_e00` 只允许出现在 `diagnostics[]`，`affects_atomic_verdict=false`、无 threshold/issue_type；背景 verdict只归最近 parent surface。

## Deterministic Local Sampling

所有参数必须写入 profile `algorithm_parameters` 与 report metric/diagnostic parameters：

- Two-cluster：line local有效像素转Lab D65；linear luminance p10/p90由type7 estimator得到，seed取与quantile值absolute distance最小的sample，tie `(y,x)`。Lloyd squared-CIE76，centroid为Lab算术均值；assignment等距归cluster0；最多8轮，max-channel centroid delta `<1e-6`收敛。空簇重置为距非空centroid最远sample，tie `(y,x)`。Foreground按glyph-mask overlap ratio高者；tie取linear luminance低者；再tie取cluster index小者。
- AA endpoint：在linear RGB，对glyph-overlap sample计算`t=dot(pixel-bg,fg-bg)/max(dot(fg-bg,fg-bg),1e-12)`；p95使用type7 estimator，`t95=clamp(p95,0,1.25)`；endpoint=`bg+t95*(fg-bg)`后转Lab。Background只作non-verdict diagnostic。
- Flat core：owner bbox向内 erosion 2px，排除所有 child foreground、inside/outside rings及它们1px dilation；至少16 samples，Lab median absolute deltaE spread `<=2`。
- Border：从一像素 contour分别向内/外取 Euclidean distance `[0,2)` 的2px rings；8-connect、constant-0 crop padding。Color只取 inside ring。
- Shadow：仅 container/control。Owner exterior halo `[1,8]px`，linear luminance先用5x5 Gaussian、sigma=1、reflect101；8 compass directions，每方向8个1px radial bins取median。排除 owner、所有 semantic child/neighbor mask及其1px dilation、outside ring；有效样本少于16则 not_evaluated。
- Distance transform cache key=`(side,geometry_id,crop_bbox,mask_kind)`；相同 key首次访问计费，命中不重复计费。

## Metrics, Verdict And Aggregation

Metric公式：position=center max delta；size=width/height max delta；spacing=唯一前序 sibling pair四侧 gap max delta；line anchor/box/baseline来自 grouped line；text visual height=`abs(reference text-line bbox height - actual text-line bbox height)`；颜色为 CIEDE2000；edge为 bbox-local symmetric chamfer linear p95；surface coverage为flat-core ratio delta；shadow为8x8 profile offset/extent/RMSE。只有 visual height `<=1 aligned_px` 时 glyph ink/stroke 才可评估；否则二者为 `not_evaluated:font_size_not_equivalent`。Glyph ink coverage=`foreground pixel count / glyph-group bbox area`，metric 为两侧绝对差；glyph stroke width=`2 * type7(L2 distance-transform radius samples, p75)`，metric 为两侧绝对差，少于16个foreground samples则 not_evaluated。Figma glyph edge/weight仅 matched text_line typography evidence/diagnostic，不参与 bbox/matching/hard signal，也不掩盖颜色/position。

Atom completeness=`required/evaluated/not_evaluated/ratio`。Verdict：任一 fail=>fail；否则warn=>warn；否则required not_evaluated=>not_evaluated；否则pass。Issue types只由 evaluated warn/fail metric产生。

Category aggregation：atom count=0 => `not_evaluated`；否则按 `fail > warn > not_evaluated > pass` 取 worst。Pass与not_evaluated混合为not_evaluated。Overall沿 profile rules：任何fail=>fail；否则warn=>warn；否则存在pass+not_evaluated=>warn；全not_evaluated或零atom=>not_evaluated；全pass=>pass。

Confidence的 region localization来自实际 match，renderer certainty来自实际 renderer evidence，禁止固定 high。

## Complete Report And Actionability

`entities[]` 必须包含完整 semantic tree（双方所有 matched/unmatched entities），每个非canvas parent存在于同数组；canvas parent=null。Summary的 reference/actual/matched/unmatched/role counts必须由 entities数组精确重算。

每 entity/severity只保留一个 primary issue。若该实体因 `font_size_not_equivalent` 跳过字重，`text_visual_height_delta_aligned_px` 固定优先为 primary；其它候选按 severity `fail>warn`，再 `exceedance_ratio=normalized/warn_max`（warn则 `normalized/pass_max`，零分母且normalized>0为+inf），再 confidence降序，再 metric name升序。Primary category由 metric唯一映射；CSS families只能使用 registry category映射。Issue按 severity、exceedance、confidence、entity ID编号 `UI-001...`，overlay label为同一序号。

CSS mapping：geometry=`position|width|height|gap|margin|padding`；typography=`font-size|font-weight|line-height|letter-spacing|color`，其中 visual height 专门映射 `font-size`，glyph ink/stroke 两项专门映射 `font-weight`；surface=`background-color|background-image|opacity`；border=`border-width|border-style|border-color|border-radius`；shadow=`box-shadow|filter`；icon=`width|height|color|fill|stroke`。截图只支持 `font-size-or-rendering` / `font-weight-or-rendering` 归因，精确 CSS 数值依赖 verified optional metadata。Artifact只能文件路径，禁止PNG伪anchor。

## Performance Gate

`charged_local_pixel_visits` 是 cache miss时对 local crop逐像素读取、morphology pass、filter pass或distance-transform pass的像素数之和；每一pass分别计费，cache hit为0。两侧总计必须 `<=4P`，P为两侧 aligned valid pixel count之和；entity每侧<=1000、K<=32E，否则 atomic evidence gate blocked。Report必须写 charged值、P、ratio、cache hits/misses和candidate K。时间 `O(P+E log E+K+charged_local_pixel_visits)`，空间 `O(P+E+max_local_crop)`。

## Golden Release Gate

必须有 frozen annotations：

- 每个 single-variable fixture（font-color/background/border/shadow/icon）对 expected `(role,category,metric,verdict)` tuple 的 precision=1.0、recall=1.0，unexpected issue/hard signal=0。
- Font-size-only：visual height 必须 Warn/Fail且为 primary，ink/stroke 必须 `not_evaluated:font_size_not_equivalent`。Font-weight-only：visual height 必须 Pass，ink/stroke 均 evaluated 且至少一项 Warn/Fail。
- AA-only：geometry issue=0、hard signal=0，visual height/ink/stroke均Pass，允许的 glyph diagnostic只在 annotated matched text_line。
- Divider role precision/recall=1.0；page/full-container icon false positive=0。
- Real annotated fixture：entity role precision/recall均>=.95，parent accuracy>=.95，hard-signal precision=1.0、recall>=.95；reported hard signals `<= annotated semantic breaks`，entity counts逐侧落在 annotation exact count（无容差）。
- Compact component fixture：至少20个 annotated Badge/Tag/Pill，并包含无 semantic child 的紧凑干扰块；control detection precision>=.95、recall>=.95，匹配以 bbox IoU>=.80 计 true positive。Renderer 容差仍由 profile 的 geometry/color/edge thresholds 控制，不以 raw pixel equality 替代。

任一 fixture缺 annotation、任一数值门槛不达或仅断言 metric>0，release gate失败。
