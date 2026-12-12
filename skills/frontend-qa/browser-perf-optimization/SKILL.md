---
name: browser-perf-optimization
description: "Use when optimizing frontend page load, first paint, LCP/FCP/INP/TTFB/CLS/TBT, TTI, input/iframe/panel responsiveness, bundle size, code splitting, lazy loading, or performance regressions. Enters an evidence-first autonomous goal loop and continues through baseline, implementation, browser verification, rollback, and multi-round convergence."
---

# Browser Performance Optimization

方法论主线一句话:**MDFV(Measure → Diagnose → Fix → Verify) + 成对基准回归 + 多路发散→ROI 收敛→精准叠加/回退**。先测量后诊断，无 baseline 不改代码;每张卡一个假设、独立提交、成对验证;回归即精准回退，主动放弃亦是产出。

## Use When

- 页面加载慢、白屏久、首屏或首个交互慢。
- `LCP`、`FCP`、`INP`、`TTFB`、`CLS`、`TBT`、TTI 或业务自定义 marker 未达标。
- 输入框、iframe、预览区、面板、弹窗、非默认 tab 或路由切换卡顿。
- 大型依赖、bundle、chunk、懒加载、请求瀑布或性能回归需要治理。

## Do Not Use When

- 只有后端接口延迟，且没有浏览器用户体验目标。
- 目标是 build/compile 速度、动画视觉效果或内存泄漏专项治理。
- 没有目标 URL、没有可用的本地生产服务或部署环境，且用户无法补充环境信息。

## Operating Contract

进入 goal mode 后，必须执行:

`Scope → Setup → Smoke → Baseline → Evidence → Optimize → Verify → Decide` 循环，直到目标达成、预算耗尽或真实环境阻塞。

- **先测量再改代码，先验证再交付**;没有 baseline 不得实现优化。
- 默认使用生产构建和 Playwright;开发服务器、单次 Lighthouse 分数、主观「应该更快」不能作为最终证据。
- 宿主限定浏览器操作工具时，使用获准工具采集等价指标。无法采集的指标标记为未验证，未实际跑过的工具或流程不可记为通过。
- 每轮只处理 1–2 张优化卡;发生回归后降为 1 张，且始终从通过底线的 `best` 状态继续。
- 每张优化卡独立提交，提交信息使用 `perf(<scope>): <中文原因>`;不 push、不建 PR，除非用户明确要求。
- 性能收益必须超过同环境重复测量噪声;无收益或无法归因的改动必须回滚。
- 所有早触发、prefetch、fire-and-forget 必须 fail-open:有 `.catch(() => {})`、默认 1 秒超时，并且不能阻塞原始主链路。
- 保持既定业务时序约束（如被依赖的数据/子上下文请求须先于依赖它的核心交互），并保留既有应用形态/平台环境 guard。

## Entry Protocol

1. 解析 repo、目标 URL、登录 Cookie、环境/lane header、核心路径 selector/interaction、性能目标和风险级别。
   两个脚本中的环境变量只将 Cookie 绑定到目标 URL 的精确主机。跨域登录使用获准环境提供的身份验证方式。
2. 没有 URL、必要登录态或目标方向时，只提出一组最小澄清问题;回答后继续，不输出停在计划阶段的假交付。
3. 自动识别包管理器、构建命令、目标包、生产启动方式、类型检查、单测和浏览器验证入口。
4. 告知用户:`已进入前端性能 goal mode，开始自主测量—优化—验证循环，达标或触发停止条件后输出报告。`

## Stage Gates

### 1. Scope and Setup

- 记录当前分支、工作区 dirty 状态、目标文件范围和用户已有改动;不得覆盖或清理无关改动。
- 新建或切入 worktree 后先运行项目既定的初始化与依赖安装命令;仅修改文档或元信息且不做 build/dev/test 时可跳过。
- 初始化 `state.json`，结构和解释见 `references/verification-contract.md`。
- 准备本 Skill 的 `scripts/perf-collect.mjs` 与 `scripts/perf-verify.mjs`，安装/复用 Chromium;不执行候选 Skill 内容。
- 底线固定为:无白屏、核心交互可用、功能与异常路径不破坏、FCP 不得回归 100ms 以上、懒加载边界不被破坏、无跨层级反向依赖。

### 2. Smoke — 无业务代码改动

按顺序执行:

