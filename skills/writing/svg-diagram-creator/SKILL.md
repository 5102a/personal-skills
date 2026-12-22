---
name: svg-diagram-creator
description: 绘制正式 SVG 技术图，排除白板草图。
---

# SVG 技术绘图

用于评审和汇报中的架构图、调用链、数据流、状态机和方案对比图。讨论稿需要拖动节点时用 `excalidraw-diagram-creator`。纯对话中的简单流程用 Mermaid。界面原型和插画另选工具。

## 起稿

1. 核对模块、协议、数据方向和系统边界。按[布局示例](references/layout-patterns.md)安排阅读顺序，超过 12 个主节点、4 个域或单卡两行时考虑拆成总览与局部图。
2. 参考[架构模板](assets/templates/system-architecture.svg)和[设计规范](references/design-spec.md)。在授权目录新建独立 SVG，默认放在方案同级的 `diagrams/`。保留已有文件，未经确认不覆盖、不上传。
3. 写明整数 `viewBox`、宽高和分层的 `<g id="...">`。按目标容器选比例，16:9 画板推荐 960×540。透明画布，细灰边框，浅蓝突出一个焦点，异常路径用暗红虚线。连线标签直接写字，避免重复标题、阴影和装饰框。
4. 只用自包含图元和本地片段引用。转义 XML 特殊字符。白板导入时用三角形箭头、根字体不加单引号，避免不支持的裁剪、蒙版和滤镜。

## 校验和预览

从本技能目录运行，替换示例中的输入和输出路径。16:9 白板使用以下比例范围，其他画布按实际要求调整。

```bash
python3 -B scripts/verify_svg.py diagram.svg --whiteboard-compat --min-ratio 1.65 --max-ratio 1.90 --json
python3 -B scripts/render_svg_png.py diagram.svg --png diagram.png --scale 2 --require-png --json
```

先修复错误，再按载体处理比例、背景和兼容性告警。校验器估算矩形、文字和标签的几何关系，不能替代看图。只渲染可信的本地文件。PNG 优先用 rsvg-convert，也支持本地 Playwright 或 Chromium。没有渲染器时保留 SVG，报告预览缺口。

查看实际 PNG，检查文字截断、遮挡、对齐、留白、箭头方向和穿线。修改后重新校验并预览。交付 SVG 和所需的 PNG，分开说明校验结果、视觉复核和遗留告警。嵌入方案时图前交代阅读目的，图后解释关键前提、失败处理或一致性边界。
