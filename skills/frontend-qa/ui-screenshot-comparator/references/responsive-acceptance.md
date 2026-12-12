# Responsive Acceptance

## Two-stage routing

1. Fidelity stage：Figma/reference 与 primary Web actual 应使用相同 raw pixel dimensions；宽高差异最大值 `<=0.5%` 为 pass，超过则 `extensions.fidelity_capture.status=warn` 并要求优先按设计 viewport 重截。安全 alignment/crop 仍可用于诊断，但不得把交集尺寸冒充原始同尺寸。
2. Responsive stage：primary Web actual 加至少一个 `--responsive-actual`，且至少存在两个不同 viewport dimensions。不同尺寸不比较 absolute position；只检查布局健壮性与紧凑组件样式连续性。

```bash
python3 scripts/compare_ui.py figma.png web-design-size.png --pair figma-web -o result \
  --responsive-actual web-tablet.png \
  --responsive-actual web-mobile.png
```

## Screenshot-only checks

- `component_edge_clipping`：紧凑前景组件接触横向 viewport 边缘，fail；不把正常纵向滚动截断当成响应式失败。
- `component_overlap`：同 semantic parent 的 control/text/icon 交叠面积超过较小组件25%，fail。
- `compact_control_style_changed`：按稳定阅读顺序匹配 compact controls；fill DeltaE00 >3、height >2px 或 aspect-ratio delta >25% 开始 warn，分别超过6、4px、40%为 fail。
- `compact_control_count_changed`：不同 viewport control 数量变化为 warn；可能是合法显隐，需 metadata/annotation 才能升级或忽略。

## Verdict boundary

- Responsive verdict 与 atomic fidelity verdict 分开，不参与原子 overall verdict。
- 输出 `responsive-report.json`、`responsive-report.md`、`responsive-comparison.png`；主 `report.json` 在 `extensions.responsive` 和 `artifacts` 中引用。
- 少于两个不同 viewport 时为 `not_evaluated`，禁止伪造 pass。
- Screenshot-only 无法证明 media-query 意图或合法显隐；DOM/Figma metadata 仍只作可选增强。

## Quality gate

- Compact control golden fixture 至少20个 annotated Badge/Tag/Pill，并包含无 semantic child 的紧凑干扰块。
- Detection precision 与 recall 均须 `>=0.95`，true positive 要求 bbox IoU `>=0.80`。
- 这是版本发布门禁，不是对任意未知页面“天然95%准确”的承诺；新增组件类型必须补 annotation fixture 后才能纳入同一保证。
- 跨 renderer 容差使用 profile 阈值和本文件的 responsive style thresholds；raw pixel diff 仅作 evidence，不等同于100%语义真值。
