# 架构分层、范式与代码示例

配合 `SKILL.md` 使用。落地前先确认仓库已有风格与分层，避免为套模板引入无价值抽象。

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

## 类型示例（判别联合）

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

## 编程范式与 Result 示例

- 函数式核心：业务规则、数据转换、校验、格式化优先写成纯函数。
- 命令式编排：涉及 IO、状态更新、事务、请求、日志、重试时，用直白步骤表达流程。
- 组合优于继承：用函数、对象组合、依赖注入和小接口组合能力，少用继承树。
- 声明式 UI：组件表达 state 到 view 的映射，避免手动同步多个派生状态。
- 状态机思维：复杂流程用判别联合或状态机建模，明确合法迁移和失败态。
- Result 风格：表单校验、权限判断、可恢复业务失败可以返回显式结果；系统异常、不可恢复错误再抛出。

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

## 函数与模块规范

- 函数名说明意图，不用 `handleData`、`processInfo`、`doCheck` 这类空泛命名。
- 函数保持单一职责；超过 3 个参数时优先改成对象参数。
- 把“计算什么”和“如何取数/存数/发请求”拆开。
- 不在工具函数里隐藏全局状态、时间、随机数、环境变量或 IO，除非函数名和层级明确表达副作用。
- 模块导出保持小而稳定；不要导出内部实现细节。
- 避免循环依赖；出现循环依赖时优先抽出共享类型、纯函数或接口层。
- 不写“聪明但难读”的链式表达；当表达式承担多个意图时拆成具名中间变量。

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
