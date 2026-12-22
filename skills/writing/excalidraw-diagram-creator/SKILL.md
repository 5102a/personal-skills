---
name: excalidraw-diagram-creator
description: 绘制可编辑 Excalidraw 草图，排除正式 SVG。
---

# Excalidraw 白板绘图

用于需要继续拖动、调整的架构草图、概念推演和流程讨论。正式矢量图用 `svg-diagram-creator`。只要内联示意时用 Mermaid。高保真界面、插画和指定厂商图标的拓扑图另选工具。

## 准备可编辑源文件

1. 先核对组件、边界和数据流。参考[设计规范](references/design-spec.md)，选从左到右或从上到下的主方向。超过 12 个主节点、4 个域时考虑拆图，箭头标签尽量限制在 6 个汉字或 12 个英文字符内。
2. 按[场景结构](references/scene-schema.md)和[最小示例](assets/templates/minimal-architecture.excalidraw)编写 Excalidraw v2 JSON。保留分组框、主节点、绑定文本、箭头、独立标签的图层顺序。
3. 文本的 `containerId` 与容器的 `boundElements` 双向对应。箭头的 `startBinding` 和 `endBinding` 要在各端节点反向登记，便于拖动时跟随。用唯一 ID，首点为相对坐标 `[0, 0]`。
4. 在授权目录保存 `.excalidraw`，默认放在方案同级的 `diagrams/`。未经确认不覆盖已有文件、不上传或同步白板。

## 校验和预览

在本技能目录下替换路径后执行。检查错误并修复悬空绑定、重叠和文字溢出，再按告警调整间距和字号。

```bash
python3 -B scripts/verify_excalidraw.py scene.excalidraw --json
python3 -B scripts/render_excalidraw.py scene.excalidraw --svg scene.svg --png scene.png --json
```

预览器用标准库绘制常用图形的近似 SVG。它不能证明白板原生交互或字体效果。可选的 2 倍 PNG 优先用 rsvg-convert，也支持本地 Playwright 或 Chromium。缺少光栅器时检查 `png_status`，用 SVG 预览。必须有 PNG 时加 `--require-png`。

查看预览中的文字、箭头、分组、留白和遮挡，修改后重新验证。交付可编辑源文件和 PNG 或 SVG，文档中用相对路径嵌图并附源文件链接。标明校验结果、告警和未执行的视觉或拖动检查。
