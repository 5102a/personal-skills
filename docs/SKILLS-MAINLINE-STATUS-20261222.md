# Personal Skills 主线 OKR 阶段执行状态

版本 1.1 · 2026 年 12 月 22 日 · SKILLS-MAINLINE-STATUS-20261222（小幅修订：按复核报告更正数字口径与披露）

本页记录整合分支 `chore/okr-mainline-integration` 在 2026-12-22 阶段收尾时的执行状态，**不是完成声明**。仓库内未创建 `OKR-GOAL-COMPLETE.md`，不沿用上一轮完成结论。完成判定以 [`docs/SKILLS-MAINLINE-20261220.md`](SKILLS-MAINLINE-20261220.md) 为准：每个适用验收项须有实际结果和可复核证据，原有量化门槛须同口径实测达到要求；未达标、无法判断、缺少独立复核、以模拟代替真机的项目不计通过。本页只引用仓库内路径、提交语义与测量数值。

## 状态口径

| 状态 | 含义 |
| --- | --- |
| 离线切片完成并异模型复核通过 | 离线实现、合成样例、测试与文档已入本地整合分支，并完成异模型独立只读复核；不代表真实客户端、真实设备或现场收益已生效。 |
| 部分满足/未闭环 | 已有本地实测或本地台账证据，但仍有未达标子项、长期跟踪项或真实端缺口。 |
| 未达标 | 原有量化门槛在同口径实测下未达到要求。 |
| pending_user | 需要用户授权、真实环境或仓库外责任方执行，本阶段未代签、未跨仓库改动。 |

## 16 条关键结果汇总

