# Optimization Contract

## Objective

自主优化只调整版本化 profile 的 `legacy_pixel_parameters`：

- 结构、颜色、边缘的组合权重
- 综合差异像素阈值
- 最小缺陷像素数
- 判定整张截图不通过的变化像素比例

优化器不修改 Python 源码，不自动扩大参数搜索空间，不上传截图，也不校准/覆盖 `alignment` 或 `atomic_acceptance`。21个atomic verdict metrics、A-B-C-D role DAG、deterministic sampling/matching、performance与golden门槛均为不可优化的合同常量。

## Dataset Contract

使用 `assets/templates/calibration-manifest.json` 作为清单格式。每个 case 必须包含：

- `id`：唯一标识
- `split`：`train` 或 `validation`
- `reference`：基准截图
- `actual`：实际截图
- `expected`：`pass` 或 `fail`

可选字段：

- `defect_mask`：白色为真实缺陷、黑色为非缺陷；用于优化局部定位 F1。
- `masks`：忽略区域 mask 列表；白色忽略、黑色参与比较。

顶层 `renderer_profile` 必须指向统一 1.1 base profile，并声明匹配的 `schema_version/profile_name`。其相对路径与截图路径一样相对于 manifest 所在目录解析；loader 必须校验实际 profile identity，禁止 silent fallback。

所有相对路径都相对于 manifest 所在目录解析。

manifest 顶层可配置 `alignment`：`mode`、`max_shift`、`min_overlap_ratio`、`min_alignment_score`。对齐参数属于安全边界，不进入自动搜索；所有训练与验证 case 必须使用同一组对齐规则。

## Minimum Data Gate

- `train` 和 `validation` 必须同时存在 `pass`、`fail` 样本。
- 至少 4 个 case；正式校准建议至少 10 个，并覆盖文本、颜色、间距、边框和图标差异。
- 同一原始截图及其轻微变体必须放在同一 split。加载器对两侧完整解码图像按尺寸和像素 SHA-256 检查，改名、无损重编码或互换 reference/actual 都不能跨 split 重用，冲突报 `calibration_split_leakage:pixels`。
- 有裁剪、调色、微调等同源变体时，在 case 中填写 `"source_group": "capture-001"`，共享原图的 case 使用同一个组名。只要一个 case 声明该字段，所有 case 都须填写非空字符串；同组跨 split 报 `calibration_split_leakage:source_group`。旧清单可全部省略，此时只检查像素完全相同的图像，不能据此证明变体独立。分组由数据提供方核对。
- 没有独立 validation 时停止，禁止用训练指标激活 profile。

## Search and Acceptance Gate

优化器在训练集上搜索候选参数，以分类 balanced accuracy 为基础；存在 `defect_mask` 时，同时考虑像素级 F1。候选只在满足以下条件时接受：

- 验证集综合目标至少比 baseline 提升 `min_improvement`。
- 新 calibration profile 写入新文件，不覆盖 baseline；旧格式产物只作为 1.1 base profile 的 legacy child。
- 报告保留 baseline、候选、训练集、验证集指标和候选数量。

未通过门禁时只生成校准报告，`accepted=false`，不得启用候选参数。

## Version and Rollback

- profile 文件名包含 UTC 时间戳。
- calibration profile 保存 `parent_profile`、校准 manifest 和验证指标。
- 激活证据写入 `legacy_calibration_parent` 固定对象：calibration profile absolute path/sha256、report absolute path/sha256、`accepted=true`、base profile identity、`inheritance_scope:["legacy_pixel_parameters"]`；缺任一项不得加载。Null 仅表示本次未使用 legacy calibration。
- 兼容旧 `schema_version: 1` calibration profile 时，必须先加载 manifest 指向的 1.1 renderer base，只把已验证 `parameters` 映射到 `legacy_pixel_parameters`；renderer、alignment、entity/atomic thresholds、normalization、confidence 和 blocking rules 仍来自 base。
- 激活/回滚必须同时记录 base 与 calibration 的 path/sha256；不能把旧 calibration profile 单独当成 renderer profile，也不能用 legacy `--profile` 成功来声称原子模式已消费统一 profile。
