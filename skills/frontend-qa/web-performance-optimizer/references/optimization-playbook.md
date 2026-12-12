# Optimization Playbook

本文件只提供 Analyze/Plan 阶段的决策规则:如何定位瓶颈、如何按 ROI 选优化分支、何时放弃。它不负责触发 Skill、初始化状态或替代浏览器验证。

## Evidence Decision Tree

1. `TTFB` 高:先确认 DNS/TCP/TLS、服务端处理、重定向、缓存和 API waterfall;前端 bundle 优化不能伪装成服务端修复。
2. `FCP` 高:检查 render-blocking CSS/JS、入口 chunk、解析/执行 long task、critical CSS 和首屏 gate。
3. `LCP - FCP` 大:定位 LCP 元素、图片/视频 poster、字体或 viewport resource;检查尺寸、`fetchpriority`、`preload`、格式与响应体积。
4. `INP/TBT` 高:从 Performance trace 找 >50ms long task，再定位事件处理、同步计算、DOM 批量更新、重复渲染和大列表。
5. `CLS` 高:检查图片/iframe/字体尺寸、动态插入、Skeleton 占位和 lazy chunk CSS;不得用 `null` fallback 隐藏问题。
6. 业务 TTI 高但 Web Vitals 正常:沿 marker waterfall 检查初始化 gate、串行请求、iframe/panel polling、消息历史和核心输入 mount 时序;定位首帧被哪个状态信号 gate 住(等 CSRF/FG/某 API RTT)。

## Bandwidth-Limited vs Discovery-Limited（先判性质，再选手段）

定位到「资源太晚到达」时，**先判是发现受限还是带宽受限**——决定 preload/prefetch 是否有意义:

- **发现受限(discovery-limited)**:资源被打包器 runtime/晚层代码才发现，连接还有余量。→ preload/prefetch/提前 fire import() 有效，把发现时机提前即可。
- **带宽受限(bandwidth-limited)**:单连接带宽已打满，preload 只改**到达顺序**、不改 group **完成时间**(零和)。→ preload 无用，唯一杠杆是**降字节**(合并/拆包/删重复请求/砍首屏 JS/下采样大图)。
- **判据实验**:把某 chunk 提前到极致下好，再看关键 mark 是否前移。纹丝不动 = 它不在关键路径 / 带宽已饱和，别再加 preload 撞墙。这类**决定性诊断本身即产出**:锁定物理墙(带宽墙、后端冷启动)能救全局，避免其他优化路白费力气。

## Mount-Gate Coupling（渲染门控耦合识别）

某 UI 迟迟不挂载、但它依赖的数据早已就绪时:静态追踪它的 mount 被哪个状态信号 gate 住，再查该信号与这个 UI 的真实数据源是否有依赖关系。

- **必要时序**(不可动):被依赖数据必须先于依赖它的 UI(消息历史先于输入框、iframe 请求早于输入可交互)。
- **人为耦合**(高 ROI 解耦):UI 的 mount 被某信号 gate，但二者数据源独立 → 让 UI 用自己的数据源独立挂载。解耦前确认无隐藏副作用依赖(被 gate 的组件是否顺带承担预览实例注册、埋点、订阅);若解耦会改用户可见 loading 态(把三段式变两段会破「渲染顺序不变」底线)，权衡后可记为「未解决机会」。

## Build and Dependency Branch

- 先做 initial/async 清单和大小 diff，再判断是否为构建配置问题。构建产物快照对比法:记录 baseline 的 initial chunk 清单+体积，改动后 diff，快速发现 async chunk 被误拉进 initial。
- 发现 async chunk 消失或 initial 增大时，优先查静态 import、barrel、元信息模块和模块级副作用;不要先调 `maxSize`。
- 静态代码扫描(grep)常比运行时 profiling 更快命中 P0:barrel、顶层副作用注册、重依赖 static import、`useEffect` 串行 await、`if(!data)return null` 阻塞子树、meta-info import 拉重依赖。
- 非首屏重型组件使用 `React.lazy`/dynamic import，并保留位置稳定的 Skeleton。
- 非首屏 cache group 使用 `chunks: 'async'`;禁止用 `chunks: 'all'` 把非关键库强制带入 bootstrap。反之被 bootstrap 静态 import 的库必须 `'all'`(否则内联复制暴涨)。
- tree-shaking 只有在 ESM、sideEffects 语义和实际 bundle evidence 支持时才可采信;删不掉的模块通常有顶层副作用。

## Runtime and Network Branch

