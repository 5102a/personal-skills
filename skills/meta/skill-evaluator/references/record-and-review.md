# 本地记录、状态机与基线失效细则

配合 `SKILL.md` 使用。选路反例、`observe`、`review` 与正常任务 `task`/`stats` 命令见 `observations.md`。

## 本地记录说明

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

## 按案例复查与状态迁移

默认 `status` 保留全部明细。先缩小到相关案例，按需用登记输出中的验收和版本 SHA-256 继续筛选：

```bash
python -B "$evidence_cli" status --skill example-skill --project pilot-a --case missed-check --summary
python -B "$evidence_cli" status --criteria-hash "$criteria_sha" --version "$candidate_sha"
```

- `--summary` 省略逐条回执。`--version` 选择包含该版本的完整案例，保留旧版和其他候选的证据。
- 顶层 `baseline`、`candidate` 和 `state` 描述当前处理进度。多个候选交错复验时，按 `candidates[版本指纹]` 查各自的旧版和状态，避免用另一候选的结果替代。
- `observed` 表示已有观察，`needs_change` 表示仍需处理问题。现场失败重开，失败版成为新基线。同一基线重开后，原有通过记录仅作历史证据。候选必须等该基线回放失败后重新回放，再取得新的现场复验。
- `needs_followup` 表示候选已通过回放。用原候选和新现场回执登记通过后才记为 `verified`。未知结果不推动状态，回放退化后需重新验证。仍须核对原件，推广到其他项目时分别登记。
- 用 `field[版本指纹]` 查看 [现场复验与复发口径](observations.md#现场复验与复发)。没有合格现场回执时该版本没有统计项。
- 若历史基线的失败回放后来通过，所有依赖该次失败的候选都要重新验证，即使已切换基线。其他基线的候选不受影响。该回执只撤销原依据。要把同一版本作为当前基线的候选，另做一次独立回放并在真实任务复验。按登记顺序判定，不把迟到的旧回执当作新一轮的材料。
