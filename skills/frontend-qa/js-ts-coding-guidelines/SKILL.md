---
name: js-ts-coding-guidelines
description: 用于指导 JavaScript/TypeScript 代码编写、重构、代码评审和架构收敛。适用于前端、Node.js、CLI、SDK、库代码、React/Vue 组件、业务服务、工具函数、类型建模、错误处理、异步流程、模块拆分、低耦合改造、可读性优化、测试补齐和 Code Review 场景；目标是写出类型清晰、职责单一、边界明确、优雅易读、低耦合、可验证的 JS/TS 代码。
---

# JS/TS 编码范式与规范

使用本 skill 时，把目标从“让代码能跑”提升到“让代码清晰、稳定、可维护、可演进”。先理解现有实现，再按项目已有风格落地；不要用抽象、范式或重构包装没有价值的改动。

## 工作流程

1. 先读上下文
   - 阅读相关源码、类型、调用方、测试、配置和已有约定。
   - 确认运行环境：浏览器、Node.js、服务端渲染、CLI、SDK、库代码或测试代码。
   - 找出模块边界、数据来源、副作用位置、错误传播方式和现有依赖方向。

2. 设计最小稳定改动
   - 明确目标、非目标、输入输出、失败路径和兼容性影响。
   - 优先沿用仓库已有模式；只有现有模式明显导致复杂度、耦合或错误时再调整。
   - 先让类型表达业务不变量，再写实现。

3. 编写代码
   - 用纯函数承载业务规则，用命令式代码编排流程，用接口隔离外部依赖。
   - 保持模块职责单一，避免跨层直接访问实现细节。
   - 外部输入必须校验，异步失败必须显式处理。

4. 验证和自审
   - 补齐或更新覆盖关键路径、边界路径和失败路径的测试。
   - 运行项目已有 lint、typecheck、test、build 或定向验证。
   - 收尾前按“自审清单”检查并直接修正明显问题。

## 推荐架构边界

默认按依赖方向组织代码，让业务规则远离框架和基础设施细节：

```mermaid
flowchart TD
  UI["UI / CLI / Controller"] --> App["Application / Use Cases"]
  App --> Domain["Domain / Business Rules"]
  App --> Port["Ports / Interfaces"]
  Infra["Infrastructure / API / DB / Storage"] --> Port
  Infra --> External["External Services"]
```

执行要求：

- UI/Controller 只处理展示、输入收集、路由、事件和用户交互。
- Application 层负责编排流程、权限、事务、重试、日志和跨模块协作。
- Domain 层表达业务概念、规则、状态机和纯计算，避免依赖框架、HTTP、DB、localStorage。
- Infrastructure 层封装 API、数据库、缓存、文件系统、浏览器能力和第三方 SDK。
- 跨层依赖通过接口或函数参数注入，不在核心逻辑里直接 new 具体实现。

## 类型规范

- 开启并尊重 `strict`、`strictNullChecks`、`noImplicitAny`；项目允许时启用 `noUncheckedIndexedAccess` 和 `exactOptionalPropertyTypes`。
- 禁止用 `any` 绕过问题；确实未知的数据先用 `unknown`，在边界处收窄。
- 用判别联合表达有限状态，不用多个 boolean 拼复杂状态。
- 用具名类型表达业务语义，避免所有概念都退化成 `string`、`number`、`Record<string, unknown>`。
- 公共 API 的输入输出要显式建模；不要把页面内部临时类型泄漏成跨模块契约。
- 类型断言只用于边界已验证但 TypeScript 无法推断的场景，并尽量局部化。

推荐：

```ts
type PaymentState =
  | { status: 'pending' }
  | { status: 'paid'; paidAt: Date }
  | { status: 'failed'; reason: string };

function canRefund(payment: PaymentState): boolean {
  return payment.status === 'paid';
}
```

避免：

```ts
type PaymentState = {
  isPending: boolean;
  isPaid: boolean;
  isFailed: boolean;
  reason?: string;
};
```

## 编程范式

- 函数式核心：业务规则、数据转换、校验、格式化优先写成纯函数。
- 命令式编排：涉及 IO、状态更新、事务、请求、日志、重试时，用直白步骤表达流程。
- 组合优于继承：用函数、对象组合、依赖注入和小接口组合能力，少用继承树。
- 声明式 UI：组件表达 state 到 view 的映射，避免手动同步多个派生状态。
- 状态机思维：复杂流程用判别联合或状态机建模，明确合法迁移和失败态。
- Result 风格：表单校验、权限判断、可恢复业务失败可以返回显式结果；系统异常、不可恢复错误再抛出。

