# Verification Contract

定义可恢复的状态、验收门、成对基准回归、回滚纪律和交付数据。所有字段没有证据时使用 `null` 或 `unknown`，不能填猜测值。

## state.json

```json
{
  "schemaVersion": 2,
  "iteration": 0,
  "goal": { "url": "", "metrics": {}, "paths": [] },
  "environment": { "type": "local-prod|staging|canary|prod|unknown", "browser": "", "viewport": "", "network": "", "commit": "" },
  "baseline": { "runs": 3, "central": "median", "metrics": {}, "artifacts": {}, "functional": {} },
  "best": { "sha": "", "metrics": {}, "score": null },
  "rounds": [],
  "ledger": [],
  "nextFocus": null,
  "watchdog": { "lastAt": null, "status": null },
  "stop": null
}
```

每轮至少记录:`preBatchSha`、`postBatchSha`、文件/符号范围、假设、证据、命令、before/after 指标、噪声、chunk diff、功能结果、底线结果、结论和回滚原因。

## Required Gates

### Functional

- URL 不发生意外登录跳转。
- 核心 selector 可见，输入/预览/iframe/panel 关键 interaction 可完成。
- 无新的 `pageerror`、console error、请求失败或白屏。
- 消息历史、认证、权限、校验和异常降级仍满足原行为。

### 脚本证据边界

宿主指定 AAP 时通过 AAP 验证下列语义，记录实际取得的证据，跳过 Playwright 启动和安装。获准直接用 Playwright 时，两个脚本都接受目标 URL 参数，进程退出码为 0 仅说明已配置的检查通过。

- 采集时优先等 `PERF_WAIT_FOR_MARK`，未设时才等 `PERF_WAIT_FOR_SELECTOR`。新基准设置 `PERF_MARK_MATCH=exact`，逐字匹配 mark 或 measure 名。默认 `legacy` 保留同名、冒号后缀与双下划线前缀匹配，可能误命中 `__readyLater__`。核对实际条目名、类型及 `markMatch`，前后环境保持一致。
- `rawMarks`、`rawMeasures` 仍为各自最后观测条目的 startTime，单位毫秒。`measureDetails[name]` 提供 startTime、duration 和 endTime。`marks` 同名优先 mark，只有 measure 时改用 endTime。历史基准若采用 measure 起点须重测。对比耗时读取 duration。资源计数、脚本传输量和按 .css 路径统计的传输量来自同一快照。
- 验证前后核对同源、路径和 `#/` 或 `#!/` 路由，默认忽略查询参数、路径末尾斜杠和普通锚点。预期合法跳转或需严格限定查询参数时设置 `PERF_VERIFY_EXPECT_URL`，以目标 URL 为基准解析后完整匹配。意外地址退出码为 7。
- `PERF_VERIFY_SELECTOR` 默认 body，仅可证明可见。登录态、租户和同址错误页需设置能唯一识别应用就绪状态的 `PERF_VERIFY_READY_SELECTOR`，等待可见并在结束时复核，失败退出码为 8。按实际业务另验延迟跳转和异常路径。
- 仅在获准写入的测试文本框或 contenteditable 上启用 `PERF_VERIFY_INTERACT=true`。验证可编辑、点击获焦、输入 x 后隔两帧回读，要求原文本仅增加一个 x，失败退出码为 5。选区替换、格式化输入、按钮、iframe 等用专门的业务断言。输入可能触发自动保存。
- 输出去除 URL 用户信息、查询、片段和原始浏览器异常正文。路径、selector 和计时名称仍可出现，禁止包含敏感信息。只用非敏感环境标记作 header。离线运行 `node --test tests/measurement.test.mjs` 可回归脚本分支，VM 不覆盖真实浏览器。

### Performance

- 默认参考阈值:`LCP ≤ 2.5s`、`FCP ≤ 1.8s`、`INP ≤ 200ms`、`CLS ≤ 0.1`、`TTFB ≤ 0.8s`;用户目标优先。
- 业务 marker 用同一 marker、同一等待语义、同一环境比较;缺 marker 时不得用页面加载时间替代。
- 最少 3 次 cold run 取 median;最终报告尽可能补 10 次并给 P75/方差。收益必须超过实测噪声带(先测出噪声，再定收益门槛)。
- 初始 chunk、关键 CSS、预加载和异步 chunk 必须与 baseline 可 diff;本应懒加载的内容不能进入 initial。

### Code and Quality

