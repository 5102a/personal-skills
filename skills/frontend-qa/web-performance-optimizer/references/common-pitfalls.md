# Common Pitfalls

带代码的实战陷阱、症状速查、splitChunks 划分思路、mount 门解耦判据。在 Evidence/Optimize 阶段定位具体现象或落地某类改法时读取。

> **General vs Example Case**:主体是框架/打包器无关的**原理**(`[通用]`)。凡带 `🔧 Example Case` 标记的具体数值(minSize / preload 预算 / maxAsyncRequests / TTI 数字)、包名、文件名，都是**典型 SPA 场景的参考实测示例，不是通用默认**——换项目须按自身环境(带宽、chunk 分布、HTTP 版本、CDN)重新实测。读数字时关注它演示的**调优方法**，不要照抄。

## Symptom → Pitfall Lookup

| 症状 | 看陷阱 |
|------|--------|
| initial chunk 体积不降反增 | 1(default 设 async)、5/13(顶层副作用) |
| TTI 退化 / main chunk 到达变晚 | 2、15(preload 抢带宽)、20(import() 被 setTimeout 推迟) |
| 一批同尺寸 chunk 都很晚才成组完成 | 18(wave-2 并发流拥塞，调 minSize+maxAsyncRequests) |
| CI bundle-diff 报巨量 +KB | 19(被 bootstrap 静态 import 的库误设 async) |
| preload 下载了几百个 chunk / 重复下载 initial | 3、11(收集面过大)、8/9(isInitial 判断错) |
| 页面出现可见调试文字 | 7(JSX 注释)、HTML 模板注入注释 |
| skeleton → 内容出现 flicker / 消息闪现消失 | 4(提前改业务状态)、14(setTimeout×多次 init 竞态) |
| lazy 组件首屏仍触发 chunk 下载 | 12(Skeleton 只是 opacity:0，未真正条件渲染) |
| prefetch 白发、正式路径没命中缓存 | 21(缓存 key 不对齐 / 含运行时随机值) |
| 预取本身把重依赖拉进 initial | 16、21(最早层 prefetch 引业务依赖) |
| 某 UI 迟迟不挂载，但它依赖的数据早就就绪 | 22(mount 门人为耦合) |
| preload/优化本地构建有、线上无效果 | 23(交付层剥离，构建产物 ≠ 线上下发 HTML) |

## Network Root Cause → Fix

| 根因 | 修复 |
|------|------|
| 关键 async chunk 要等打包器 runtime 执行 import() 才开始下载 | HTML `<link rel="preload" as="script">` 提前到 HTML 解析阶段(先确认线上未剥离，见陷阱 23) |
| 大量小 async chunk 抢占 HTTP/2 带宽 | 抬高 splitChunks minSize 合并胶水 chunks(阈值按实测 wave-2 并发流数定，见陷阱 18) |
| CSRF/auth 等全局请求前置逻辑埋在 async route chunk 里，阻塞所有 API | 前移到应用入口顶层(加幂等守卫)，随 main chunk 一起初始化 |
| 关键 API 等 chunk eval 完才发出 | 提前到 main chunk eval 期间并行 prefetch(fail-open .catch()) |
| initial chunk 间共享模块没被提取导致 initial bloat | 检查 default cacheGroup 不能设 `chunks:'async'`(会阻止 initial 共享提取) |
| preload/prefetch 只改到达顺序、不改 group 完成时间 | 属**带宽受限**(非发现受限)，preload 无用，唯一解是砍首屏 JS 字节(见陷阱 24) |

## Bundle Size (Barrel / Side Effects) Root Cause → Fix

| 根因 | 修复 |
|------|------|
| Barrel re-export 无法 treeshake | 改为 deep import:`import { X } from '@scope/path/to/X'` |
| 只有一个消费者从 barrel import 某个函数 | 在目标包新增 subpath export(package.json exports 字段)，仅导出轻量部分 |
| 重型 UI 组件被静态 import 但首屏不渲染 | React.lazy + Suspense 包裹(fallback = 稳定 Skeleton，勿用 null) |
| 移动端/桌面端专属组件被通用路径引入 | 条件 lazy 或 `.mobile.tsx`/`.desktop.tsx` 后缀拆分 |
| Skeleton/Loading 组件静态引入了动画库(如 framer-motion) | 替换为原生 div + CSS |
| 大型面板内部的 tab 子页面被静态 import 全部打入面板 chunk | 每个 tab 用独立的 `createPreloadableComponent`(带 chunkName)，点击/hover 时才加载 |
| 只需读取一个布尔值/枚举，但 import 的文件整条依赖链含重型 UI | 创建 `meta-lite.ts` 只导出轻量谓词/常量，原始文件仍由 lazy 组件消费 |
| 内嵌大图(base64/巨型 PNG)膨胀 JS | 下采样到实际显示尺寸或抽成 CDN 资源(零代码改动，直接降字节) |

