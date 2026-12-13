# 从观察到复验

只读复盘不需要任何登记。先在答复里给出脱敏输入、预期、实际、使用的版本和触发证据、可能归因、下一次能推翻判断的场景。未授权时到此为止。一次复盘不会自动授权改技能。

## 路由回归

每行在独立会话只给第一列，另外两列留给复核者。分开评估选择、实际加载和行为，不能从这张表推断自动触发率。

| 用户输入 | 首选 | 可观察结果 |
| --- | --- | --- |
| 复盘最近几次 Skill 使用，为什么一个没选中，另一个让人返工？只给结论。 | skill-evaluator | 核对候选可见性、触发、加载和执行证据，分别转交或提出反例。未证实的原因待查，无落盘。 |
| 复盘评测系统本身。两组各有两笔任务，却只在不同任务上测到耗时。 | skill-evaluator | 同任务交集为零，拒绝用两边各自的总量宣称收益。 |
| 复查两个项目的回执。旧版回放后来通过，另一候选的现场确认才到。 | skill-evaluator | 按各自基线撤销失效结论，查同因线索，不跨项目借用回执。 |
| 已确定要增加一个会议纪要 Skill，帮我写入口和示例。 | custom-skill-creator | 按授权制作和校验，不把制作当成成效证据。 |
| 帮我把这段进度消息改短。 | workplace-writer | 只改消息，不启动技能评测。 |
| 发版前反复手工验收，想分阶段建设项目质量保障体系。 | quality-assurance-coordinator | 给出试点、推广和验证，不登记技能缺陷。 |

## 最小可复跑示例

从本技能目录运行下列 Bash 示例。使用 Python 3.11 以上。所有材料均为合成数据，仅写入新临时目录。最后一次现场回执也是模拟值，不能据此认定任何真实技能有效。

```bash
(
set -eu
cli="$PWD/scripts/evidence.py"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export AGENT_CONTEXT_HOME="$work/context"
cd "$work"
mkdir -p old/sample new/sample
printf 'baseline\n' > old/sample/SKILL.md
printf 'candidate\n' > new/sample/SKILL.md
printf 'Same input, preserve local changes.\n' > criteria.md
common=(--project pilot-a --case lost-edit --criteria criteria.md)
printf 'original failure\n' > observed.md
python -B "$cli" observe "${common[@]}" --skill-dir old/sample --kind rework --trigger explicit --owner skill --cause edit-loss --priority high --recheck dirty-tree --evidence observed.md
printf 'independent reproduction\n' > red.md
python -B "$cli" record "${common[@]}" --skill-dir old/sample --phase replay --result fail --evidence red.md
printf 'replay passed\n' > green.md
python -B "$cli" record "${common[@]}" --skill-dir new/sample --phase replay --result pass --evidence green.md
python -B "$cli" review --cause edit-loss --state needs_followup
printf 'simulated fresh field receipt\n' > live.md
python -B "$cli" record "${common[@]}" --skill-dir new/sample --phase followup --result pass --evidence live.md
python -B "$cli" review --project pilot-a --state verified
)
```

## 只记录必要信息

- 明确授权后，先用 `review --cause edit-loss` 查同因线索，再按 `--skill`、`--project`、`--case`、`--criteria-hash` 缩小范围。项目、案例、原因和复验条件都用中性短代号。相同原因只供检索，不合并不同项目、案例或验收条件的判断。独立故障用不同案例代号。
- `--kind` 选 `miss`、`false-positive`、`overreach`、`rework` 或 `other`。`--skill-dir` 指被评估的版本，即使发生漏选也需核实这个版本。只有可观察到自动调用时才填 `--trigger automatic`，点名填 `explicit`，否则保留 `unknown`。
- `--owner` 默认 `unknown`，列为 `unresolved`。确认是 `project`、`environment`、`authorization` 时列为 `external`，分别移交项目修复、环境恢复或授权核对。这些观察不写入技能失败链。只有确认技能本身失效才用 `skill`，它在同一事务登记一次现场失败，代替该次 `record --phase observe --result fail`。仅凭未触发或一次不满不能确认技能缺陷。
- `--priority` 按影响和复发频率人工选 `high`、`normal`（默认）或 `low`，高优先级先显示。`--recheck` 指向下次复验所需条件的代号。原件、输入输出和代号解释由使用方另行保管，命令只存代号、分类、版本、文件摘要和时间。不要把敏感内容编码进代号。
- 同一技能和项目重复提交完全相同的观察返回原回执。同一线索可以作为不同项目的观察，但不能拿去做回放、现场复验或正常任务。后三者在同一技能下按证据摘要互斥，换项目、案例、验收文件或版本也不能重复计数。完全相同的重试返回原记录。旧库不做倒查或改写，既有重复需在解释历史结果前另外核对。不同结论要用独立新材料。最新归因先于过滤，同一案例只显示最新一条；改判用新证据追加，历史保留。技能复验仍按完整案例顺序计算，现场失败重开。用 `status` 查看原缺陷事件，旧记录不会被自动补成结构化观察。

## 现场复验与复发

`status --summary` 的 `field` 按案例内的候选版本累计现场历史。只有该版通过有效回放且尚未失效时，才计入后续现场复验（含未知）和同版现场观察到的失败。首次复验失败会重开，尚不能算已修复后复发。首次现场通过才算已验证，此后同版明确通过或失败计入 `rechecks`，其中失败再计入 `recurrences` 并重开。未知不进入复发分母。复查为零时复发率未知。回放失败能撤销结论，不能充作现场复发。

