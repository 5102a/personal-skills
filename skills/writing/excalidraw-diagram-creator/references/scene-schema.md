# Excalidraw v2 JSON 契约与绑定规范

确保生成的 `.excalidraw` 文件可在官方 Excalidraw、IDE 插件及本 skill 的校验/渲染脚本中无损打开与拖拽。

## 1. 顶层结构

```json
{
  "type": "excalidraw",
  "version": 2,
  "source": "excalidraw-diagram-creator-skill",
  "elements": [],
  "appState": {
    "gridSize": 20,
    "viewBackgroundColor": "#ffffff"
  },
  "files": {}
}
```

## 2. 元素通用必填字段

`elements` 中每个未删除元素都必须包含以下完整字段（缺字段会导致部分 Excalidraw 客户端渲染异常或迁移报错）：

```json
{
  "id": "unique-id",
  "type": "rectangle",
  "x": 100,
  "y": 120,
  "width": 160,
  "height": 72,
  "angle": 0,
  "strokeColor": "#1971c2",
  "backgroundColor": "#a5d8ff",
  "fillStyle": "hachure",
  "strokeWidth": 2,
  "strokeStyle": "solid",
  "roughness": 1,
  "opacity": 100,
  "groupIds": [],
  "frameId": null,
  "roundness": { "type": 3 },
  "seed": 10001,
  "version": 1,
  "versionNonce": 20001,
  "isDeleted": false,
  "boundElements": [],
  "updated": 1700000000000,
  "link": null,
  "locked": false
}
```

- `id`：全图唯一，建议使用语义化短名（如 `node-gateway`、`text-gateway`、`arrow-client-gw`、`group-core`）。
- `seed` / `versionNonce`：正整数，各元素取不同确定性整数，保证重渲染手绘笔触稳定。
- `type`：常用 `rectangle`、`ellipse`、`diamond`、`text`、`arrow`、`line`。

## 3. 文本元素与容器双向绑定

独立文本（标题、分组名、图例）：`containerId: null`。

容器内居中文本（推荐用于所有主节点，拖拽方框时文字自动跟随）：
1. 文本元素需额外包含：
   - `text` 与 `originalText`（内容一致，支持 `\n` 换行）
   - `fontSize`（`>= 14`）、`fontFamily`（`1` 或 `2`）
   - `textAlign: "center"`、`verticalAlign: "middle"`
   - `containerId: "<容器元素 id>"`
   - `lineHeight: 1.25`、`autoResize: true`
   - `x` / `y` / `width` / `height` 落在容器内部居中区域
2. 容器元素的 `boundElements` **必须反向包含**：
   ```json
   { "id": "<文本元素 id>", "type": "text" }
   ```

## 4. 箭头元素与节点双向绑定

箭头元素需额外包含：
- `points`：相对 `(x, y)` 的坐标列表，**首项必须是 `[0, 0]`**，长度 `>= 2`。
- `width` / `height`：等于 `points` 在 x / y 轴上的包络跨度（`max - min`）。
- `startArrowhead`：`null` 或 `"arrow"`（双向调用时可设为 `"arrow"`）。
- `endArrowhead`：通常为 `"arrow"`。
- `startBinding` / `endBinding`：连接具体节点时必须填写：
  ```json
  "startBinding": { "elementId": "node-client", "focus": 0, "gap": 6 },
  "endBinding": { "elementId": "node-gateway", "focus": 0, "gap": 6 }
  ```
- 起止节点的 `boundElements` **必须反向包含**：
  ```json
  { "id": "<箭头元素 id>", "type": "arrow" }
  ```
- 箭头文字标签：可使用绑定文本（`containerId: "<箭头元素 id>"`，同时在箭头的 `boundElements` 中登记该文本），或使用紧邻箭头中点且不遮挡线段的独立 `text` 元素。
