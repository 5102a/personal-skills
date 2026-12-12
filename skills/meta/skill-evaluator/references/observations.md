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