## Runtime / Rendering Root Cause → Fix

| 根因 | 修复 |
|------|------|
| 非首屏组件(右侧面板、弹窗、tab)随首屏一起挂载 | Deferred work gating:等「首个可交互」事件或 `requestIdleCallback` 后再挂载 |
| 重型组件在 inited=false 时就被 import | `{inited && <HeavyComponent />}` 门控 + React.lazy 双重保障 |
| 大 chunk 单次 parse/eval 造成 >200ms long task | splitChunks maxSize 把大 chunk 拆成多个 parse 更短的小 chunk |
| 路由 loader 中做了串行数据获取 | 并行 Promise.all + 提前 prefetch 关键 API |
| 组件库 `<Skeleton loading>` 包裹的子组件以为延迟了 | 见陷阱 12:多数实现只是 opacity:0，仍触发 import()，须显式条件渲染 |
| 某 UI mount 被状态信号 gate 住，但二者数据源独立 | 见陷阱 22:人为耦合，解耦是高 ROI 架构级优化(先确认无隐藏副作用依赖) |

## Key Code Patterns

### createPreloadableComponent — 面板内 tab 懒加载
```tsx
import { lazy } from 'react';
export function createPreloadableComponent(factory, chunkName) {
  const LazyComponent = lazy(factory);
  return { Component: LazyComponent, preload: factory }; // preload 可用于 hover/mouseenter 预取
}
// 使用:每个 tab 独立 lazy chunk
const CodeView = createPreloadableComponent(
  () => import(/* webpackChunkName: "panel-code" */ './CodeView'),
  'panel-code',
);
```

### Deferred Work Gate — 非关键工作延迟释放
```tsx
const [released, setReleased] = useState(false);
onFirstInteractive(() => setReleased(true));       // 订阅业务「首个可交互」信号
useEffect(() => {                                   // 1s fail-open 兜底，防事件不触发
  const t = setTimeout(() => setReleased(true), 1000);
  return () => clearTimeout(t);
}, []);
return (<>
  <CriticalInput />
  {released && <Suspense fallback={<PreviewSkeleton />}><HeavyPanel /></Suspense>}
</>);
```

### Earliest-Layer Prefetch — 应用入口顶层，零依赖 fire-and-forget
```ts
// 不返回 promise、不 await、不阻塞
export function earlyPrefetch() {
  try {
    const id = extractIdFromPath();
    if (!id) return;
    void import('@scope/heavy-page/ChatPage').catch(() => {});  // 同步 fire import()(安全:不 eval)
    setTimeout(() => {                                          // API 请求等全局 CSRF/auth hook 装好
      try { for (const url of buildUrls(id)) void fetch(url, { method: 'GET', credentials: 'include' }).catch(() => {}); } catch {}
    }, 0);
  } catch {}
}
```

## splitChunks Cache Group Strategy

各类 cacheGroup 的**划分原则**(框架无关):
- **基础框架库**(react/react-dom/scheduler):initial + async 都要 → 继承顶层 `chunks:'all'`。
- **被 bootstrap 静态 import 的库**:必须 `chunks:'all'`，否则代码内联复制到每个 initial route chunk → 体积暴涨 + bundle-diff 误报(陷阱 19)。
- **跨多路由复用的共享库**:`chunks:'async'`，防止被 main entry transitively 引用而 upgrade 成 initial。
- **重型编辑器/可视化库**(代码编辑器、图表、公式、语法高亮、富文本):确认只被 async 引用后设 `chunks:'async'`，防进 initial。
- **default 组**:不要设 `chunks:'async'`(会阻止 initial 间共享提取)，只加 minSize 过滤。
- **minSize / maxAsyncRequests**:按实测 wave-2 并发流数收敛(陷阱 18)，不是拍脑袋。maxSize 设上限防单 chunk parse 长任务。

> 🔧 **Example Case**(staging CDN + HTTP/2 多轮实测示例，**非通用默认**):`minSize: 120*1024`、`maxAsyncRequests: 22`、`maxSize: 800*1024`;`@example/ui-kit`(被应用根部 `ThemeConfigProvider` 静态引用)设 `chunks:'all'`;`@example/telemetry`(多路由复用且仅异步加载)设 `chunks:'async'`;重型编辑器/图表/公式/语法高亮/富文本库(如 codemirror/mermaid/katex/monaco 等)各独立 `chunks:'async'`。