示例：

```ts
type Result<T, E> =
  | { ok: true; value: T }
  | { ok: false; error: E };

function parsePositiveAmount(value: string): Result<number, 'INVALID_AMOUNT'> {
  const amount = Number(value);
  if (!Number.isFinite(amount) || amount <= 0) {
    return { ok: false, error: 'INVALID_AMOUNT' };
  }
  return { ok: true, value: amount };
}
```

## 函数和模块规范

- 函数名说明意图，不用 `handleData`、`processInfo`、`doCheck` 这类空泛命名。
- 函数保持单一职责；超过 3 个参数时优先改成对象参数。
- 把“计算什么”和“如何取数/存数/发请求”拆开。
- 不在工具函数里隐藏全局状态、时间、随机数、环境变量或 IO，除非函数名和层级明确表达副作用。
- 模块导出保持小而稳定；不要导出内部实现细节。
- 避免循环依赖；出现循环依赖时优先抽出共享类型、纯函数或接口层。
- 不写“聪明但难读”的链式表达；当表达式承担多个意图时拆成具名中间变量。

## 错误和异步规范

- 异步调用必须考虑 loading、success、empty、error、cancel/timeout 这些状态中与当前场景相关的部分。
- 不吞错误；捕获后要么转换成业务错误，要么记录上下文并继续抛出。
- 错误信息面向排障，包含操作、关键参数和失败原因；不要只写 `failed`。
- 并发用 `Promise.all`、`Promise.allSettled`、队列或限流时，明确失败策略。
- 需要取消的请求使用 `AbortController` 或框架已有取消机制。

## 外部输入和边界

- API 响应、表单、URL 参数、localStorage、环境变量、文件内容、消息队列事件都视为不可信输入。
- 在边界处完成 schema 校验或 type guard，核心逻辑只接收已收窄类型。
- 推荐使用项目已有校验库；若没有，优先选择轻量可读的 type guard 或 schema。
- 解析、校验、归一化、业务处理分开写，避免一个函数同时做四件事。

## 前端代码要求

- 组件负责视图和交互，业务规则下沉到 hook、controller、use case 或纯函数。
- 不重复存储可派生状态；从 props、query、store 或已有 state 计算即可。
- hooks 命名和职责清晰，避免一个 hook 同时负责请求、权限、格式化、弹窗和埋点。
- 列表项、表单字段、异步状态和空状态要有稳定 key、稳定布局和明确错误提示。
- 不把服务端 DTO 直接塞进 UI 深层使用；在边界处转换成视图模型或领域模型。

## 测试策略

- 纯函数和领域规则写单元测试。
- 编排流程写用例级测试，mock 基础设施接口而不是 mock 内部实现。
- UI 组件至少覆盖关键交互、条件渲染、异常态和回归风险点。
- bug fix 必须补能复现问题的测试，除非项目没有测试基础；无法补测时说明原因并给出人工验证。
- 不为了覆盖率写无断言、只跑快照、只测实现细节的测试。

## 自审清单

交付前逐项检查：

- 类型是否表达了真实业务状态，是否还存在不必要的 `any`、宽泛对象或断言。
- 规则、编排、副作用、UI/IO 是否分层清楚。
- 新增抽象是否真的降低复杂度，而不是只增加跳转。
- 错误路径、空数据、边界输入、并发失败是否被处理。
- 命名是否能让下一位维护者不用猜上下文。
- 改动是否遵守项目已有 lint、format、测试和目录约定。
- 是否有未验证的假设；如果有，必须在交付说明里明确。

## 反模式

遇到以下情况优先修正：

- 用 `any`、`as unknown as` 或全局类型补丁掩盖模型不清。
- 为了复用而提前抽象，导致读者需要跨多个文件理解简单逻辑。
- 组件直接调用多个基础设施 SDK，并在 JSX 中夹杂业务规则。
- 一个函数同时取数、转换、校验、落库、埋点、展示错误。
- 用多个 boolean 表达互斥状态。
- catch 后空处理，或只 `console.log` 后继续当成功执行。
- 新代码绕过现有测试、lint、类型检查或构建门禁。
