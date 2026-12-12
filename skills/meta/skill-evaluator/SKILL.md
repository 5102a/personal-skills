---
name: skill-evaluator
description: 复盘 Skill 使用、漏选、误选、越权和返工，评估技能改进系统本身。固定判据，对照版本回放并跟踪真实复验。制作或重写技能另选。
---

# 技能效果评测

## 适用与边界

- 适用于 Harness、Skill 创建、开源维护等 Skill 的实际改进，也适用于检查本 Skill 自身的流程和记录工具。
- 单次业务缺陷先修使用方项目。只解释机制、只做项目体检或没有可核验证据时，按原任务交付并说明还需观察什么。
- 只读任务只给回执。明确授权后才写本地记录或修改 Skill；改项目门禁、公开仓库及发布仍遵循各自的授权范围。

复盘先分清谁能修复问题。检查选路证据、归因和改进效果用本技能；已决定制作或改写技能时由 `custom-skill-creator` 实施，再回到这里独立验证。只问业务任务时直接处理。

## 执行与验证

1. **判断改哪里。** 记录实际触发、被调用的 Skill 版本以及可观察结果。确认属于项目缺少能力、执行环境变化，还是按照 Skill 原有规则执行仍会漏检、误报或越界。只把可跨项目复用的经验带回技能库。
2. **冻结验收。** 用同一份 `criteria.md` 固定最小输入、项目基线、客户端、模型、工具及权限、预期产物和禁止副作用。保留一例原样失败，再挑近邻场景检查是否误触发。缺证时记未知；改变验收或关键环境时单独比较。

   排查漏选或误选时，分开记录点名调用与未点名自动选择。用无历史提示的新会话核对可见候选、实际加载和最终行为。点名成功只能验证该调用路径。

3. **回放候选。** 保存旧版指纹及结果。在隔离副本对同一场景分别运行旧版和候选，先证明旧行为按预期失败，再核对候选及近邻场景。只改造成问题的规则，由独立复核者核对输出与副作用。回滚使用已核对的上一版本。若改动本 Skill，冻结旧版验收规则与已有测试，从独立环境运行；新增断言保留旧版应失败的证据。
4. **在真实使用中复验。** 候选回放通过后，用同一候选版处理下一次可比真实任务。记录实际产物、必要的副作用和人工纠正。缺乏真实复验时保留待复验。后续真实失败须重开，判断回滚或继续迭代。单个案例只支持该案例的结论。

## 观察与查重

遇到漏选或返工时，先列出可见候选、触发方式、最小反例、影响和现场复验条件。无法观测时不要推测。获准登记后，用 `observe` 追加脱敏观察，用 `review --owner unknown` 查询待查事项，用 `review --state needs_followup` 追踪候选。同因线索可以跨项目检索，验收回执不可跨项目复用。见[选路反例、命令和备份恢复](references/observations.md)。

## 本地记录

使用 Python 3.11 或更高版本。将验收和回执文件放在使用方控制的隔离材料目录，在该目录执行。脚本变量填写已安装的 `evidence.py` 的绝对路径，两个版本目录使用同一个 Skill 名称。材料不写入已安装 Skill 目录，避免改变其内容指纹。按实际结果填写 `pass`、`fail` 或 `unknown`。后续任务尚未发生时，等到复验后再登记第四条。

```bash
cd "/path/to/local-case-materials"
evidence_cli="/path/to/installed/skill-evaluator/scripts/evidence.py"

python -B "$evidence_cli" record --skill-dir /path/to/old/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase observe --result fail --evidence observed.md
python -B "$evidence_cli" record --skill-dir /path/to/old/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase replay --result fail --evidence old-replay.md
python -B "$evidence_cli" record --skill-dir /path/to/new/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase replay --result pass --evidence replay.md
python -B "$evidence_cli" record --skill-dir /path/to/new/example-skill --project pilot-a --case missed-check --criteria criteria.md --phase followup --result pass --evidence confirmed.md
python -B "$evidence_cli" status
```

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

若历史基线的失败回放后来通过，所有依赖该次失败的候选都要重新验证，即使已切换基线。其他基线的候选不受影响。该回执只撤销原依据。要把同一版本作为当前基线的候选，另做一次独立回放并在真实任务复验。按登记顺序判定，不把迟到的旧回执当作新一轮的材料。

## 统计正常任务

若仅为精简指令，预先约定要降低的成本和必须保留的行为，用下面的正常任务对照检查。把常驻上下文和按需读取的开销分列在脱敏回执中。旧版行为正常时保留真实结果，不为进入缺陷复验流程将其标为失败。

仅在明确授权时，用 `task` 连续登记事先选定的正常任务，包括失败和未知。缺陷调查的 `record` 不计入分母。固定任务集合、环境、资源上限、评分规则和禁止副作用，写入同一份验收文件。在独立会话分别执行不加载目标技能、加载旧版、加载候选版三组，核实加载版本并盲评。每次独立重复用新任务代号，三组共用该代号，每组提供独立的脱敏回执。以下为示例，实际登记必须换成真实结果。

```bash
python -B "$evidence_cli" task --project pilot-a --task t1 --criteria trial.md --arm none --skill example-skill --result fail --evidence without.md
python -B "$evidence_cli" task --project pilot-a --task t1 --criteria trial.md --arm baseline --skill-dir /path/to/old/example-skill --result unknown --evidence old.md
python -B "$evidence_cli" task --project pilot-a --task t1 --criteria trial.md --arm candidate --skill-dir /path/to/new/example-skill --result pass --evidence new.md --corrections 0 --elapsed-ms 5800 --tokens 900 --tool-calls 2
python -B "$evidence_cli" stats --project pilot-a --skill example-skill
python -B "$evidence_cli" stats --project pilot-a --skill example-skill --criteria-hash "$trial_sha" --paired-only
```

同一技能、项目、验收指纹、任务代号与组别只计一次，原样重试返回原记录。库中只保存代号、指纹、结果、可选计数与登记时间。未测量的指标直接省略。每项 `count` 表示有数据的任务数，`sum` 表示总量，全部缺测时为 `null`。

先用 `stats` 检查各组 `total`、`pass`、`fail`、`unknown` 和三组齐全的 `paired`。`--paired-only` 仅统计三组齐全的任务，按旧版和候选版本组合分别对照，仍单列未知。原指标保留本组全部测量。比较三组用 `matched`，只比较旧版与候选用两组各自的 `matched_versions`。每项只统计同一批任务中参与比较的各组都实测的值。无交集时 `count` 为 0、`sum` 为 `null`，测得的 0 仍计入。报告通过数占总数的比例、未配对和未知样本、人工纠正与资源覆盖情况。回执登记不能证明三组环境一致或采样无偏，缺少可比证据时不推断整体收益。