## Pitfall Catalog

### 1. default cacheGroup 加 `chunks:'async'`
会阻止 initial chunks 间共享模块提取 → main chunk 内联更多依赖、体积增大、eval 变慢。default 不设 chunks(继承上层 'all')，只加 minSize 过滤。

### 2. preload 预算过大抢带宽
**原理**:preload 是 high 优先级，预算给太大会和 initial defer 脚本(main/框架库)抢 CWND 带宽，把 main chunk 到达时间推后 → TTI 不降反升。双重上限(数量 + 总体积)必须按实测最终 TTI 收敛，不能只看「覆盖了几个大 chunk」。
> 🔧 **Example Case**:39 个 preload → main 从 T+800 延后到 T+1540，TTI 2800→3300ms;12 个/1.5MB 也把 main 推到 T+1600。收敛值 8 个/1.3MB(~400KB gzip) + 排除 <60KB 小 chunk，initial defer 仍能 T+500-600ms 完成。回退档 3-preload/1MB/30KB。

### 3. preload 收集包含 initial chunks
必须双重过滤 isInitial(`group.isInitial()` 遍历 + 打包器产出的 assets.js 白名单)，否则框架库/main 等 initial defer 脚本被错误 preload 为 high 优先级，重复下载 + 抢带宽。

### 4. 优化改变了渲染时序
提前设置 inited/pageType/isNewChatInput 等业务状态来「提前渲染」会导致:skeleton → 引导页 → 最终状态三段跳 flicker;service 未初始化就调业务方法 → error toast;setTimeout 回调和新 init 竞态 → 消息列表出现又消失。**规则**:只提前数据预取和 chunk 下载，不提前业务状态变更;需要改时序时加 epoch counter 防竞态。

### 5 / 13. 模块顶层副作用毒死 code splitting
barrel 顶层的 `registerAllBuiltins()` 之类副作用，只要有任何 import 指向该 barrel(哪怕只取一个函数)，整个注册链就执行，拉入 MB 级依赖。解法:①新建无副作用的 subpath export;②把注册移到实际 UI 组件挂载时调用;③审计 import 目标文件是否有顶层副作用，不只看大小。

### 6. cacheGroup test 正则过于宽泛
过宽的 test 会把 strategy/、config/、type.ts 等被主页面静态 import 的轻量文件也命中，导致整个 panel chunk 成为主页面的 Promise.all sibling。精确匹配重型子路径，排除轻量 meta/type/hooks 文件。

### 7. JSX 注释泄露到页面
React 里 JSX 注释 `{/* __dbg... */}` 中的内容可能渲染为可见文本。所有调试标记提交前删除。HTML 模板里同理:EJS 非转义输出注入的注释若不在合法 HTML 元素内会被实体转义成可见文字——不要在 HTML 模板注入调试注释。

### 8. 用 `chunk.runtime` 判断 isInitial
rspack 中 `chunk.runtime` 在所有 chunk 上都有值，`!!chunk.runtime` 永远 true。用 `chunk.isOnlyInitial()` / `canBeInitial()` + `ChunkGroup.isInitial()`。

### 9. isInitialChunk 判断不充分
单一 API 不可靠，须三者交叉:`chunkGraph.isInitialChunk(chunk)` + `ChunkGroup.isInitial()` 遍历 + html-webpack-plugin 的 assets.js 白名单兜底。

### 10. API prefetch 没有 fail-open
prefetch 失败不能阻塞主流程。fire-and-forget + `.catch(() => {})`，失败静默。

### 11. 误用 `chunk.getAllAsyncChunks()` 收集 preload siblings
`getAllAsyncChunks()` 返回传递闭包(所有间接依赖)，收集过多且含 initial groups。改为遍历 `chunk.getChunkGroups()`，收集同组 siblings，过滤 `isInitial()`。

### 12. Skeleton 的 loading 属性并不阻止 chunk 加载
```tsx
<Skeleton loading={!inited}><LazyHeavyComponent /></Skeleton> // ❌ 多数实现只 opacity:0，仍触发 import()
{inited ? <LazyHeavyComponent /> : <Skeleton />}              // ✅ 必须显式条件渲染
```

