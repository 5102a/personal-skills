---
name: js-ts-reviewer
description: JS/TS 实现与审查，类型、外部输入、架构、异步与边界验证。
---

# JS/TS 编码审查

目标是让代码清晰、稳定、可维护、可演进。先理解现有实现并沿用项目风格；不适用场景：非 JS/TS 语言按目标语言规范审查，单纯文案修改无需套用本架构流程。

## 工作流程

1. **读上下文**：源码、类型、调用方、测试、运行环境（浏览器/Node/SSR/CLI/SDK）与依赖边界。
2. **设计最小改动**：明确目标、非目标、输入输出、失败路径与兼容性；先用类型表达不变量。
3. **编写代码**：纯函数承载业务规则，命令式编排 IO，接口隔离外部依赖，边界校验与显式异步失败处理。
4. **验证和自审**：补关键/边界/失败测试，跑 lint/typecheck/test/build，对照自审清单收尾。

## 核心规范与边界

架构分层图、`PaymentState`/`Result` 类型示例、函数/前端/测试详则见 [architecture-and-examples.md](references/architecture-and-examples.md)：

- **分层边界**：UI/CLI → Application → Domain / Port ← Infrastructure；跨层通过接口注入，业务规则不依赖框架/HTTP/DB。
- **类型规范**：开启 `strict`、`strictNullChecks`、`noImplicitAny`（条件允许加 `noUncheckedIndexedAccess`、`exactOptionalPropertyTypes`）；禁 `any`，未知输入先标 `unknown` 再收窄；用判别联合替代多 boolean，断言仅局部用于已验证边界。
- **错误与异步**：覆盖 loading/success/empty/error/cancel-timeout；不吞错误，错误信息含操作/关键参数/原因；并发明确 `Promise.all` / `Promise.allSettled` 策略，可取消请求用 `AbortController`。
- **外部输入校验**：API、表单、URL、storage、env、文件、消息均不可信；解析、校验、归一化与业务处理分离，边界处用 schema/type guard 收窄。
- **前端与测试**：规则下沉、不存派生状态、DTO 在边界转视图/领域模型；纯函数单测、编排 mock 接口、bug fix 必补复现测试。

## 自审清单

交付前逐项检查：

- 类型是否表达真实业务状态，无不必要的 `any`、宽泛对象或断言。
- 规则、编排、副作用、UI/IO 分层清楚，新增抽象确实降复杂度。
- 错误路径、空数据、边界输入、并发失败均已处理，命名自解释。
- 遵守项目 lint/format/test/目录约定；未验证假设在交付中明确说明。

## 反模式

- 用 `any`、`as unknown as` 或全局补丁掩盖模型不清；多 boolean 表达互斥状态。
- 提前过度抽象；组件直连多个 SDK 并在 JSX 混业务规则；单函数包揽取数/转换/校验/落库/埋点。
- `catch` 空吞或只 `console.log`；绕过现有测试、lint、类型检查或构建门禁。
