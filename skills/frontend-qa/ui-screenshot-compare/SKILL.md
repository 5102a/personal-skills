---
name: ui-screenshot-compare
description: 同状态 Web 或 Figma-Web 双截图样式验收，单图缺证则停。排除自然图。
---

# UI Screenshot Compare

## Use When

- 用户提供基准截图与实际截图，要求验收 UI 还原度、定位样式偏差或生成 CI 可消费的原子报告。
- 比较同一 UI 状态的 Web-Web 截图，或 Figma 设计稿与 Web 实现截图。
- 可选 metadata 存在或缺失均可执行；两张截图始终是必需输入。

## Do Not Use When

- 用户需要判断自然图片是否语义相同。
- 用户要求自动打开页面、登录、操作或生成截图；应先使用浏览器自动化能力。
- 两图存在缩放、旋转、透视或大范围内容变化；安全对齐只处理整数平移，并裁剪平移后的共同交集。
- 用户需要直接修改前端代码；本 Skill 只检测和报告。

## Inputs And Routing

- 必需：`reference`、`actual` 两张本地截图；缺少任一张即停止。
- 可选：`mask`；Figma layer JSON；DOM computed-style JSON。metadata 可部分提供，格式见 `references/optional-metadata-contract.md`。
- Screenshot-only 不需要 viewport、DPR、CSS/design 坐标或 metadata；canonical spatial metrics 固定使用安全交集的 `aligned_px`。
- metadata 中只有通过 schema 校验且 high confidence 的 renderer/capture facts 才参与路由：renderer 与所选 profile 不一致为 `error`；字体、locale、theme 或数据/动画状态已验证不一致为 `blocked`；viewport/DPR 不一致仅在 scale gate 证明 identity scale 时允许继续，并明确降级 supplemental projection。
- 若截图带可用 ICC profile，先按相对色度意图转换到 sRGB，再计算颜色原子；raw 与 normalized DeltaE、ICC hash 和 correction 必须同时保留。已验证颜色空间不一致但 ICC 缺失或转换失败时，颜色 metrics 为 `not_evaluated`，不得用 raw RGB/Lab 冒充归一化结果。
- 输出目录 `output` 未指定时使用当前目录下的 `ui-diff-result`。
- 默认 `--pair web-web`；Figma 设计截图对 Web 实现使用 `--pair figma-web`。renderer 不明时先确认来源。

## Standard Flow

1. 阅读 `references/pipeline-gates.md`，运行只读前置检查：
   ```bash
   python3 scripts/check_prerequisites.py --reference <reference> --actual <actual> --output-dir <output>
   ```
2. 依赖缺失时只说明隔离环境安装命令，未获授权不得安装。Windows 直接运行前置检查、比较和校准 CLI 时，若未配置 OpenBLAS 或 OpenMP 线程数，进程内默认用一个 OpenBLAS 线程。已有设置优先，作为模块导入时保留宿主配置。对照时记录线程设置。
3. 默认只需两张截图，输出 `report.json`、`report.md`、整体标注 `comparison.png`、50% 对齐复核 `alignment-overlay.png`、透明纯差异 `difference-only.png` 与组件细节 `comparison-components.png`：
   ```bash
   python3 scripts/compare_ui.py <reference.png> <actual.png> -o <output> --summary
   python3 scripts/compare_ui.py <figma.png> <web.png> --pair figma-web -o <output> --summary
   ```
4. Fidelity 先检查 raw dimensions；差异超过0.5%时标记 `fidelity_capture=warn` 并建议按 Figma viewport 重截。之后只做安全整数平移与交集裁剪；Figma-Web profile 可吸收最多64px的截图原点偏差。全流程禁止 resize、缩放归一化、旋转、透视和非刚性配准。
5. 需要响应式验收时读取 `references/responsive-acceptance.md`，重复传入 `--responsive-actual`；不同 viewport 不比较 absolute position：
   ```bash
   python3 scripts/compare_ui.py figma.png web-design-size.png --pair figma-web -o result \
     --responsive-actual web-tablet.png --responsive-actual web-mobile.png
   ```
6. 首次用 `--summary` 读取状态、总裁决、分类、异常数、限制与风险。blocked/error 先读 errors，实体或候选超限时不得据此判定通过。按 `report_path` 和 `report_sha256` 核对完整报告，按需读取证据。省略该选项仍打印完整报告，纯 `--legacy` 不支持摘要。按 `references/output-format.md` 核对 Top 10 编号、分类图例、整体框、50% 叠加、纯差异与组件面板。默认定位是人工验收辅助，不直接作为 CI hard gate。

## Advanced Options

- metadata 是可选增强：`--figma-metadata <layer.json>`、`--dom-metadata <computed-style.json>`；缺失不阻塞截图分析。
- `--debug-artifacts` 才写 aligned/side-by-side；`--legacy-evidence` 才附加 `legacy-*` 像素热力与定位证据。默认原子流程不执行 legacy SSIM/DeltaE/edge pipeline。
- 只运行旧像素模式使用 `--legacy`。旧 `--reference/--actual/--atomic/--reference-renderer/--actual-renderer` 仍兼容，但不要与 positional/`--pair` 冲突。
- mask 可重复；覆盖已有产物必须先获授权再传 `--force`，guard 会检查默认、高级和旧版本的全部已知产物。
- 已通过独立门禁的 legacy calibration 只影响 `--legacy-evidence`，不改变 atomic verdict：
   ```bash
   python3 scripts/compare_ui.py <reference> <actual> -o <output> --legacy-evidence \
     --legacy-calibration-profile <accepted-profile.json> \
     --legacy-calibration-report <accepted-report.json>
   ```

## Interpretation Rules