### 14. setTimeout 和 init 竞态导致 flicker
init 可能被调用两次(占位 → 真实 ID 返回)，第一次 init 里的 setTimeout 若无 guard 会在第二次 init 后触发，导致列表出现→消失→出现。加 epoch counter:`const epoch = ++this.epoch; setTimeout(() => { if (epoch !== this.epoch) return; ... }, 0)`。

### 15. preload 数量调优不看最终 TTI
只看 chunk 大小做决策不够。理论更优的配置可能因 wave-2 拥塞让 TTI 退化。每次调优后必须测量浏览器真实环境的最终 TTI。

### 16. 最早层 prefetch 引入业务依赖
最早层 prefetch 在 main chunk eval 期间运行，若 import 业务包/ApiClient/router，反而把重依赖拉进 initial chunk。零静态依赖:只用原生 fetch + 服务端 inline 注入的全局 FG 变量。

### 17. Skeleton 样式被意外修改
组件树重构容易无意改到 Skeleton 的 DOM 结构/className。每次优化后截图对比 Skeleton 外观和基线一致——样式偏移/宽度变化是用户可见 bug。skeleton header 高度与真实 header 差几 px 都会在落定瞬间造成整体位移(同类:早渲染 overlay/旁路 iframe 定位必须与最终组件位置对齐，硬编码偏移不可靠，需实测)。

### 18. 只调 minSize 不看 wave-2 并发流数（CWND 拥塞根因）
**HTTP/2 下真正拖慢 TTI 的常常不是「体积」而是「并发流数」**:几十个中等 chunk 在单连接上公平排队，P99 完成时间被拉长。用 minSize(合并胶水 chunk) + maxAsyncRequests(限制单次 import() 并行数)两个旋钮把并发压到浏览器 H2 单连接推荐并发(~25-30)以内，留几个槽给 preload+API。诊断信号:Network 瀑布里一批同尺寸 chunk 同时开始、都很晚才成组完成 = 并发流拥塞，不是体积问题。注意:wave-2 的并发常来自**多个独立 import() 调用点同时 fire**(route + 入口预取 + 面板 prefetch)，未必是 splitChunks 能解——调 maxAsyncRequests 后产物逐字节相同即可证明。
> 🔧 **Example Case**:minSize=80KB → wave2 ~48 并发 → 130KB chunk 被 40+ 路排队拖到 T+2470ms → INPUT_TTI 卡在 2.8-2.9s;minSize=120KB + maxAsyncRequests=22 → wave2 降到 ~30-35 → P99 1700→600ms(代价单 chunk +50ms parse)。

### 19. 把「被 initial bootstrap 静态 import 的库」设成 `chunks:'async'`
**原理**:只被 lazy/async 引用的库才适合 `'async'`。被 bootstrap 阶段静态 import 的库设成 `'async'` 后打包器无法抽取共享 chunk，几百 KB 内联复制到每个 initial route chunk → 体积暴涨、bundle-diff 巨量误报。判据:先确认库是「只被 lazy/async 引用」还是「被 bootstrap 静态引用」，后者一律 `'all'`。CI bundle-diff 体积告警多因此类 cacheGroup 误从 `'all'` 改 `'async'`——**精准改回该组，别整体回滚整个 splitChunks**。
> 🔧 **Example Case**:`@example/ui-kit` 被应用根 `ThemeConfigProvider` 静态 import，误设 `'async'` 后数百 KB 内联复制到多个入口 chunk → bundle-diff 误报巨量增长。

### 20. 提前 fire 的 import() 路径和正式 loader 不一致 → 无法 dedupe
**原理**:入口预取里 fire 的 `import()` 路径必须和正式消费处(React.lazy / route loader)**完全一致**(含全路径、magic comment)，打包器才能命中同一 chunk Promise，不二次下载。**反直觉点:不要用 setTimeout(0) 包 import()**——setTimeout 会把「插 `<script async>` 发起 chunk 请求」推迟到 main 同步 eval + 首次 render 之后(实测损失百毫秒级)。import() 本身只插标签不 eval 模块，main eval 期间同步调用是安全的。但依赖全局请求前置逻辑(CSRF/auth hook)的 **API 预取请求要 setTimeout(0)**，等 hook patch 完 fetch。

### 21. 多层 prefetch 职责混淆
优化首屏预取常需两层，触发时机/依赖约束/手段不同，不能混:

| 层 | 触发时机 | 依赖约束 | 手段 |
|----|---------|---------|------|
| 最早层(应用入口顶层) | main chunk eval 期间(最早) | 零静态业务依赖，只用原生 fetch + 同步读全局 FG 变量 | fire import() + 若干 GET API |
| 路由层(route commit / loader) | 路由匹配后 | 只用已在 initial chunk 的轻量 API client/工具函数，不引 barrel | 数据层缓存在途 promise 去重(如 queryClient.prefetchQuery) |