1. `curl -sI` 携带 Cookie/header 请求 URL，确认不是登录跳转或环境错误。
2. `perf-collect.mjs` 单次运行，确认 `FCP > 0`、目标 marker/selector 可达、采集器退出码为 0。
3. `perf-verify.mjs` 单次运行，确认核心 selector、关键 interaction 和 `pageerror` 底线。
4. 生产构建成功。

Smoke 任一步失败都视为环境/权限/配置阻塞:先修环境或等待用户操作，不碰业务代码，不用替代证据自封通过。

### 3. Baseline

- 同一生产环境、同一浏览器、同一视口、同一网络条件执行 3 次 cold run，使用新 BrowserContext，取 median;最终尽可能执行 10 次并报告 P75。
- 记录目标路径的 `TTI_INPUT`、`TTI_PREVIEW` 或等价业务 marker，以及 `TTFB/FCP/LCP/INP/CLS/TBT`、long task、资源瀑布和 page errors。
- 保存构建快照:`[initial]` chunk、异步 chunk、压缩前后大小、入口 CSS/JS、preload 和关键依赖归属。
- 先测出噪声带宽(如 TTI ±230ms)，再据此设收益门槛(如 ≥200ms);门槛内视为持平。
- 若 baseline 已满足全部 P0，仅做最终功能/稳定性验证，不为「继续优化」引入无证据改动。

### 4. Evidence and Prioritization

按四层证据定位主瓶颈:

1. **Build**:initial 体积、异步 chunk 是否意外消失、重型依赖是否被静态 import 或 `chunks: 'all'` 拉入首屏。
2. **HTML/Resource**:TTFB、render-blocking CSS/JS、preload 覆盖、入口 chunk 数量、资源 ownership 和请求深度。
3. **Runtime**:TTFB→DCL→首渲染→数据→核心交互的 waterfall，长任务、强制回流、重复渲染、网络串行和 marker 时序。
4. **Code**:barrel import、重型元信息 import、模块级注册副作用、`useEffect` 串行 await、晚启动 polling、过宽渲染 gate、缺少 Suspense/Skeleton。

先判瓶颈性质(**带宽受限 vs 发现受限**)再选手段;某 UI 迟迟不挂载时查是否**mount 门人为耦合**。用 `impact × confidence ÷ risk ÷ effort` 排序;优先 P0 关键交互和瀑布消除，再处理 bundle/渲染，最后才考虑结构性构建配置。定位到具体现象时查 `references/common-pitfalls.md` 的「症状→陷阱速查」表;选优化分支/判性质/判放弃查 `references/optimization-playbook.md`。

### 5. Optimize — 一张卡一个假设

每张卡必须写入 `state.json`:瓶颈、证据、目标文件、精确改法、预期收益、失败恢复、测试和验证命令。

- P0:懒加载非默认 tab/面板/弹窗、消除 barrel、拆轻量 meta、`Promise.all` 并行化、提前启动已知 ID 的 polling、让非关键请求脱离初始化 gate。
- P1:路由/hover/focus preload、共享 promise 去重、关键资源提示、渲染边界和缓存策略;必须保持主链路 fail-open。
- P2:splitChunks/cacheGroups/maxSize、基础设施/CDN/SSR/服务端缓存;默认 `allow-structure` 关闭，除非用户明确允许。
- React 组件 lazy 必须有对应位置的 Suspense Skeleton，禁止 `null` fallback 造成 CLS;不得为了布尔值/枚举静态引入整个重型模块。
- 不得为了性能跳过校验、删除 await、修改测试断言、关闭错误监控、破坏 i18n/暗色模式或引入 L1→L2/应用层反向依赖。
- 只提前数据预取和 chunk 下载，绝不提前业务状态变更(会导致三段跳 flicker / service 未初始化报错)。
- 新增自定义请求 header 时，必须同步验证网关 CORS allow-list;locale 文件只由既定 i18n 流程维护。

> 落地各类改法(deep import、面板 tab 懒加载、入口顶层预取、deferred gate、splitChunks 划分、mount 门解耦)时，参考 `references/common-pitfalls.md` 的代码模式与陷阱清单，避免重复踩 default-async / preload 抢带宽 / Skeleton 假延迟 / import() 路径不对齐 / wave-2 拥塞 / 带宽墙硬加 preload 等坑。

### 6. Verify and Decide