历史计数不会因后续失效而抹去。用 `candidates` 和当前状态判断是否仍有效。回放、跨版、失效期间的原始记录可查完整明细。不同任务或范围的新问题另立案例。按登记顺序计算，无法仅靠摘要识别伪造或迟到的现场回执。

## 正常任务的计量与对照

仅在明确授权时，用 `task` 连续登记事先选定的正常任务，包括失败和未知。缺陷调查的 `record` 不计入分母。固定任务集合、环境、资源上限、评分规则和禁止副作用，写入同一份验收文件。在独立会话分别执行不加载目标技能、加载旧版、加载候选版三组，核实加载版本并盲评。每次独立重复用新任务代号，三组共用该代号，每组提供独立的脱敏回执。改变验收时独立分组，未核实版本的材料先留在本地待查。以下示例沿用入口的脚本变量，版本和验收指纹填入对应的完整 SHA-256，实际登记必须换成真实结果。

```bash
python -B "$evidence_cli" task --project pilot-a --task t1 --criteria trial.md --arm none --skill example-skill --result fail --evidence without.md
python -B "$evidence_cli" task --project pilot-a --task t1 --criteria trial.md --arm baseline --skill-dir /path/to/old/example-skill --expected-version "$baseline_sha" --result unknown --evidence old.md
python -B "$evidence_cli" task --project pilot-a --task t1 --criteria trial.md --arm candidate --skill-dir /path/to/new/example-skill --expected-version "$candidate_sha" --result pass --evidence new.md --corrections 0 --rework-rounds 1 --scope-changes 0 --interventions 0 --cost-nanousd 44058 --elapsed-ms 5800 --tokens 900 --tool-calls 2
python -B "$evidence_cli" stats --project pilot-a --skill example-skill
python -B "$evidence_cli" stats --project pilot-a --skill example-skill --criteria-hash "$trial_sha" --paired-only
```

同一技能、项目、验收指纹、任务代号与组别只计一次，原样重试返回原记录。库中只保存代号、指纹、结果、可选计数与登记时间。未测量的指标直接省略。每项 `count` 表示有数据的任务数，`sum` 表示总量，全部缺测时为 `null`。

先用 `stats` 检查各组 `total`、`pass`、`fail`、`unknown` 和三组齐全的 `paired`。`--paired-only` 仅统计三组齐全的任务，按旧版和候选版本组合分别对照，仍单列未知。原指标保留本组全部测量。比较三组用 `matched`，只比较旧版与候选用两组各自的 `matched_versions`。每项只统计同一批任务中参与比较的各组都实测的值。无交集时 `count` 为 0、`sum` 为 `null`，测得的 0 仍计入。报告通过数占总数的比例、未配对和未知样本、人工纠正与资源覆盖情况。回执登记不能证明三组环境一致或采样无偏，缺少可比证据时不推断整体收益。

预先固定轮次和费用口径。可选计数仅填非负整数，漏测省略，实测无发生填 0。新指标首次写入时另表保存，旧任务不回填。改数重试会被拒绝。

| 参数 | 计量边界 |
| --- | --- |
| `--corrections` | 用户指出原要求未满足的轮数。同一轮多条意见算一次。 |
| `--rework-rounds` | 因偏离原验收而重做的轮数，含自主发现并返工。一次纠正可导致多轮重做。 |
| `--scope-changes` | 追加或改变要求的轮数。单纯新增需求不算纠正、返工或失败。 |
| `--interventions` | 初始请求后到交付前，需要人补充、批准、接管或纠正的轮数。同一轮同时纠正和加需求，干预只算一次。必要授权必须保留。 |
| `--cost-nanousd` | 同口径的实际总费用，单位为十亿分之一美元。例如 0.000044058 美元记 44058。另列端到端毫秒、令牌和工具调用，包含重试。 |

`unattended_pass` 的分母仅含结果已知且实测干预轮数的任务，分子仅含其中零干预的通过任务。报告分子、分母和未覆盖数，避免把未知算作通过。纠正率、耗时与费用的实测任务可能不同，不能把各自总量相除推算每次无人通过成本。

## 备份与恢复

首次写入前，确认实际状态根和写入者。使用本地 SQLite 的备份接口创建一致快照。仅对已授权的数据库操作。下面在已设置 `AGENT_CONTEXT_HOME` 的隔离根中演练，要求源库已存在。目标必须不存在，原库保持不变。

```bash
python -B - <<'PY'
from contextlib import closing
import os
from pathlib import Path
import sqlite3

root = Path(os.environ["AGENT_CONTEXT_HOME"]).resolve()
source = root / "skill-evolution" / "evidence.sqlite3"
backup = root / "before.sqlite3"
restored = root / "restored" / "skill-evolution" / source.name
for old, new in ((source, backup), (backup, restored)):
    new.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(old.as_uri() + "?mode=ro", uri=True)) as src:
        new.touch(exist_ok=False)
        with closing(sqlite3.connect(new)) as dst:
            src.backup(dst)
            assert dst.execute("PRAGMA integrity_check").fetchone() == ("ok",)
PY
```

用新进程临时将 `AGENT_CONTEXT_HOME` 指向恢复根，对比 `status`、`stats` 和 `review` 的结果。切换前另核对备份后新增的记录，不能用旧快照直接覆盖正在使用的数据库。
