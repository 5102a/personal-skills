---
name: engineering-controls-auditor
description: 项目级 AI 工程治理体检、建设、改造及反复返工的环境复盘。排除单个功能和一次性修复。
---

# 工程治理审查

目标：在受控爆炸半径与人类认知预算内，最大化单位综合成本下经独立证伪的有效变更。按证据逐项建设控制，而非堆文档或预建重型基建。

## Use When

- 搭建 AI 协作工程底座或做项目 AI-Native 改造；从反复阻塞/返工排查工程环境共性问题。
- 体检仓库 Agent 友好度、防改闸、数据可逆性并给改造路线，或评估治理能力是否值得引入。

## Do Not Use When

- 开发单个功能、修单个 bug、写单个测试，或只写 AGENTS.md / 文档。
- 未获明确授权与范围就要求直接修改生产环境、分支保护、CODEOWNERS 或密钥；或需要正式合规/法律结论。

## Hard Rules

1. **默认只读**：体检阶段不改文件、CI、仓库设置或外部系统。
2. **保护评分标尺**：CI、Linter、类型检查、契约测试、CODEOWNERS、分支保护、棘轮基线不得为变绿而改；改造须单独说明并与业务变更分开提交（未授权时先确认）。
3. **证据口径**：只认实际命令、退出码与关键输出；未确认一律标 `未知`。
4. **不预建、不复制**：无真实痛点不预建升级项；不整篇复制本 skill 进常驻规则。
5. **经验值可校准**：阈值与分区比例需按本仓数据校准。

适配原则（复用项目工具、裁剪粒度）见 [workflow-details.md](references/workflow-details.md#adaptation-principles)。

## Modes

| 模式 | 触发 | 入口 |
| --- | --- | --- |
| `assess` | 现有项目体检，不改动（默认） | Stage 1–2 |
| `build` | 新项目从零建设 | Stage 1 后按 L0-Min 顺序落地 |
| `retrofit` | 存量项目改造 | 全流程；老仓首日只要求受影响模块可验 |

## Standard Flow

详细清单与授权核对见 [workflow-details.md](references/workflow-details.md)：

| 阶段 | 核心动作与门控 | 主要参考 |
| --- | --- | --- |
| 1. 范围与事实采集 | 只读采集语言/CI/保护/持久化/项目形态/Agent 权限；复盘阻塞追至运行记录；读不到记 `未知` | [pain-triggers.md](references/pain-triggers.md) |
| 2. 对照体检 | 五项核心逐项评 `达成\|部分\|缺失\|未知` 并附证据；只标有证据的痛点升级项；门控 `assess-done` | [core-controls.md](references/core-controls.md) |
| 3. 改造计划与确认 | 多项目先跑 `scripts/check_delivery.py --assignments`；按防改闸→验证→可逆→常驻→痛点排序并核对授权 | [delivery.md](references/delivery.md) |
| 4. 分步落地 | 单一意图最小变更、门禁与业务分离；契约变更走 Red/Green/Dispute；失败两次换诊断源 | [risk-routing.md](references/risk-routing.md) |
| 5. 实测验收 | 执行快路径/防改闸/反假绿/考卷申诉探针并留输出；未执行标 `未验证` | [probes-and-calibration.md](references/probes-and-calibration.md) |
| 6. 交付与校准登记 | 多项目跑 `scripts/check_delivery.py --delivery`；输出已落地/未落地/`[待验推演]` 与校准指标 | [delivery.md](references/delivery.md) |

只需设计质量试点或复盘检查时直接用 `quality-assurance-coordinator`。发现可复现技能规则缺口时按 [按需反馈规则缺口](references/workflow-details.md#按需反馈规则缺口) 处理。

## Verification Checklist

交付前逐项自检：

- 五项核心都有 `达成 / 部分 / 缺失 / 未知` 结论，且附证据或说明未知原因。
- 本次未修改任何门禁或保护配置，或已记录用户确认与独立提交。
- 所有升级项都对应真实痛点证据，没有预建；无大段内容写入常驻上下文文件。
- 探针结论来自实际执行输出，未执行的标 `未验证`；报告不含密钥、令牌、个人信息或未脱敏日志。

## References & Templates

- `references/workflow-details.md`：适配原则、阶段 1–6 详单与规则缺口反馈。
- `references/core-controls.md`：L0-Min 五项核心判定标准、证据与落地做法。
- `references/pain-triggers.md`：痛点触发升级表、止损红线、异构场景原语替换。
- `references/risk-routing.md`：内核/黑盒分区规则、风险路由与 Red/Green/Dispute。
- `references/probes-and-calibration.md`：实测探针步骤、稳定期抽检与待校准清单。
- `references/delivery.md`：多项目派单与交付核验。
- `assets/templates/assessment-report.md`、`assets/templates/task-contract.md`：报告与契约模板。