| KR 编号与名称 | 优先级 | 关联验收项 | 本阶段状态 | 证据/实测 | 未达标或未闭环项 | 下一步 |
| --- | --- | --- | --- | --- | --- | --- |
| KR1.1 通用经验自动准入与项目分流 | P1 | SRC-01..04、ADMIT-01 | 离线切片完成并异模型复核通过 | `scripts/skills_learn.py`、`tests/test_skills_learn.py`、`docs/skills-learn.md`；`tests/fixtures/skills_learn/` 合成样例；异模型复核最终轮 PASS（0 Blocker/0 Major/0 Minor）。 | 真实会话采集、真实客户端加载与转化率观察未闭环；真实端量化门槛未声称达标。 | 另立真实端采集与转化率跟踪切片。 |
| KR1.2 让合适的 Agent 选对技能 | P1 | LOOP-01 | 离线切片完成并异模型复核通过 | `scripts/skills_routing.py`、`tests/test_skills_routing.py`、`docs/skills-routing.md`；固定题包快照、盲评记录与遗漏分类；异模型复核最终轮 PASS。 | 真实任务盲测集、现场命中率与误触发率未验证。 | 另立真实盲测集与现场抽测。 |
| KR1.3 查重与跨项目复用 | P1 | ADMIT-02 | 离线切片完成并异模型复核通过 | `scripts/skills_dedup.py`、`tests/test_skills_dedup.py`、`docs/skills-dedup.md`；`tests/fixtures/skills_dedup/` 合成样例；异模型复核最终轮 PASS。 | 真实候选流、重复率统计、旧例复发与真实复用人次未闭环；精确签名不等同语义查重。 | 接入真实候选清单与复用台账。 |
| KR1.4 技能持续优化与退役 | P2 | ADMIT-03、LOOP-02..04 | 离线切片完成并异模型复核通过 | `scripts/skills_lifecycle.py`、`tests/test_skills_lifecycle.py`、`docs/skills-lifecycle.md`；回归拦截、隔离对比、离线回放、复发暂停与恢复；异模型复核最终轮 PASS。 | LOOP-03 离线回放仅记录为待现场复验，未计闭环；真实跨设备与新会话复验、旧量化门槛尚未证明达标。 | 真实现场复验与生命周期运行数据接入。 |
| KR1.5 单一来源与按角色接入 | P0 | LINK-01..04 | 离线切片完成并异模型复核通过 | `scripts/skills_cli.py`、`tests/test_skills_cli.py`、`docs/connect-sync.md`；预览/接入、全局/角色/项目隔离、单一来源与同步状态；异模型复核 PASS_WITH_NOTES（0 Blocker/0 Major）。 | 真实客户端加载与运行时生效未观测；复核保留 1 项 Minor（兼容用例仍有多数复制内置 Skill）。 | 真实客户端接入核验与 P2 完整验收。 |
| KR1.6 跨设备生效与旧副本迁移 | P0 | SYNC-01..04 | 离线切片完成并异模型复核通过 | 同 KR1.5：`scripts/skills_cli.py`、`tests/test_skills_cli.py`、`docs/connect-sync.md`；离线同步、冲突、旧副本清理与退役替换；异模型复核 PASS_WITH_NOTES。 | 真实跨设备同步、真实旧副本迁移与客户端重载未闭环。 | 真实跨设备生效与 P2 复验。 |
| KR1.7 跨设备 Trace 与效果度量 | P1 | TRACE-01..05 | 离线切片完成并异模型复核通过 | `scripts/skills_trace.py`、`tests/test_skills_trace.py`、`tests/fixtures/skills_trace/example.jsonl`、`docs/skills-trace.md`；跨端去重、时间线、分类与七项指标复算；异模型复核最终轮 PASS。 | TRACE-04/05 与真实客户端/跨设备采集未闭环；远端 Linux CI 未运行。 | 真实采集对接与收益对比数据。 |
| KR1.8 项目自带的 CLI 独立运行 | P0 | CLI-01..03 | 离线切片完成并异模型复核通过 | 同 KR1.5：`scripts/skills_cli.py`、`tests/test_skills_cli.py`、`docs/connect-sync.md`；P0 接入、同步与状态最小路径；异模型复核 PASS_WITH_NOTES。 | P2 跨端全流程验收未闭环；真实客户端与跨设备未验证。 | 补齐 P2 全流程与真实端验收。 |
| KR2.1 验证耗时与慢路径 | 贯穿 | CLI-02、LOOP-02 | 部分满足/未闭环 | 本地实测：gate P95 47.887s→实现 22.783s（P50 21.581s）/复核 28.731s；≤33.5s 且降幅 ≥30% 达标；三慢套件 P50/P95 分别下降 38.1%/38.4%、58.0%/62.4%、74.0%/77.7%；13/13 套件、287 项测试、23 个 CLI 烟测不减少；断言 1009→1013；异模型复核 PASS_WITH_NOTES（0 Blocker/0 Major，7 Minor）。 | 长期跟踪未闭环；7 项 Minor 残余（死代码、边界、容差等）。 | 持续跟踪并收口 7 项 Minor。 |
| KR2.2 按需加载和上下文开销 | 贯穿 | LINK-04、TRACE-04 | 部分满足/未闭环 | `scripts/skills_token_budget.py`、`tests/test_skills_token_budget.py`、`docs/skills-token-budget.md`；`--check` rc=0：主口径 `o200k_base` 常驻 description 690≤718 通过（余量 28）；`SKILL.md` 23,274/29,078；references 79,440/100,486；全部文档 102,714/129,564；静态按需 102,593/129,444；全目录 456,454/504,606；单 Skill 最大 14,670/18,705；`output-format.md` 121/120 未引用；切片异模型复核 PASS_WITH_NOTES（0 Blocker/0 Major，5 Minor）。 | 附注口径 `cl100k_base` 894 超出 176（仅附注，不改阈值）；真实任务加载率与单任务注入量 n=0；5 项 Minor 待加固（链接逃逸守卫、二进制中止、2 个存活变异、缓存读取竞态等）。 | 真实客户端加载观测与 Minor 加固。 |
| KR2.3 CLI 启动与资源效率 | 贯穿 | CLI-01、CLI-03 | 部分满足/未闭环（复合 CLI 绝对门槛未达标） | 本地实测：复合只读 CLI P95 2.738s→复核 0.862s（-68.5%）/实现 1.516s（-44.6%，满足 ≥25% 备选口径）；`install.sh --list/--dry-run` P95 全部 ≤0.25s（≤0.5s 达标）；gate/install/meta_gate 治理改动与慢套件优化分别复核通过。 | 复合只读 CLI 绝对 ≤1.0s 未稳定达标；跨 OS 性能对比未闭环。 | 继续压缩复合 CLI 并补跨 OS 实测。 |
| KR2.4 持续集成效率 | 贯穿 | LOOP-02、CLI-02 | 未达标 | 只读 CI 基线：Gate 44/44=100%；重跑 0%；run P95 90.85s（旧 91.55s，-0.8%）；缓存命中 92.3% PASS；pip P50 -9.5% 且净变慢 +0.75s；单 PR run→CI Complete 绿 P50 71s/P95 90.7s。 | 全流程 P95 降幅 -25% 未达标；依赖安装降幅 -30% 未达标；月度台账与仓库内只读 CI 导出脚本未建立（当前仅单次快照）；整合分支此前未推送，无 CI 数据，无法判定。 | 合入后建立月度台账并按 ≥30 次变更复算。 |
| KR3.1 Agent 端到端交付 | 贯穿 | CLI-02、LOOP-03 | 部分满足/未闭环 | 本地台账：异模型独立复核覆盖 8/8（24 轮，含整合；PASS 6/PASS_WITH_NOTES 2，0 Blocker/0 Major）；首轮门禁通过率原 7 切片 6/7=85.7%（含整合 7/8=87.5%；不含分支名项 7/7）；平均返工原 7 切片 2.14 轮（含整合 2.13 轮）；KR1.4 样例链已记录。 | 真实端与 LOOP-03 未闭环；发布/回滚未执行；CI Complete 未取得。 | 发布/回滚演练与 CI 闭环后复算。 |
| KR3.2 跨平台与安装可靠性 | 贯穿 | LINK-03、SYNC-03 | 部分满足/未闭环 | 本地 Windows 修复与回归完成：`.gitattributes` 固定 `docs/skill-evals.md` 为 LF、`scripts/skills_routing.py` 归一 CRLF 哈希、`scripts/skills_cli.py` 剥离 Windows `\\?\` 前缀；文档与测试计数同步（routing 30 用例、cli 20 用例）；增量复核 PASS（0 Blocker/0 Major/0 Minor）；本地门禁与 `meta_gate` 通过。 | 仅 Windows/Python 3.12 实测；Linux CI 未运行；`test_install.sh` 仅在 Windows Git Bash 隔离副本通过（rc=0，约 31.77s/48.9s），未在 Linux/原生环境验证；`skills/**/tests` 下 shell 测试未在本阶段运行；`skill_eval` 非 Git CRLF 分歧、Volume GUID 边缘未覆盖。 | 补 Linux CI 与跨平台安装测试。 |
| KR3.3 独立评审与回归阻断 | 贯穿 | SRC-04、ADMIT-03、LOOP-02 | 部分满足/未闭环 | 本地台账：L1–L3 有本地证据（L2 部分满足，L4 人工复核）；`scripts/meta_gate.py` 本地通过；复核累计拦下 Blocker 5、Major 12。 | CI Complete、双人独立复核（当前为异模型单复核加同会话多轮）、盲测/隐藏集/轮换复核、发布后逃逸数据未闭环。 | 建立双人复核、盲测集与逃逸统计。 |
| KR3.4 分发一致性与回退 | 贯穿 | LINK-04、SYNC-01..04 | 离线切片完成并异模型复核通过；真实执行 pending_user | `docs/skills-distribution-alignment.md`、`scripts/rollback_drill.py`、`tests/test_rollback_drill.py`（6 项测试）、`docs/install.md`；合成临时目录 copy/auto 演练 22/22 步完成；异模型复核 PASS_WITH_NOTES（0 Blocker/0 Major，3 Minor）并经增量确认 PASS；只读盘点本仓 aligned 1/7、下游 0/6（5 个 changed、1 个 missing_contract）。 | 真实安装/发布/回滚未执行；6 个下游尚未重 pin。 | 各项目总管重 pin；用户授权后做真实发布与回滚。 |

## 27 项产品验收覆盖汇总

下表逐项列出离线合成证据与真实端状态。所有“离线合成通过”均不等于真实客户端、真实跨设备或现场收益已验收；缺少真实端证据的项目按主线文档不计通过。

| 验收项 | 关联 KR | 离线合成状态 | 真实端状态 | 复核入口 |
| --- | --- | --- | --- | --- |
| SRC-01 覆盖多种来源 | KR1.1 | 离线合成通过（异模型复核通过） | 未验证 | `scripts/skills_learn.py`、`tests/test_skills_learn.py`、`docs/skills-learn.md` |
| SRC-02 判定通用或项目专用 | KR1.1 | 离线合成通过（异模型复核通过） | 未验证 | 同上 |
| SRC-03 拒绝无效沉淀 | KR1.1 | 离线合成通过（异模型复核通过） | 未验证 | 同上 |
| SRC-04 保护来源与隐私 | KR1.1、KR3.3 | 离线合成通过（异模型复核通过） | 未验证 | 同上；`scripts/skills_dedup.py`、`scripts/skills_lifecycle.py`、`scripts/meta_gate.py` |
| ADMIT-01 验证是否值得入库 | KR1.1 | 离线合成通过（异模型复核通过） | 未验证 | `scripts/skills_learn.py`、`tests/test_skills_learn.py`、`docs/skills-learn.md` |
| ADMIT-02 优先更新已有技能 | KR1.3 | 离线合成通过（异模型复核通过） | 未验证 | `scripts/skills_dedup.py`、`tests/test_skills_dedup.py`、`docs/skills-dedup.md` |
| ADMIT-03 拒绝带来回归的候选 | KR1.4、KR3.3 | 离线合成通过（异模型复核通过） | 未验证 | `scripts/skills_lifecycle.py`、`tests/test_skills_lifecycle.py`、`docs/skills-lifecycle.md`、`scripts/meta_gate.py` |
| LINK-01 发现并预览接入范围 | KR1.5 | 离线合成通过（异模型复核 PASS_WITH_NOTES） | 未验证 | `scripts/skills_cli.py`、`tests/test_skills_cli.py`、`docs/connect-sync.md` |
| LINK-02 全局与专用分发 | KR1.5 | 离线合成通过（异模型复核 PASS_WITH_NOTES） | 未验证 | 同上 |
| LINK-03 同机只维护项目原件 | KR1.5、KR3.2 | 离线合成通过（异模型复核 PASS_WITH_NOTES；Windows 回归完成） | 未验证 | 同上；`tests/test_skills_routing.py`、`.gitattributes` |
| LINK-04 核对运行时生效 | KR1.5、KR2.2、KR3.4 | 仅有静态口径与合成演练；运行时加载未观察 | 未验证；pending_user | `docs/connect-sync.md`、`docs/skills-token-budget.md`、`docs/skills-distribution-alignment.md`、`scripts/rollback_drill.py` |
| SYNC-01 跨设备追上当前版本 | KR1.6、KR3.4 | 离线合成通过（异模型复核 PASS_WITH_NOTES）；合成回滚演练 22/22 | 真实跨设备未验证 | `scripts/skills_cli.py`、`tests/test_skills_cli.py`、`docs/connect-sync.md`、`scripts/rollback_drill.py` |
| SYNC-02 识别和清理旧副本 | KR1.6、KR3.4 | 离线合成通过（异模型复核 PASS_WITH_NOTES） | 未验证 | 同上 |
| SYNC-03 更新失败与恢复 | KR1.6、KR3.2、KR3.4 | 离线合成通过（异模型复核 PASS_WITH_NOTES）；Windows CRLF/路径修复与回归完成 | 未验证；Linux 未运行 | 同上；`tests/test_skills_routing.py`、`tests/test_skills_cli.py` |
| SYNC-04 退出分发和退役 | KR1.6、KR3.4 | 离线合成通过（异模型复核 PASS_WITH_NOTES） | 未验证 | `scripts/skills_cli.py`、`tests/test_skills_cli.py`、`docs/connect-sync.md`、`scripts/rollback_drill.py` |
| TRACE-01 还原一次完整使用 | KR1.7 | 离线合成通过（异模型复核通过） | 未验证 | `scripts/skills_trace.py`、`tests/test_skills_trace.py`、`tests/fixtures/skills_trace/example.jsonl`、`docs/skills-trace.md` |
| TRACE-02 跨端去重与断网补报 | KR1.7 | 离线合成通过（异模型复核通过） | 未验证 | 同上 |
| TRACE-03 统计覆盖率和误用率 | KR1.7 | 离线合成通过（异模型复核通过） | 未验证 | 同上 |
| TRACE-04 度量收益与代价 | KR1.7、KR2.2 | 未闭环；仅有静态估算口径 | 未验证；n=0 | `docs/skills-trace.md`、`docs/skills-token-budget.md` |
| TRACE-05 观测可控且不影响工作 | KR1.7 | 未闭环 | 未验证 | `docs/skills-trace.md`、`scripts/skills_trace.py` |
| LOOP-01 定位遗漏的环节 | KR1.2 | 离线合成通过（异模型复核通过） | 未验证（真实盲测未跑） | `scripts/skills_routing.py`、`tests/test_skills_routing.py`、`docs/skills-routing.md` |
| LOOP-02 隔离对比并回归 | KR1.4、KR2.1、KR2.4、KR3.3 | 离线合成通过（异模型复核通过）；本地门禁耗时达标 | 未验证；CI 未闭环 | `scripts/skills_lifecycle.py`、`docs/skills-lifecycle.md`、`docs/SKILLS-MAINLINE-20261220.md` |
| LOOP-03 把改进同步到真实使用端 | KR1.4、KR3.1 | 离线回放仅记待现场复验，未计闭环 | 未验证；发布/回滚未执行 | `scripts/skills_lifecycle.py`、`docs/skills-lifecycle.md`、`docs/skills-distribution-alignment.md` |
| LOOP-04 发现复发并纠正 | KR1.4 | 离线合成通过（异模型复核通过） | 未验证 | `scripts/skills_lifecycle.py`、`tests/test_skills_lifecycle.py`、`docs/skills-lifecycle.md` |
| CLI-01 干净环境可接入 | KR1.8、KR2.3 | 离线合成通过（异模型复核通过）；安装预览耗时达标 | 仅 Windows/Python 3.12；第二套干净环境未验证 | `scripts/skills_cli.py`、`scripts/install.sh`、`docs/connect-sync.md`、`docs/install.md` |
| CLI-02 一条任务跑完跨端闭环 | KR1.8、KR2.1、KR2.4、KR3.1 | 仅 P0 接入/同步/状态最小路径与本地耗时证据 | 跨端全流程未闭环 | `docs/connect-sync.md`、`docs/skills-trace.md`、`docs/SKILLS-MAINLINE-20261220.md` |
| CLI-03 人和 Agent 都能读懂状态 | KR1.8、KR2.3 | 离线合成通过（异模型复核 PASS_WITH_NOTES）；状态输出与耗时达标 | 真实端未验证 | `scripts/skills_cli.py`、`tests/test_skills_cli.py`、`docs/connect-sync.md` |

## 未达标与未验证项

- **KR2.2 附注口径超限**：`cl100k_base` 常驻 description 为 894，较 718 高 176。该值仅作附注风险读数，不参与 `--check` 判定，不与主口径 `o200k_base`（690≤718 通过）混用，本阶段未修改阈值。
- **KR2.3 复合 CLI 绝对门槛未稳定达标**：复合只读 CLI P95 复核 0.862s、实现 1.516s，均未稳定满足绝对 ≤1.0s；相对降幅已满足 ≥25% 备选口径。`install.sh --list/--dry-run` 达标。
- **KR2.4 提速未达标且整合后未复算**：全流程 run P95 仅下降 0.8%（90.85s 对 91.55s），未达 -25%；pip P50 下降 9.5%，未达 -30% 且净变慢 +0.75s；仅缓存命中 92.3% 通过。月度台账与仓库内只读 CI 导出脚本未建立（当前仅单次快照）。整合分支此前未推送，无 CI 数据，需合入后以 ≥30 次变更后运行复算。
- **KR2.2 真实加载未闭环**：真实任务按需加载率与单任务注入量观测均为 n=0；静态估算不等于客户端真实注入量。token 脚本切片另有 5 项 Minor 待加固。
- **KR2.1 长期跟踪与 Minor 残余**：中期本地实测达标，但长期跟踪未闭环；复核保留 7 项 Minor（死代码、边界、容差等）。
- **KR3.2 平台覆盖不足**：仅 Windows/Python 3.12 实测；Linux CI 未运行；`test_install.sh` 仅在 Windows Git Bash 隔离副本通过（rc=0，约 31.77s/48.9s），未在 Linux/原生环境验证；`skills/**/tests` 下 shell 测试未在本阶段运行；`skill_eval` 非 Git CRLF 分歧与 Volume GUID 边缘未覆盖。
- **KR1.x 真实端未闭环**：KR1.1 真实会话转化率、KR1.2 真实任务盲测与命中率、KR1.3 真实复发与复用收益、KR1.4、KR1.5、KR1.6、KR1.8 的真实客户端加载与真实跨设备生效、KR1.7 的 TRACE-04/05 与真实采集均未验证；离线合成结果不计为真实端通过。
- **KR3.1/KR3.3 未闭环**：缺少发布/回滚执行、CI Complete、双人独立复核、盲测/隐藏集/轮换复核与发布后逃逸数据；KR3.4 的真实安装/发布/回滚与下游重 pin 也未完成。
- **KR3.4 下游对齐**：2026-12-21 只读盘点显示下游 0/6 aligned（5 个 changed、1 个 missing_contract）；仅本仓对齐。

## pending_user（未代签）

- **真实安装、卸载与回滚演练**：`docs/install.md`、`docs/skills-distribution-alignment.md` 与 `scripts/rollback_drill.py` 只覆盖合成临时目录；真实用户客户端目录的安装、卸载和回滚需用户授权后执行。
- **真实客户端加载观测**：LINK-04、TRACE-04 与 KR2.2 真实注入量需要真实客户端加载回执、新会话重载观测与跨设备样本，本阶段未采集。
- **正式发布与回滚演练**：版本 pin、发布制品与正式回滚路径尚未在真实发布环境执行。
- **6 个下游重 pin**：下游为 AD、AAP、Spatial、HQ、ACP、AVS；重 pin 由各项目总管在各自仓库执行，AVS 归 AVS 总管。本仓只提供对齐清单与只读核对口径，不跨仓库代改、不代签。

## 脱敏与公开边界

- 本文只包含仓库内路径、提交语义与测量数值；不含本机用户目录或临时目录路径、机器名/用户名、邮箱/账号、内部会话或任务编号、内部消息编号、项目调度标识或助手名称。
- 本文不记录密钥、令牌或私有配置。独立复核报告与运行时原始证据保存在仓库外私有位置，不入公开仓库。
- 本页是阶段执行状态记录；未修改 `docs/SKILLS-MAINLINE-20261220.md` 原文，也未创建完成标记。
