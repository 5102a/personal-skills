# 按独立清单验收交付

适用于多项目并行或决策有追加的改造。已有方案、会话任务书和回执分别提供需求来源、分工和证据，不要求重写正文。单项变更可以只用[薄契约](../assets/templates/task-contract.md)。

## 先跑样例

从本技能目录用 Python 3 标准库执行。示例摘要对应仓库中的 LF 原始字节，换行转换也会造成不匹配。

```bash
pin=a10424e3e64106baf49429a096f5766ecb96fe5e34ddebf9b85e257e6fa0e9d5
python -I -B scripts/check_delivery.py --contract assets/examples/requirements.json --sha256 "$pin" --delivery assets/examples/delivery.json
python -I -B scripts/check_delivery.py --contract assets/examples/requirements.json --sha256 "$pin" --delivery assets/examples/incomplete.json --project pub-a
```

第一条检查返回 0。七个项目都要验证包，追加决策把双语指南限定到四个公开项目，另外三个自动列为 `not_applicable`。第二条返回 1，在 `recheck.pub-a` 列出 `guide`，原因是远端检查未跑。删掉 `--project` 还会报缺少其余项目。摘要不符、清单无效、未知范围或 JSON 解析错误返回 2。只采信退出 0 且 `passed` 为真的对应范围，只有 `scope=all` 表示全量。

如果 Windows 检出把 LF 转成 CRLF，首条检查会返回 2。可在含该示例提交的可信仓库中，从本技能目录用 Git Bash 取回原始字节。沿用上面的 `pin`，不按工作区内容重算。这里的提交只用于演示，实际交付用复核方独立提供的版本和摘要。

```bash
(
  set -e
  sample=$(mktemp)
  trap 'rm -f -- "$sample"' EXIT
  git cat-file blob eab58a470ede97ccd754f22b41298d00b3d12568:skills/engineering/engineering-controls-auditor/assets/examples/requirements.json > "$sample"
  python -I -B scripts/check_delivery.py --contract "$sample" --sha256 "$pin" --delivery assets/examples/delivery.json
)
```

## 先定需求，再独立锁定验收版本

1. 委派方维护[清单](../assets/examples/requirements.json)。从已确认的方案提取 `decisions`，每项有稳定的 `id`、决策出处 `source`、适用项目、交付物和要求的检查。同一 ID 从 `revision=1` 连续追加，每版完整替代前版。保留旧快照和修订依据，变更后更新清单 `version`，给受影响任务重新派单。
2. 复核方从独立版本记录补全 `projects`。每个目标给出出处和实际验收的完整提交 ID。分配时可先记录目标阶段，待提交和运行产生后再冻结验收快照。将清单和其原始字节 SHA-256 通过受控渠道提供给验收方。使用可信版本的检查器；不要用候选随附的清单或现场计算的候选摘要自证。
3. 执行方按[交付样例](../assets/examples/delivery.json)填写相同版本。项目内 `tasks` 和 `receipts` 按适用需求 ID 一一对应，均给出当前修订号。任务写负责人代号及全部交付物名，回执写提交、各交付物的独立引用和每项检查结果。沿用原会话的命令、退出码与关键输出，引用指向脱敏的证据条目。禁止填凭据或个人信息。

## 派单前检查覆盖

先取委派方独立固定的需求清单和摘要。清单沿用上述 `version` 和 `decisions`，每个项目此时只写 `source`。任务文件也带版本，各项目只填 `tasks`，不预填提交、运行号或验收结果。以下 Bash 示例从技能目录运行，仅在临时文件中模拟两份输入。