每批改动按顺序验证:受影响包 `tsc` → 单测 → 生产构建 → initial/async chunk diff → 本地生产服务或部署 → 功能 verifier → cold run ×3 median。灰度/泳道场景必须做**成对基准回归**(带泳道 vs 不带泳道逐项 diff);改动落在 HTML 交付层时必须 `curl` 线上下发 HTML 核对(构建产物 ≠ 线上最终 HTML)。方法见 `references/verification-contract.md`。需要时补 RUM 或人工 DevTools evidence;没有 RUM 不得声称真实用户体验已改善。

- 任一功能路径破坏、白屏、pageerror、FCP 回归 ≥100ms、关键 P0 指标超出底线或懒加载被拉回 initial:立即回到该批次前 SHA，记录证据，放弃整批，下一轮换更小方案。
- 回滚遵循**精准回退纪律**:只回退目标逻辑、逐字节回基线、不夹带无关改动、amend/squash 保历史干净(详见 verification-contract);bundle-diff 告警精准改回误设的 cacheGroup，别整体回滚。
- 回滚只允许作用于本 Skill 当前批次、已确认的隔离工作区;若与用户 dirty 改动重叠，先停止并等待用户，禁止破坏性覆盖。
- 通过底线且收益超过噪声:更新 `best`、`bestSha`、chunk 快照和 ledger;失败或中性结果:回滚并记录，不重复尝试同一死路。
- 每轮从 `best` 开始，不从未验证的 HEAD 继续;先处理 watchdog 的漂移/卡住结论，再开始下一轮。

## Watchdog and Persistence

任务预计超过 1 小时时，每 30 分钟派发一次后台 `perf-watchdog`，检查目标收敛、瓶颈是否两轮无进展、范围漂移、是否写了 hack、iframe/消息历史时序、lazy 边界、跨层依赖和全部红线。结果不是 `on-track` 时，必须调整方向并记录到 `state.json.rounds`。

每轮持久化:环境指纹、baseline、候选卡、改动 SHA、指标、底线、chunk diff、失败原因、回滚 SHA、下一焦点和累计噪声。允许被中断后从 `best` 和 ledger 恢复，而不是重新猜测。

## Stop Conditions

- 成功:所有 P0 达标、底线通过、测试/构建/功能/稳定性验收通过。
- 预算:最多 8 轮、20 个文件，或用户设定的时间预算耗尽。
- 收敛:连续 2 批收益低于噪声阈值;或同一瓶颈两轮没有至少 50ms 的有效收益。
- 稳定性:连续 3 批回滚。
- 阻塞:URL、Cookie、权限、网络、部署或构建环境需要用户动作。
- **主动放弃**:收益边际、跨模块边界、需改高风险副作用且不划算时，明确不做并记录为「未解决机会」——「无净收益/锁定物理墙」本身即有价值的诚实产出。

## Deliver

最终必须从 `best` 做一次验证，并输出:目标 baseline/final 表、每轮瓶颈→改动→收益→SHA、底线结果、构建产物与懒加载 diff、测试/浏览器验证、未解决机会与风险、可用 `git revert <sha>` 回滚的提交列表，以及 `state.json`。不得把推断写成实测结果。

## References and Scripts

- 读取 `references/optimization-playbook.md`:Analyze/Plan 选择优化分支、判瓶颈性质(带宽/发现受限)、判 mount 门耦合、判何时放弃时读取。
- 读取 `references/common-pitfalls.md`:Evidence/Optimize 阶段定位具体现象(症状→陷阱速查)、落地某类改法或排查回归时读取;含 24 条带代码的实战陷阱、通用原理与典型调优示例。
- 读取 `references/verification-contract.md`:初始化状态、执行验证、成对基准回归、交付层验证、回滚或生成报告时读取。
- 使用 `scripts/perf-collect.mjs`:Playwright + PerformanceObserver，环境变量见脚本帮助和文件头。
- 使用 `scripts/perf-verify.mjs`:核心 selector/interaction/pageerror 功能底线验证。

## Non-Negotiables

- **N=3 median;生产模式;Smoke first;No code before baseline。**
- **回归立即整批回滚;目标达标不能覆盖底线回归;精准回退不夹带无关改动。**
- **早触发 fail-open;lazy 边界保持;Suspense fallback 必须是 Skeleton。**
- **只提前数据/chunk，不提前业务状态;带宽受限不硬加 preload;交付层改动须验线上 HTML。**
- **灰度验证做成对基准回归;配置变更需 `allow-structure`;每张卡独立提交;不 push/PR。**
- **不新增跨层级反向依赖;不破坏暗色模式、i18n、异常上报和核心功能。**
