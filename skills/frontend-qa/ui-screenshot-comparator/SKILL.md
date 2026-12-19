---
name: ui-screenshot-comparator
description: 同状态 Web 或 Figma-Web 双截图样式验收，单图缺证则停。排除自然图。
---

# 界面截图比对

## Use When

- 基准与实际双截图验收 UI 还原度、定位样式偏差或生成 CI 可消费的原子报告（Web-Web 或 Figma-Web，同一 UI 状态）。
- 可选 metadata（Figma JSON / DOM computed-style）存在或缺失均可执行；两张截图始终是必需输入。

## Do Not Use When

- 判断自然图片语义是否相同；自动打开/操作页面截图（先用浏览器自动化）；或直接修改前端代码。
- 两图存在缩放、旋转、透视或大范围内容变化（安全对齐仅处理整数平移与共同交集）。

## Inputs And Routing

- 必需：`reference`、`actual` 两张本地截图，缺任一即停。输出目录默认 `./ui-diff-result`。
- 默认 `--pair web-web`；Figma 对 Web 用 `--pair figma-web`。renderer 不明先确认来源。
- 色彩空间不一致且缺 ICC/转换失败时颜色 metrics 记 `not_evaluated`；metadata 路由与线程默认细则见 [interpretation-rules.md](references/interpretation-rules.md)。

## Standard Flow

1. 阅读 [pipeline-gates.md](references/pipeline-gates.md)，运行只读前置检查：
   ```bash
   python3 scripts/check_prerequisites.py --reference <reference> --actual <actual> --output-dir <output>
   ```
   依赖缺失时仅输出隔离安装命令，未授权不得安装。
2. 运行默认原子验收（生成 `report.json`、`report.md`、`comparison.png`、`alignment-overlay.png`、`difference-only.png`、`comparison-components.png`）：
   ```bash
   python3 scripts/compare_ui.py <reference.png> <actual.png> -o <output> --summary
   python3 scripts/compare_ui.py <figma.png> <web.png> --pair figma-web -o <output> --summary
   ```
3. Fidelity 先查 raw dimensions（差异 >0.5% 标 `fidelity_capture=warn`），再做整数平移与交集裁剪（Figma-Web 最多吸收 64px 原点偏差）。全流程禁止 resize/缩放/旋转/透视/非刚性配准。
4. 响应式验收阅读 [responsive-acceptance.md](references/responsive-acceptance.md)，重复传 `--responsive-actual`（不比较跨 viewport 绝对坐标）。
5. 首次用 `--summary` 读取裁决、分类与限制；blocked/error 先查 errors，按 `report_path` 与 `report_sha256` 核对完整报告，并按 [output-format.md](references/output-format.md) 核验产物。

高级选项（`--figma-metadata`、`--dom-metadata`、`--debug-artifacts`、`--legacy-evidence`、`--legacy`、`--force`、legacy calibration）见 [interpretation-rules.md](references/interpretation-rules.md#advanced-options)。

## Interpretation Rules（核心不变量）

- 只验收截图中可观测样式原子，不凭 `overall_score` 或 metadata 下结论；`unverified`/低置信不得凑 `pass`。
- 字体以 `text_visual_height_delta_aligned_px` 独立验收（`<=1 aligned_px` 才评字重，否则 `not_evaluated:font_size_not_equivalent`）。
- Profile 不兼容必须 `error`，禁止静默回落；未通过项目校准与 golden precision gate 前默认定位为人工验收辅助，不直接作 CI hard gate。
- 组件局部对齐（±4px）、实体聚合、Icon 形状门禁、Badge/Tag/Pill 识别及完整裁决语义见 [interpretation-rules.md](references/interpretation-rules.md#interpretation-rules-详表)。

## References & Scripts

- 必读：`references/pipeline-gates.md`（执行前）、`references/metric-registry.md`（原子阶段）、`references/output-format.md`（输出前）。
- 按需：`references/interpretation-rules.md`（路由/高级选项/裁决详表/脚本索引）、`references/style-acceptance-standard.md`、`references/optional-metadata-contract.md`、`references/responsive-acceptance.md`、`references/optimization-contract.md`。
- 核心 CLI：`scripts/check_prerequisites.py`、`scripts/compare_ui.py`、`scripts/calibrate.py`（完整脚本与模板清单见 `references/interpretation-rules.md`）。