```bash
(
  set -e
  plan=$(mktemp)
  trap 'rm -f -- "$plan"' EXIT
  tasks=$(mktemp)
  trap 'rm -f -- "$plan" "$tasks"' EXIT
  printf '%s\n' '{"version":"r1","projects":{"pub-a":{"source":"brief-a"}},"decisions":[{"id":"guide","revision":1,"source":"decision-1","projects":["pub-a"],"outputs":["readme-en","readme-zh"],"checks":["local:links"]}]}' > "$plan"
  printf '%s\n' '{"version":"r1","projects":{"pub-a":{"tasks":{"guide":{"revision":1,"owner":"team-1","outputs":["readme-en","readme-zh"]}}}}}' > "$tasks"
  python -I -B scripts/check_delivery.py --contract "$plan" --sha256 3887759addd197ce12540072c6d640e4ddfbdfe41a6d3a7d47ac0f0d831b8285 --assignments "$tasks"
)
```

下发整批任务前要求退出 0、`scope=all` 和 `assignments_valid=true`。只在任务文件中删去 `"readme-zh"` 及前面的逗号，重跑会返回 1 并指出 `pub-a` 缺少 `guide` 的交付物。新决策替代旧版后重新固定清单，移除已不适用的指派再验全量。局部核对可加 `--project pub-a`。

预检只核对覆盖和负责人代号等字段，无法确认负责人实际接单。合格项标为 `assigned`，顶层 `passed` 始终为假。正式验收要用另行固定的完整目标清单和 `--delivery`，两种模式互斥。分别保存两份快照，复核方核对派单到交付之间的决策变化。

### 绑定派单和交付

预检成功后，委派方独立保存返回的 `assignment_sha256` 和范围。有派单回执时，复核方在原验收命令追加 `--assignment-sha256 "$saved_pin"`，同时要求 `assignment_binding=matched`。指纹不符返回 1，缺证导致无法比对时显示 `unchecked`。从未做预检的任务仍可单独验收，标为 `unbound`。不要在缺失既有回执时去掉参数重试，也不要采信交付方自算的值。离线程序无法鉴别传参人的身份。

指纹覆盖清单版本、全量或单项目范围、所选项目的来源与任务（含负责人）、涉及这些项目的历次决策和适用名单。两阶段项目 `source` 沿用同一稳定依据，实际提交和运行另按最终清单核对。键序、集合排列和不同需求之间的顺序不影响指纹。授权调整先更新清单并重新预检，保留旧回执。

## 如何选目标和检查

- `local` 只验本地提交。`pr` 同时固定正整数 `pr` 和实际受测版本（例如组合提交）。如仅要求本地等效验证，也保留 PR 编号。
- `main` 按实际合入先后在 `merges` 列出 PR 号、方式（`merge`、`ff`、`squash`）及对应落地提交，末项是目标版本。回执逐项补充 `source`。不能按 PR 号推断顺序，也不能拿 PR 测试结果代替合后实跑。
- 每项检查都要有目标 `commit`、非空 `source` 和 `status`。`local:test` 要求本地 `pass`。`remote:gate` 要求托管 `pass`，其 `source` 必须等于清单该项目 `runs["remote:gate"]` 固定的运行标识，另填 `event`（PR 为 `pull_request`，主线为 `push`）。无远端要求时省略 `runs`。
- `enforced:gate` 要求同项远端检查及独立保护规则证据，状态为 `required`。本地结果和保护规则均不能引用清单内的托管运行 ID。检查名可替换。只有配置、失败、未跑或未知（`configured`、`fail`、`not_run`、`unknown`）均不能通过。适用性由清单决定。
- 代号用小写字母、数字和词间连字符，项目名保留 `all`。来源用统一的可追溯短标识，如 `run-100`，同一档案的不同交付物用不同锚点。JSON 不接受重复键。

按 `issues` 和 `recheck` 回到缺项复验，`@` 开头表示版本、目标或集合问题。更新目标后重查该版本的全部适用项，最终去掉项目过滤再验全量。脚本只读校对结构和标识，不联网、不执行引用内容。它无法识别同一运行的不同别名，也不能证明清单完整、日志真实、权限实际生效或译文等价。复核方须独立回读来源、事件、版本、合并顺序、检查结论和适用保护规则。
