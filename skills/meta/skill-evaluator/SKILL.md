---
name: skill-evaluator
description: 复盘技能使用和改版效果，核对实际加载、漏选、误选、返工、用户纠正与费用。比较同任务版本，跟踪现场复验和复发，也可评估改进系统本身。制作或重写技能另选。
---

# 技能效果评测

## 适用与边界

- 适用于 Harness、Skill 创建、开源维护等 Skill 的实际改进，也适用于检查本 Skill 自身的流程和记录工具。
- 单次业务缺陷先修使用方项目。只解释机制、只做项目体检或没有可核验证据时，按原任务交付并说明还需观察什么。
- 只读任务只给回执。明确授权后才写本地记录或修改 Skill；改项目门禁、公开仓库及发布仍遵循各自的授权范围。

复盘先分清谁能修复问题。检查选路证据、归因和改进效果用本技能；已决定制作或改写技能时由 `custom-skill-creator` 实施，再回到这里独立验证。只问业务任务时直接处理。

复盘反馈时先还原当时生效的要求。只有指出原要求未满足才计用户纠正，单纯追加或改变要求只计需求变化，即使用户统称为纠正。因偏离原验收条件而重做才计返工。逐轮标注后再汇总，同轮兼有两类反馈时干预只计一次。

## 执行与验证

1. **判断改哪里。** 记录实际触发、被调用的 Skill 版本以及可观察结果。分别核对批准源、项目和用户级安装副本、客户端可见候选、实际读取路径与版本、最终行为。目录指纹相同只说明内容一致。实际版本不明时保留未知，先查加载证据，不拿最新源码代填。确认属于项目缺少能力、执行环境变化，还是按照 Skill 原有规则执行仍会漏检、误报或越界。只把可跨项目复用的经验带回技能库。
2. **冻结验收。** 用同一份 `criteria.md` 固定最小输入、项目基线、客户端、模型、工具及权限、预期产物和禁止副作用。保留一例原样失败，再挑近邻场景检查是否误触发。缺证时记未知；改变验收或关键环境时单独比较。

   排查漏选或误选时，分开记录点名调用与未点名自动选择。用无历史提示的新会话核对可见候选、实际加载和最终行为。点名成功只能验证该调用路径。

3. **回放候选。** 保存旧版指纹及结果。在隔离副本对同一场景分别运行旧版和候选，先证明旧行为按预期失败，再核对候选及近邻场景。只改造成问题的规则，由独立复核者核对输出与副作用。回滚使用已核对的上一版本。若改动本 Skill，冻结旧版验收规则与已有测试，从独立环境运行；新增断言保留旧版应失败的证据。
4. **在真实使用中复验。** 候选回放通过后，用同一候选版处理下一次可比真实任务。记录实际产物、必要的副作用和人工纠正。把原要求下的返工和新增需求分开。缺乏真实复验时保留待复验。后续真实失败须重开，判断回滚或继续迭代。单个案例只支持该案例的结论。

## 观察与查重

遇到漏选或返工时，先列出可见候选、触发方式、最小反例、影响和现场复验条件。无法观测时不要推测。获准登记后，用 `observe` 追加脱敏观察，用 `review --owner unknown` 查询待查事项，用 `review --state needs_followup` 追踪候选。同因线索可以跨项目检索，验收回执不可跨项目复用。见[选路反例、命令和备份恢复](references/observations.md)。

## 本地记录

使用 Python 3.11 或更高版本。将验收和回执文件放在使用方控制的隔离材料目录，在该目录执行。脚本变量填写已核准的 `evidence.py` 的绝对路径，两个版本目录使用同一个 Skill 名称。材料不写入已安装 Skill 目录，避免改变其内容指纹。按实际结果填写 `pass`、`fail` 或 `unknown`。后续任务尚未发生时，等到复验后再登记第四条。

```bash
cd "/path/to/local-case-materials"
evidence_cli="/path/to/installed/skill-evaluator/scripts/evidence.py"

python -B "$evidence_cli" record --skill-dir /path/to/old/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase observe --result fail --evidence observed.md
python -B "$evidence_cli" record --skill-dir /path/to/old/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase replay --result fail --evidence old-replay.md
python -B "$evidence_cli" record --skill-dir /path/to/new/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase replay --result pass --evidence replay.md
python -B "$evidence_cli" record --skill-dir /path/to/new/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase followup --result pass --evidence confirmed.md
python -B "$evidence_cli" status
```

对 `record`、`observe` 和加载技能的 `task`，建议加 `--expected-version "$frozen_sha"`。传入执行时已核实的完整目录 SHA-256，登记时重新计算 `--skill-dir` 并拒绝版本漂移。此检查无法证明客户端真的读取过该目录。

记录保存在 `~/.agents/skill-evolution/evidence.sqlite3`，可用 `AGENT_CONTEXT_HOME` 指定状态根目录。项目与案例仅填写中性短代号，例如 `pilot-a` 和 `missed-check`。按实际执行顺序登记，每个阶段使用独立回执。不得复用同一回执只换结论。记录时间是登记时间，避免把历史补录当作最新执行结果。记录通过 `skill`、`project`、`case`、`criteria` 归组，通过 `version` 区分旧版和候选版。证据摘要用于核对原件；原始材料和版本对应关系由使用方保管，并由独立复核确认结果及环境确实可比。对外分享已确认的脱敏复现、变更和结论。

## 按案例复查

默认 `status` 保留全部明细。先缩小到相关案例，按需用登记输出中的验收和版本 SHA-256 继续筛选。

```bash
python -B "$evidence_cli" status --skill example-skill --project pilot-a --case missed-check --summary
python -B "$evidence_cli" status --criteria-hash "$criteria_sha" --version "$candidate_sha"
```

`--summary` 省略逐条回执。`--version` 选择包含该版本的完整案例，保留旧版和其他候选的证据。顶层 `baseline`、`candidate` 和 `state` 描述当前处理进度。多个候选交错复验时，按 `candidates[版本指纹]` 查各自的旧版和状态，避免用另一候选的结果替代。

- `observed` 表示已有观察，`needs_change` 表示仍需处理问题。现场失败重开，失败版成为新基线。同一基线重开后，原有通过记录仅作历史证据。候选必须等该基线回放失败后重新回放，再取得新的现场复验。
- `needs_followup` 表示候选已通过回放。用原候选和新现场回执登记通过后才记为 `verified`。未知结果不推动状态，回放退化后需重新验证。仍须核对原件，推广到其他项目时分别登记。

用 `field[版本指纹]` 查看[现场复验与复发口径](references/observations.md#现场复验与复发)。没有合格现场回执时该版本没有统计项。

若历史基线的失败回放后来通过，所有依赖该次失败的候选都要重新验证，即使已切换基线。其他基线的候选不受影响。该回执只撤销原依据。要把同一版本作为当前基线的候选，另做一次独立回放并在真实任务复验。按登记顺序判定，不把迟到的旧回执当作新一轮的材料。

## 统计正常任务

若仅为精简指令，预先约定要降低的成本和必须保留的行为，用下面的正常任务对照检查。把常驻上下文和按需读取的开销分列在脱敏回执中。旧版行为正常时保留真实结果，不为进入缺陷复验流程将其标为失败。

明确获准后才用 `task` 登记正常任务。按[计量规则与命令](references/observations.md#正常任务的计量与对照)区分用户纠正、返工、新需求和人工介入。先用 `stats` 查看未配对和未知，再用 `stats --paired-only` 核对同批任务的通过数、无人干预通过数与费用。缺测保留未知，单看纠正为零无法判定无人干预。
