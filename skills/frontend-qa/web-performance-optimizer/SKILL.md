---
name: web-performance-optimizer
description: 定位和复测 Web 加载、LCP、INP、交互和包体积等性能问题。排除单纯文案改写。
---

# 网页性能优化

主线：**MDFV (Measure → Diagnose → Fix → Verify) + 成对基准回归 + 多路发散→ROI 收敛→精准叠加/回退**。无 baseline 不改代码；每卡单假设、独立提交、成对验证。

## Use When

- 页面加载慢、白屏久、首屏或交互卡顿；`LCP/FCP/INP/TTFB/CLS/TBT/TTI` 或业务 marker 未达标。
- 输入框、iframe、面板/弹窗、非默认 tab 或路由切换卡顿。
- 大型依赖、bundle、chunk、懒加载、请求瀑布或性能回归需要治理。

## Do Not Use When

- 纯后端延迟且无浏览器体验目标；或目标是 build/compile 速度、动画效果、内存泄漏专项。
- 缺少目标 URL 或可用生产服务/部署环境且用户无法补充。

## Operating Contract

循环：`Scope → Setup → Smoke → Baseline → Evidence → Optimize → Verify → Decide`。

- 先测再改、先验再交付；默认生产构建 + Playwright（宿主限定 AAP 等工具时按获准工具采集等价指标，无法采集标未验证）。
- 每轮 1–2 张卡，回归后降为 1 张，始终从通过底线的 `best` 继续；每卡独立提交 `perf(<scope>): <中文原因>`，无明确要求不 push/PR。
- 收益须超同环境噪声；早触发/prefetch 须 fail-open（`.catch(() => {})`、1s 超时、不阻塞主链），保持既定时序和平台 guard。

## Entry Protocol

1. 解析 repo、URL、Cookie/header、核心 selector/interaction、目标与风险；脚本 Cookie 环境变量仅绑定精确主机。
2. 缺 URL、登录态或方向时只提一组最小澄清问题，回答后即继续。
3. 识别包管理器、构建、生产启动、类型检查、单测与浏览器入口；告知已进入前端性能 goal mode。

## Stage Gates

详细执行步骤见 [Stage Gates 清单](references/stage-gates.md)：

| 阶段 | 核心动作与门禁 | 细则 |
| --- | --- | --- |
| 1. Scope & Setup | 记录分支/dirty/范围，初始化 `state.json`，固定底线（无白屏、FCP 回归 <100ms、保懒加载边界） | [stage-gates.md](references/stage-gates.md#1-scope-and-setup) |
| 2. Smoke | 零代码改动；`curl -sI` + `perf-collect.mjs`（`PERF_MARK_MATCH=exact`）+ `perf-verify.mjs` + 生产构建；任一失败即停 | [stage-gates.md](references/stage-gates.md#2-smoke--无业务代码改动) |
| 3. Baseline | 同环境 3 次 cold run（新 context）取 median，存 `[initial]`/异步 chunk 快照与噪声带宽；已达标则收尾 | [stage-gates.md](references/stage-gates.md#3-baseline) |
| 4. Evidence | Build / HTML-Resource / Runtime / Code 四层归因；先判带宽 vs 发现受限，按 `impact×confidence÷risk÷effort` 排序 | [common-pitfalls.md](references/common-pitfalls.md) |
| 5. Optimize | 一卡一假设入 `state.json`；P0 懒加载/并行/去 barrel，P1 预加载/去重，P2 须 `allow-structure`；只预取不改状态 | [optimization-playbook.md](references/optimization-playbook.md) |
| 6. Verify & Decide | `tsc` → 单测 → 生产构建 → chunk diff → verifier → ×3 median；灰度做成对回归，交付层 `curl` 线上 HTML | [verification-contract.md](references/verification-contract.md) |

预计超过 1 小时时每 30 分钟派发 `perf-watchdog` 并持久化 `state.json.rounds`（细则见 [stage-gates.md](references/stage-gates.md#watchdog-and-persistence)）。

## Stop Conditions & Deliver

- **停止条件**：成功达标；预算耗尽（8 轮/20 文件/时限）；连续 2 批低于噪声或同瓶颈 2 轮收益 <50ms；连续 3 批回滚；环境阻塞；或收益边际时主动放弃并记录。
- **验收与交付**：从 `best` 复验并输出 baseline/final 表、每轮瓶颈/改动/收益/SHA、底线结果、chunk 与懒加载 diff、测试/浏览器验证、未解决机会、可 `git revert` 列表及 `state.json`。推断不得写成实测。

## References and Scripts

- [references/stage-gates.md](references/stage-gates.md)：阶段 1–6 细则、watchdog 与持久化。
- [references/optimization-playbook.md](references/optimization-playbook.md)：分支选择、带宽/发现受限与放弃判据。
- [references/common-pitfalls.md](references/common-pitfalls.md)：症状→陷阱速查与代码模式（24 条陷阱）。
- [references/verification-contract.md](references/verification-contract.md)：`state.json`、验证、成对回归、回滚与报告。
- `scripts/perf-collect.mjs`：Playwright + PerformanceObserver 采集。
- `scripts/perf-verify.mjs`：核心 selector/interaction/pageerror 功能验证。

## Non-Negotiables

- N=3 median；生产模式；Smoke first；No code before baseline。
- 回归即精准回退至基线（不夹带无关改动、不覆盖用户 dirty）；达标不能掩盖底线回归。
- lazy 边界保持、Suspense fallback 必须为 Skeleton；早触发 fail-open；带宽墙不硬加 preload。
- 只提前数据/chunk，不提前业务状态；交付层改动验线上 HTML；灰度做成对基准回归。
- 配置变更需 `allow-structure`；每卡独立提交；不 push/PR；不破暗色模式/i18n/异常上报/反向依赖。
