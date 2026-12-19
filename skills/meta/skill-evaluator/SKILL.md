---
name: skill-evaluator
description: 复盘技能实际加载、漏选误选、返工费用、用户纠正、同任务对比与现场复验复发。制作重写技能另选。
---

# 技能效果评测

## 适用与边界

- 适用于各类 Skill 的实际改进与本 Skill 自身流程/工具评估；制作或改写技能交 `custom-skill-creator`，单次业务缺陷先修项目，只读任务只给回执。
- 先还原当时生效要求：仅未满足原要求才计**用户纠正**，追加/改变要求计**需求变化**，偏离原验收重做才计**返工**；同轮兼有两类反馈时干预只计一次。

## 执行与验证

1. **判断改哪里**：分别核对批准源、安装副本、可见候选、实际读取路径与版本、最终行为（指纹一致仅证明内容一致，未知不拿最新源码代填）；只把可跨项目复用经验带回技能库。
2. **冻结验收**：同一 `criteria.md` 固定最小输入、基线、客户端/模型/权限、预期产物与禁止副作用，保留原失败例及近邻反例。漏选/误选须分开记录点名调用与新会话未点名自动选择。
3. **回放候选**：隔离副本同场景跑旧版与候选，先证明旧版按预期失败，再核对候选与近邻，由独立复核者验收；改动本 Skill 须冻结旧验收与已有测试并留旧版失败证据。
4. **现场复验**：同一候选版在下一可比真实任务复验并区分返工与新需求；缺真实复验保留 `needs_followup`，后续失败须重开。

## 观察、记录与复查

- **观察与查重**：获准登记后用 `observe` 追加脱敏观察，用 `review --owner unknown` / `--state needs_followup` 追踪；同因线索可跨项目检索，验收回执不可跨项目复用。详见 [observations.md](references/observations.md)。
- **本地记录**（Python 3.11+，材料放隔离目录不写入已安装 Skill，记录库默认 `~/.agents/skill-evolution/evidence.sqlite3`）：
  ```bash
  python -B "$evidence_cli" record --skill-dir /path/to/skill --project pilot-a --case missed-check --criteria criteria.md --phase <observe|replay|followup> --result <pass|fail|unknown> --evidence <file.md> --expected-version "$frozen_sha"
  python -B "$evidence_cli" status --skill example-skill --project pilot-a --case missed-check --summary
  ```
- **状态与基线失效**：`observed` / `needs_change` / `needs_followup` / `verified` 流转、多候选 `candidates[版本指纹]`、`field[版本指纹]` 及历史基线回放反转的撤销规则见 [record-and-review.md](references/record-and-review.md)。

## 统计正常任务

仅为精简指令时，预先约定降本目标与必保行为，分列常驻上下文与按需读取开销，保留旧版真实结果。获准后用 `task` 登记、`stats` 查未配对/未知、`stats --paired-only` 核对同批任务的通过率、无人干预率与费用（缺测保留未知）。细则见 [计量规则与命令](references/observations.md#正常任务的计量与对照)。