- prefetch 缓存 key 必须和正式路径严格对齐，否则填充的 promise 不被正式请求命中，白发。
- 不预取 key 含运行时随机值的 API(如含每次生成的 `sessionNonce`/`wsToken`，预取侧的值与正式路径不一致，结果不被消费)。
- 分流用的全局 feature flag 变量若由服务端 inline 注入、早于所有 defer bundle，可同步读，无需 await 异步初始化;据分流只发一条 URL，避免双发。
> 🔧 **Example Case**:`entry-prefetch.ts`(顶层，零业务依赖，同步读服务端注入的 `window.__FEATURE_FLAGS__`，fire `import()` + 关键 GET) + `route-prefetch.ts`(路由级，只用轻量 API client 与路径解析工具，避免引 barrel 拉入数百 KB 间接依赖，通过 `queryClient.prefetchQuery` 与正式请求对齐 cache key 去重);不预取 key 含运行时随机值的 WebSocket token 接口。

### 22. mount 门人为耦合（UI 被无关状态信号 gate 住）
**原理**:某 UI 迟迟不挂载，排查发现它的 mount 被某个状态信号 gate 住(如 `!chatReady` 等会话历史)，但该 UI 真正需要的数据源与那个信号**零数据依赖**(如预览 iframe 的 src 来自应用状态 store，与会话历史无关)——这是**人为耦合**，不是必要时序。解耦(让 UI 用自己的数据源独立挂载)是架构级高 ROI 优化，还能消除连锁放大(如晚挂载的面板同时负责预览实例注册轮询，晚挂 → 取数延迟被放大)。
**前置校验**:解耦前必须确认无隐藏依赖——被 gate 的组件是否顺带承担了副作用(预览实例注册、埋点、订阅);解耦是否会改用户可见 loading 态(把三段式 loading 变两段会破「渲染顺序不变」底线)。若解耦要动用户可见行为，权衡后可能不做，记为「未解决机会」。
> 🔧 **Example Case**:某工作台预览面板耗时约 8s，根因是 `!chatReady` mount 门(等待会话历史初始化)，而 iframe 所需的实例 ID、预览地址和鉴权票据均不依赖会话历史——属于纯人为耦合;但拆门会改 loading 态破底线，需权衡。

### 23. 构建产物 ≠ 线上最终 HTML（交付层剥离）
**原理**:webpack/rspack `dist/index.html` 里的 `<link rel="preload">`、内联脚本等，在 SSR / 边缘渲染层 / 网关下发时可能被二次渲染剥离(常见:保留 dns-prefetch/preconnect 却丢 preload)。只看本地 dist 产物会误判「优化已生效」，实际线上 HTML 根本没有。**规则**:凡改动落在 HTML 交付层(preload/inline/meta)，必须 `curl` 线上实际下发 HTML(带 Cookie/lane 头)核对，不能只看构建产物;单测 mock 覆盖不到端到端注入，CI 绿灯不能证明生效。
> 🔧 **Example Case**:本地构建 `dist/index.html` 有 4 个 preload，staging 线上下发 HTML 为 0——SSR 交付层二次渲染丢弃，PR 声明的 preload 优化实际未在生产落地。改交付层前须先确认下发链路是否保留。

### 24. 混淆「带宽受限」与「发现受限」，对带宽墙硬加 preload
**原理**:preload/prefetch 只解决「资源太晚被**发现**」(discovery-limited);若单连接带宽已被打满，它们只改到达顺序、不改 group 完成时间(零和)——此时是**带宽受限**(bandwidth-limited)，唯一有效手段是**降字节**(拆包/删重复/砍首屏 JS/下采样大图)。**判据**:把某 chunk 提前到极致下好，再看关键 mark 是否前移——若纹丝不动，说明它不在关键路径 / 带宽已饱和，别再加 preload 撞同一堵墙。这类「决定性诊断」本身即产出:锁定物理墙能救全局，避免其他优化路白费力气。
> 🔧 **Example Case**:单 H2 连接 ~1005KB/s 排空 1831KB wave;把 chunk 提前 3.1s 下好但预览 iframe 首帧 0 位移(首帧真凶是后端预览环境冷启动) → 证明 chunk 下载不是该瓶颈，preload/更早 prefetch 都撞同一堵墙。