- 相互独立的 CSRF、feature flag、配置和预取并行;依赖链保持 start-early/await-late。ROI 最高的常是「关键路径前移」:把鉴权/CSRF hook 提到应用入口(加幂等守卫)，零功能改动省大段串行等待。
- 已知资源 ID 一旦可用就启动 polling 或预取，不等待次要子组件 mount;预取失败必须不影响主路径。
- 共享 promise/query cache 去重;同一请求不能因多个 effect 或 Suspense 边界重复发起。
- 让核心输入尽早 mount，但不跳过认证、消息历史、权限或业务必需数据;区分「可交互」与「数据完整」。**只提前数据预取和 chunk 下载，绝不提前业务状态变更**。
- preconnect/preload/prefetch 只有在 waterfall 证据(且是发现受限)证明有收益时添加;重复 preload 和无命中 hint 必须回滚。

## React and Rendering Branch

- 先用 trace/Profiler 证明重复渲染或昂贵计算，再使用稳定引用、memo、memoized computation 或拆分边界。
- 大列表先判断 DOM 节点量、滚动交互和可视窗口，再采用 virtualization;不能以 memo 化掩盖错误数据流。虚拟化极易触发列表闪烁/顺序变化，违反「历史渲染不可闪烁/变序」底线。
- DOM 读写分批，避免 layout thrashing;高频动画优先 `transform`/`opacity`，但本 Skill 不处理纯动画专项。
- 过宽的 `if (!data) return null` 会把可独立渲染的子树全部挡住;拆成可并行的 loading/error/content 边界。

## ROI Ordering（优化手法优先级总纲）

从高到低:**关键路径前移(鉴权/CSRF 提到入口) > 入口顶层预取(零依赖 fire import+GET) > 数据预取去重/deep-import > lazy 门控(重型可视化库) > idle warmup > barrel 消除 > splitChunks 调优(最安全但收益最小，放最后)**。带宽受限场景下**降字节**是唯一真实杠杆，跳过上述顺序直接做。

- P0 快赢(<50 行、不动 build config):lazy 非默认 tab/面板/弹窗、消除 barrel、拆 meta-lite、`Promise.all` 并行化、已知 ID 立即启动 polling、让非关键请求脱离初始化 gate。
- P1 并行化:route/hover/focus preload、共享 promise 去重、关键资源提示、fail-open prefetch 带 1s timeout。
- P2 结构性(bootstrap/splitChunks/cacheGroups/maxSize):仅当 `allow-structure` 显式打开。
- 削峰(P99 尾延迟)价值 ≠ median TTI 收益:删重复请求/降并发即使 median 持平，消除双发/削峰本身零回归前提下也值得 KEEP。

## Measurement and Attribution

- 同一变更只验证一个主要假设;若必须联动，先拆成可独立回滚的提交并分别记录。
- 落在运行噪声带内的变化视为无收益;使用 median/P75 和方差，不使用单次均值。命名 chunk 粒度变细(可见 chunk 数变多)不等于新增下载——看字节和加载时机，别被数量误导。
- 性能预算优先采用项目已有预算;没有时记录相对 baseline:初始 JS 不应无理由增长，核心指标不应回归。
- 业务指标优先级通常为 `TTI_INPUT → TTI_PREVIEW → FCP/LCP/INP → TTFB/CLS/TBT → 次要功能`，用户明确目标时覆盖默认顺序。
- 主控不盲信子 agent 结论，自己读关键配置/代码 + 运行时实测做交叉校验。

## When to Stop / Give Up

- **主动放弃优于硬上**:收益边际(<门槛)、跨模块边界、需改高风险副作用逻辑、且在「不引入 bug」约束下不划算时，明确不做并记录理由，作为下一轮独立立项。
- **「无净收益」是有价值的诚实结论**:证明某层已被前轮优化做到位(如渲染层已 lazy+门控)，能收敛后续探索方向;决定性诊断锁定物理墙同样是产出。
- 瓶颈在自己 lane 外(物理带宽墙、后端冷启动、别路的 mount 门)时如实交棒，不在同一不可测窗口反复加卡撞墙。

## Anti-Patterns

- 没有 baseline 就改代码。
- 一批塞入多个无法归因的优化。
- 用开发模式、热缓存或单次 Lighthouse 证明生产收益。
- 把所有次要请求加入 `Promise.all` 初始化 gate。
- 用 `React.memo`/`useMemo` 到处打补丁，或删掉 load-bearing `await`。
- 通过修改/跳过测试、关闭监控、吞掉主链路错误制造「收益」。
- 对带宽受限瓶颈硬加 preload(零和，见 Bandwidth vs Discovery)。
- 把 CDN、Redis、服务端、数据库改动混入前端优化批次;跨边界改动必须另立目标、权限和回滚方案。