- 受影响包的 typecheck、unit test、production build 通过。
- 不新增跨层级反向依赖、barrel 重型入口、模块级重型副作用或未审查的自定义 header。
- 不修改 locale 文件;不新增暗色模式硬编码;关键链路保留错误监控与错误边界。
- 浏览器金路径和关键 edge case 必须验证;构建/lint/unit 通过不等于功能通过。

## Paired Baseline Regression（成对基准回归）

灰度/泳道场景验证本分支时，**必须做成对基准对比**，不能单跑本分支一轮就按「有报错=有问题」定性——那样会被环境噪声和假通过大量误导。

- **成对跑**:同一场景跑两遍——**带泳道**(本分支代码)和**不带泳道**(基准/线上正式代码)，逐项 diff。**只有本分支相对基准新出现的差异才算引入问题**;基准也存在的现象一律不计账。
- **命中校验**:验证「命中的是本分支 bundle」，看本分支才有的**具名 chunk**，而不是只看 URL 带了泳道 query;没部署到灰度 = 测的是主干，无意义。
- **只看功能项**:判定只看错误页/reload 恢复/5xx/bodyLen/input 就绪等功能信号;console CORS/timeout/snapDOM/Canceled 类是偶发网络噪声，两边都会零星命中，忽略。
- **连跑去噪**:console 噪声/偶发差异不能单轮定性，**连跑 3 轮**看是否稳定复现且有方向性。
- **验真到位再下结论**:`bodyLen>200`、title 正确都**不足以**证明进了应用——SSR 初始 HTML 会残留正确 title 再跳登录/租户选择器。要逐秒采样 URL 是否停在目标路由、body 是否含应用特征文案。
- **测试断言适配应用形态**:全屏 iframe 应用主文档 body 几乎为空(bodyLen 很低)，`bodyLen>200` 会误判——这是脚本假设问题不是回归。
- **无头登录态陷阱**:curl 能过是因不跑 JS 鉴权;真实浏览器可能被重定向到登录页造成「假通过」。无头浏览器建不起登录态 = 环境阻塞，停下转人工用直达链接肉眼成对核对，禁止用替代证据自封通过。

## Delivery-Layer Verification（交付层验证）

改动落在 HTML 交付层(preload / inline script / meta / critical CSS)时，**构建产物 ≠ 线上最终 HTML**:SSR / 反向代理 / 网关下发可能剥离 `<link rel=preload>` 等(常见保留 dns-prefetch/preconnect 却丢 preload)。

- 必须 `curl` 线上实际下发 HTML(带 Cookie/lane 头)核对目标标签是否真的存在，不能只看 webpack/rspack `dist/index.html`。
- 单测 mock 覆盖不到端到端注入链路，CI 绿灯不能证明端到端生效。
- 若线上下发已剥离，该优化实际未在生产落地——不得按本地产物声称已生效;要么修下发链路，要么放弃该手段。

## Rollback Contract（精准回退纪律）

1. 在实现前记录 `preBatchSha`，确认当前批次与用户已有改动隔离。
2. 发现任一硬底线回归，立即停止当前批次并回到 `preBatchSha`;记录具体指标、差值和日志。
3. 回滚后从 `best.sha` 继续;不要在回滚状态上修补同一批次，下一轮换更小/不同方案。
4. **精准回退**:只回退目标逻辑，**逐字节回到基线**，不夹带无关改动(连 commit 顺手删的无关注释也要恢复);用 amend/squash 并回原 commit 保持历史干净，不留「加了又删」的噪声提交。回到与已上线基线逐字节零 diff 的改动，其正确性由基线保证。
5. **精准而非整体**:bundle-diff 体积告警多因某 cacheGroup 误从 `'all'` 改 `'async'`——精准改回该组，别整体回滚整个 splitChunks。优先回退运行时改动、保留纯构建配置(改渲染门控/时序/loader 顺序极易引入行为回归)。
6. 未隔离或存在重叠 dirty 改动时不得执行破坏性 reset，转为阻塞并请求用户处理。已污染的假通过数据要主动删除，不留误导。

## Deliver Contract

交付报告必须包含:

- 目标、baseline/final、样本数、median/P75 和环境指纹。
- 每轮 `bottleneck → evidence → change → gain → SHA → verdict`。
- Functional、Performance、Code/Quality 底线逐项结果。
- initial/async chunk、压缩体积和 lazy boundary diff。
- 已通过测试、浏览器路径、未验证项和剩余风险(含「主动放弃」的机会及理由)。
- 每个保留提交的 `git revert <sha>` 回滚方式，以及完整 `state.json`。

不得将推断、聚合站评分、单次运行或未验证的代码审查意见写成实际性能收益。
