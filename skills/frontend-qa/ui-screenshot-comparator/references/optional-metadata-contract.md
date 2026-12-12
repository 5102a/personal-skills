# Optional Figma / DOM Metadata Contract

## Boundary

Reference/actual 截图始终必需；metadata 可缺失、单侧或局部。Canonical atom 只依赖 screenshot `aligned_px`。Metadata 只增强 region proposal、property observation、归因和 supplemental CSS/design projection；不得替代截图、覆盖 pixel evidence、创建 pass，或成为 screenshot-only 执行依赖。

## Schema 1.0

顶层 required 且只允许 `schema_version:"1.0"`、`sources[]`、`extensions{}`。Unknown field/schema/type/enum 使对应 source invalid；扩展只能放 `extensions`，不得影响 verdict。

每个 source required：

```json
{
  "source_namespace": "figma:file-key-abc",
  "side": "reference",
  "status": "valid",
  "errors": [],
  "renderer": {"kind": "figma", "name": "figma", "version": null},
  "capture": {"viewport": null, "dpr": null, "fonts": "unknown", "locale": "unknown", "theme": "unknown", "color_profile": "unknown", "data_animation_state": "unknown"},
  "coordinate_system": null,
  "regions": [],
  "provenance": {"source_type": "figma_layer_export", "source_uri": null, "captured_at": null, "tool": null},
  "source_confidence": {"score": 0.9, "level": "high", "basis": ["direct_export"]},
  "extensions": {}
}
```

Stable enum：side `reference|actual`；source status `valid|partial|invalid`；renderer `web|figma|unknown`；capture condition `known|unknown|not_applicable|mismatch`；confidence `high|medium|low`；identity mapping `mapped|unmapped|invalid`；value comparability `verified|unverified|incompatible`；conflict `none|conflict|unverified`。

允许 null：renderer version、capture viewport/DPR、coordinate system、provenance nullable fields、原始 source id、typed value unit、mapping coordinate transform id。其余 required 不可 null。`errors[]` 元素固定 `{code,message,field}`；valid source 必须空 errors，invalid source 至少一个 error。

Metadata source invalid 默认记录 gate detail/limitation 后继续 screenshot-only；只有用户要求 metadata 完整性时才阻断。

Capture condition 只有 provenance/observation confidence 达 high 且两侧可比较时才能标 `mismatch`。Verified renderer mismatch -> profile error；fonts/locale/theme/data-animation mismatch -> capture blocked；viewport/DPR mismatch 按 scale identity gate 路由；color-profile mismatch 按 deterministic ICC/not-evaluated 路由。未满足 proof 时必须保持 `unknown`，不得触发 mismatch gate。

## Coordinates And No-Guess Rule

Metadata bbox 统一 `{space_id,x,y,width,height}` 半开区间。CSS/design coordinates 只能在 source 提供且验证以下对象后映射：

```json
{
  "source_space_id": "reference_design",
  "source_unit": "design_px",
  "target_space_id": "reference_image_px",
  "kind": "affine_2d",
  "matrix_order": "row_major_2x3",
  "matrix": [2, 0, 0, 0, 2, 0],
  "verification": {"status": "verified", "method": "capture_manifest", "max_residual_image_px": 0}
}
```

Matrix `[a,c,e,b,d,f]` 表示 `x'=a*x+c*y+e`、`y'=b*x+d*y+f`。缺 viewport、DPR、export scale、scroll offset 或验证 proof 时禁止猜测；mapping 为 unmapped，相应 supplemental property 为 unverified，但 canonical aligned-px metric 继续执行。

## Namespaced Identity And Region Proposal

`stable_key` 在 source namespace 内唯一；规范 id=`source_namespace+"::"+stable_key`。Label、bbox、DOM selector、易变 Figma node id 不能单独作为稳定 identity。

Region required：`region_id/stable_key/source_id/label/bbox/atoms/source_confidence/extensions`。Atom required：`atom_id/stable_key/category/style_hints/observations/source_confidence/extensions`。Category 只允许 registry 六类。Metadata proposal 只有通过 registry screenshot edge/core evidence 验证后才能创建 canonical atom。

## Observation Projection

字体大小/字重增强建议分别使用 property `font_size`、`font_weight`，值为标准 CSS 数字或关键字。例如 DOM 可提供 `{"type":"number","value":16,"unit":"css_px"}` 与 `{"type":"number","value":600,"unit":null}`，Figma 可提供可追溯的字号/字重数值或名称。只有两侧 stable identity 已映射到同一 matched text-line、value comparability 为 `verified` 且 source/observation confidence 均为 high 时，才能报告精确 `fontSize/fontWeight` 差异；否则保持 supplemental `unverified`。这些 observation 可将截图中的 visual-height/weight 证据归因到 CSS `font-size/font-weight`，但不得创建 Pass、覆盖截图 verdict，或在没有截图证据时单独制造原子 Fail。

被消费 observation 必须投影到 atomic report：

```json
{
  "observation_id": "figma:file-key-abc::button.text.line_height",
  "source_namespace": "figma:file-key-abc",
  "source_id": "42:17",
  "stable_key": "button.text.line_height",
  "side": "reference",
  "property": "line_height",
  "value": {"type": "number", "value": 20, "unit": "design_px"},
  "source_confidence": {"score": 0.95, "level": "high"},
  "observation_confidence": {"score": 0.9, "level": "high"},
  "mapping_confidence": {"score": 0, "level": "low"},
  "mapping": {"identity_status": "mapped", "identity_method": "stable_key_only", "target_atom_id": "ui::button.typography", "value_comparability": "unverified", "coordinate_transform_id": null},
  "conflict": {"status": "unverified", "with_observation_ids": [], "reason": "units_not_comparable_without_verified_transform"}
}
```

三类 confidence 必须独立保存，score/level 一致：high>=.8、medium>=.5、否则 low。Mapping confidence 只评价跨坐标/atom mapping，不覆盖 source/observation confidence。

## Merge And Conflict

1. 同 namespace 只按 stable_key 合并；不同 namespace 必须有显式 mapping observation，禁止按 label/bbox 自动合并。
2. source id 只追踪原对象，不是跨导出 identity。多来源冲突全部保留，不做 last-write-wins。
3. Atom identity mapping 与 value comparability 独立：stable key 可定位 atom，但 design_px/css_px 没有 verified transform 时 value comparability 必须 unverified，不能宣称 conflict。
4. Bbox 越界、截图尺寸不符或 transform 未验证时 coordinate mapping invalid/unmapped；canonical screenshot atom 不受影响。
5. 只有 value comparability verified 后，metadata 与 pixel 可观察值冲突才加入 `metadata_pixel_conflict`；否则 property/conflict 均 unverified，不扣 penalty。
6. Metadata 缺失不扣 confidence；只有已提供 metadata 的可比较冲突或无效 mapping 影响相关 observation/supplemental property。
