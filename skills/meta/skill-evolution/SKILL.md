---
name: skill-evolution
description: 当可复用 Skill 在实际使用中反复漏检、误报、越界或增加返工，或用户要求验证一个 Skill 改版是否有效时使用。冻结验收，比较旧版和候选版，记录脱敏回执，在真实任务复验并决定保留、回滚或重开。
---

# Skill 自我演进

## 适用与边界

- 适用于 Harness、Skill 创建、开源维护等 Skill 的实际改进，也适用于检查本 Skill 自身的流程和记录工具。
- 单次业务缺陷先修使用方项目。只解释机制、只做项目体检或没有可核验证据时，按原任务交付并说明还需观察什么。
- 只读任务只给回执。明确授权后才写本地记录或修改 Skill；改项目门禁、公开仓库及发布仍遵循各自的授权范围。

## 执行与验证

1. **判断改哪里。** 记录实际触发、被调用的 Skill 版本以及可观察结果。确认属于项目缺少能力、执行环境变化，还是按照 Skill 原有规则执行仍会漏检、误报或越界。只把可跨项目复用的经验带回技能库。
2. **冻结验收。** 用同一份 `criteria.md` 固定最小输入、项目基线、客户端、模型、工具及权限、预期产物和禁止副作用。保留一例原样失败，再挑近邻场景检查是否误触发。缺证时记未知；改变验收或关键环境时单独比较。
3. **回放候选。** 保存旧版指纹及结果。在隔离副本对同一场景分别运行旧版和候选，先证明旧行为按预期失败，再核对候选及近邻场景。只改造成问题的规则，由独立复核者核对输出与副作用。回滚使用已核对的上一版本。若改动本 Skill，冻结旧版验收规则与已有测试，从独立环境运行；新增断言保留旧版应失败的证据。
4. **在真实使用中复验。** 候选回放通过后，用同一候选版处理下一次可比真实任务。记录实际产物、必要的副作用和人工纠正。缺乏真实复验时保留待复验。后续真实失败须重开，判断回滚或继续迭代。单个案例只支持该案例的结论。

## 本地记录

使用 Python 3.11 或更高版本。将验收和回执文件放在使用方控制的隔离材料目录，在该目录执行。脚本变量填写已安装的 `evidence.py` 的绝对路径，两个版本目录使用同一个 Skill 名称。材料不写入已安装 Skill 目录，避免改变其内容指纹。按实际结果填写 `pass`、`fail` 或 `unknown`。后续任务尚未发生时，等到复验后再登记第四条。

```bash
cd "/path/to/local-case-materials"
evidence_cli="/path/to/installed/skill-evolution/scripts/evidence.py"

python -B "$evidence_cli" record --skill-dir /path/to/old/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase observe --result fail --evidence observed.md
python -B "$evidence_cli" record --skill-dir /path/to/old/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase replay --result fail --evidence old-replay.md
python -B "$evidence_cli" record --skill-dir /path/to/new/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase replay --result pass --evidence replay.md
python -B "$evidence_cli" record --skill-dir /path/to/new/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase followup --result pass --evidence confirmed.md
python -B "$evidence_cli" status
```

记录保存在 `~/.agents/skill-evolution/evidence.sqlite3`，可用 `AGENT_CONTEXT_HOME` 指定状态根目录。项目与案例仅填写中性短代号，例如 `pilot-a` 和 `missed-check`。按实际执行顺序登记，每个阶段使用独立回执。不得复用同一回执只换结论。记录时间是登记时间，避免把历史补录当作最新执行结果。记录通过 `skill`、`project`、`case`、`criteria` 归组，通过 `version` 区分旧版和候选版。证据摘要用于核对原件；原始材料和版本对应关系由使用方保管，并由独立复核确认结果及环境确实可比。对外分享已确认的脱敏复现、变更和结论。

下次遇到同类任务，先用只读的 `status` 找到同一项目代号、案例代号和验收指纹的记录。`observed` 表示已有观察，`needs_change` 表示仍需处理问题，`needs_followup` 表示候选已通过回放、等待真实复验，`verified` 表示已登记该候选在此案例的现场通过，仍需核对原件。复验时核对使用的是原候选版本，使用新的现场回执登记。推广到其他项目时分别登记，等同一改法在不同情境得到验证再归纳共同规则。

评估效果时，按同一口径连续记录真实任务的成功和失败，未知单列。只登记缺陷的记录缺少分母，无法估算总体成功率。比较漏检、误报、人工返工和新增开销，分别报告实际结果。