- 验收对象是截图中可观测的样式原子，不是 CSS、设计 token 或 DOM 实现的逐字段相等。
- 不允许只凭 `overall_score`、单个热力区域或 metadata 下结论；raw 与 normalized evidence 必须同时保留。
- `pass` 表示已验证的可观测 metric 落在当前 profile 阈值内，不证明隐藏实现相同；`warn` 表示接近阈值或证据置信度不足；`fail` 必须有可复核截图证据和足够 confidence。
- 无法从截图唯一反推的具体 property 标为 `unverified`，不得猜测或贡献 pass；低 confidence 只能 `warn/not_evaluated`。
- 字体大小以 `text_visual_height_delta_aligned_px` 独立验收，归因写作 `font-size-or-rendering`；只有该指标 `<=1 aligned_px`（Pass）时，才计算 `glyph_ink_coverage_ratio_delta` 与 `glyph_stroke_width_delta_aligned_px` 字重证据，否则两项字重为 `not_evaluated:font_size_not_equivalent`。只有 Figma layer/DOM computed style 提供可比较的 `fontSize/fontWeight` 时，才补充精确数值差异，且 metadata 不覆盖截图 verdict。
- Profile schema/field/enum/单位不兼容必须 `error`；禁止静默回落到 built-in default。
- 对齐后的高分不得掩盖原始尺寸差异；所有尺寸、形状、字体、颜色和阴影 metric 只能读取原图经整数平移后的共同交集。禁止自动 resize、缩放归一化、拉伸、旋转、透视或非刚性配准。
- 整页先对 Sobel 结构边缘执行 FFT normalized cross-correlation，在允许范围内搜索最大重合的整数 translation；`alignment-overlay.png` 用 50% alpha blend 暴露重影。对齐不可信或命中搜索边界时必须 blocked/降级，不能直接比较。
- CSS/design projection 只有 transform 已验证时才可输出，且不参与 canonical verdict；禁止猜 DPR/export scale。
- 1.1 profile 内置阈值只是通用起点，CI 阻断前必须通过带 entity annotations 的 golden precision gate。
- 默认定位是人工 UI 验收辅助：未完成项目级截图集校准与 annotation gate 前，不得把内置阈值直接作为 CI hard gate。
- `comparison.png` 负责整页区域定位；`difference-only.png` 对全局对齐交集执行绝对差分，完全相同像素 alpha=0，差异像素按幅度显示；`comparison-components.png` 按非 Pass 分类最多展示三个组件的 reference/aligned-actual/50%-overlay/diff，并优先保留 control/icon 代表。组件样式证据允许在 matched entity bbox 内再搜索最多 ±4px 的局部整数 translation；同一 transform 必须进入 edge 类样式 metric 和组件面板，低分、低重叠或命中边界时不得应用。Geometry position/spacing 始终使用局部对齐前的全局坐标，不能被局部对齐抹掉。所有面板保持 1:1 原始像素，不足只补边、过大只裁剪，补边不参与 metric。
- 整体图叠在 actual 截图上，leaf issue 优先上溯到最近 container/control，没有组件祖先则聚合到 text line，再按 display entity 去重；只允许使用 actual-side bbox，跨侧联合框只能用于度量证据。Icon 必须通过原尺寸 mask 的 1:1 裁剪/补边形状兼容门禁后才允许匹配，禁止把不同图形仅按位置/尺寸强配。
- Badge/Tag/Pill 等紧凑复合元素以“小型闭合色块或轮廓 + 内部文字”识别为 control，复用 geometry、surface、border/radius 原子；已满足 icon 证据者保持 icon 优先。

## References

- `references/pipeline-gates.md`：执行前必读。
- `references/style-acceptance-standard.md`：原子定义、阈值和裁决语义。
- `references/metric-registry.md`：固定 entity roles/matching、atom ownership、required metrics、性能与 golden gates；原子阶段必读。
- `references/optional-metadata-contract.md`：提供 metadata 时读取。
- `references/output-format.md`：最终输出前必读。
- `references/responsive-acceptance.md`：提供多尺寸 Web 截图或要求响应式验收时读取。
- `references/optimization-contract.md`：存在校准请求或清单时读取。

## Scripts And Assets

- `scripts/check_prerequisites.py`：只读环境与截图检查。
- `scripts/compare_ui.py`：默认原子验收 CLI；仅按开关生成高级产物。
- `scripts/legacy_evidence.py`：显式 opt-in 的 legacy SSIM/DeltaE/edge 证据。
- `scripts/atomic_profile.py`：严格 profile/registry/schema/renderer pair 校验与 hash 记录。
- `scripts/atomic_scale.py`：只读 raw-extent consistency 诊断；不创建任何重采样副本。
- `scripts/atomic_metrics.py`：执行器入口；必须符合 v1.1 entity-first registry，glyph component 不得直接 hard signal。
- `scripts/atomic_acceptance.py`：required union、confidence、threshold 与 blocking-rule 聚合。
- `scripts/atomic_capture.py`：verified capture mismatch 路由与已验证坐标投影。
- `scripts/atomic_color.py`：ICC 读取、hash、到 sRGB 的确定性归一化与审计信息。
- `scripts/responsive_checks.py`：不同 Web viewport 的横向裁剪、同级重叠与 compact-control 样式连续性检查；不比较跨 viewport 绝对坐标。
- `scripts/metadata_loader.py`：可选 Figma/DOM metadata 校验；无效来源降级为 screenshot-only；metadata bbox 只有与截图检测原子建立像素 IoU 证据后才可增强定位。
- `scripts/calibrate.py`：仅校准 legacy heatmap/localization 参数，不自优化 atomic verdict。
- `assets/templates/profiles/`：renderer profile。
- `assets/templates/atomic-report.json`：稳定原子报告示例。
- `assets/templates/final-report.md`：用户可读报告模板。
