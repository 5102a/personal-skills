# 技能分发对齐清单与回滚演练

本文记录 2026-12-21 只读盘点时 7 个项目的技能分发对齐状态、重 pin 责任边界、只读验收口径，以及合成临时目录中的安装/卸载/回滚演练。本文不代替真实安装、发布或客户端运行时加载验收。

## 范围与归属

- **本仓**：`personal-skills`，提供权威技能目录、契约比对工具、安装器和连接同步 CLI。
- **6 个下游**：AgentAutomationPlatform（AAP）、aether-desk（AD）、spatial-workbench（SW）、personal-hq（HQ）、ai-creative-platform（ACP）、agent-video-studio（AVS）。
- 下游重 pin 由各项目总管在各自仓库执行，本仓只提供对齐清单、只读核对命令与验收口径，不跨仓库代写。AVS 归 AVS 总管，其余下游归各自项目总管。

## 契约路径约定

每个采用技能契约的项目在仓库根维护 `.harness/skills.json`：

```json
{
  "schema": 1,
  "skills": {
    "session-coordinator": "<64 位内容指纹>",
    "engineering-controls-auditor": "<64 位内容指纹>",
    "quality-assurance-coordinator": "<64 位内容指纹>",
    "skill-evaluator": "<64 位内容指纹>"
  },
  "guide": "AGENTS.md",
  "check": "<项目校验入口的相对路径>"
}
```

- 4 个 required 技能固定为 `session-coordinator`、`engineering-controls-auditor`、`quality-assurance-coordinator`、`skill-evaluator`。
- `guide` 与 `check` 都必须指向项目内实际存在且非空的文件；当 `guide` 为 `AGENTS.md` 时，其内容还必须引用 `.harness/skills.json`（`scripts/skill_contracts.py` 的 `compare` 仅对该文件名强制该引用校验）。
- 契约只记录 4 个技能的内容指纹，不记录上游提交号；提交对应关系由各项目的 PR、回执或发布记录保存。

## 当前 pin 状态（2026-12-21 只读盘点）

| 项目 | 类型 | 归属 | 契约文件 | 当前 pin 状态 | 重 pin 责任方 |
| --- | --- | --- | --- | --- | --- |
| personal-skills | 本仓 | 本仓维护者 | `.harness/skills.json` | 对齐：与本仓技能源一致，`aligned` 1/1 | 本仓维护者 |
| AgentAutomationPlatform（AAP） | 下游 | AAP 总管 | `.harness/skills.json` | `changed`：pin 为上游 `33503cc` 基线，相对当前源 4/4 需更新 | AAP 总管 |
| aether-desk（AD） | 下游 | AD 总管 | `.harness/skills.json` | `changed`：pin 为上游 `33503cc` 基线，相对当前源 4/4 需更新 | AD 总管 |
| spatial-workbench（SW） | 下游 | SW 总管 | `.harness/skills.json` | `changed`：pin 为上游 `33503cc` 基线，相对当前源 4/4 需更新 | SW 总管 |
| personal-hq（HQ） | 下游 | HQ 总管 | `.harness/skills.json` | `changed`：pin 为上游 `33503cc` 基线，相对当前源 4/4 需更新 | HQ 总管 |
| ai-creative-platform（ACP） | 下游 | ACP 总管 | `.harness/skills.json` | `changed`：pin 为上游 `33503cc` 基线，相对当前源 4/4 需更新 | ACP 总管 |
| agent-video-studio（AVS） | 下游 | AVS 总管 | 未建立 | `missing_contract`（缺少 `.harness/skills.json`） | AVS 总管 |

盘点汇总：只读对齐 1/7（本仓 1/1；下游 0/6，其中 5 个 `changed`、1 个 `missing_contract`）。下游既有 pin 对应上游 `33503cc6b391e732d107e1ff82bca2c6ecda7c3e` 基线（2026-12-13）；当前本仓整合分支与主线在 4 个 required 技能上的内容指纹一致，但相对下游 pin 均发生变化。盘点只读，未执行真实安装、卸载或回滚。

## 验收口径

### 1. 项目契约对齐（只读）

```bash
python -I -B scripts/skill_contracts.py impact <project-root>
```

- 退出码 `0` 且全部项目 `projects[].status == "aligned"` 表示各项目 4 个 required 技能 pin 与当前本仓源一致。
- `changed` 表示存在 `add`、`update` 或 `missing_source`；`changed`、`missing_contract`、`invalid` 任一出现时进程退出码为 `1`（判定来源：`scripts/skill_contracts.py` 的 `main()` 对所有非 `aligned` 状态返回 `1`），均必须视为未对齐并拦截。
- 仅参数错误或源清单不可用（如 `--manifest` 无效、无法生成干净源目录/清单）时退出码为 `2`；单项目契约缺失或格式无效属于 `projects[].status` 的 `missing_contract` / `invalid`，仍为退出码 `1`。
- 该命令不读取或输出下游敏感内容，只比较契约数据与入口文件存在性。

### 2. 安装副本指纹（只读）

```bash
python -I -B scripts/skill_profiles.py --skill session-coordinator --skill engineering-controls-auditor \
  --skill quality-assurance-coordinator --skill skill-evaluator --installed <flat-dir> --exact
```

- 退出码 `0` 且 `exact=true` 表示安装副本与源指纹逐技能一致，且独占目录中没有额外已知技能（包括旧名残留）。
- 共享目录中若有意保留无关第三方技能，应列全所需技能或按[固定版本安装与恢复](install.md)的口径核对。
- 设备级状态核对使用 `scripts/skills_cli.py status --device <device> --source <repo> --json`，要求 `connected=true`、`state=ok`、相关技能 `in_sync` 且无冲突/失败。

### 3. 合成安装、卸载与回滚演练

```bash
python -I -B scripts/rollback_drill.py --mode auto --json
```

`scripts/rollback_drill.py` 只在系统临时目录创建合成 workspace、合成 HOME、合成设备根与合成项目，复用 `scripts/install.sh`、`scripts/skills_cli.py`、`scripts/skill_profiles.py`、`scripts/skill_contracts.py`，不写入真实用户客户端目录。

覆盖流程：

1. **安装预览零写入**：`skills_cli connect` 预览与 `install.sh --dry-run` 均不改变合成目录字节。
2. **安装与副本核对**：`--mode auto` 在平台支持时使用符号链接，否则回退受管复制；核对 `skills_cli status` 为 `in_sync`、`skill_profiles --installed --exact` 指纹一致。
3. **契约负向探针**：合成项目 `.harness/skills.json` 对齐时返回 `aligned`；仅篡改一个 pin 后 `impact` 返回 `changed`（退出码 `1`），恢复快照后重新对齐。
4. **重复安装幂等**：重复预览/应用不产生新操作，合成目录逐字节不变；`install.sh` 重复安装输出 `[skip]` 且不改动目录。
5. **严格冲突预检**：`install.sh --strict` 遇到非受管同名目录时返回 `1`、保留原目录且不部分安装。
6. **故障与续跑**：`skills_cli sync --apply --fault interrupted` 与 `--fault fingerprint` 均返回 `1`，保留上一已验证版本并清理 staging；`--resume` 续接原失败操作并最终 `in_sync`。
7. **卸载清理**：卸载受管条目后目标技能消失、无关本地目录与文件保留；对已缺失技能再次核对指纹应被拒绝。
8. **回滚快照**：分别验证“安装前不存在”与“安装前已有旧版”两种基线，恢复后与安装前快照逐字节相等，旧版状态可被 `status` 正确识别为 `update_available`。

退出码：`0` 全部步骤通过；`1` 任一断言或子命令失败（报告仍输出失败步骤）；`2` 参数错误。`--keep` 保留临时 workspace 供检查，默认清理。`tests/test_rollback_drill.py` 是该脚本的回归测试。

## 下游重 pin 流程（由各项目总管执行）

1. 在本仓干净提交上生成源清单并记录完整提交号：`python -I -B scripts/skill_contracts.py manifest`。
2. 在各自仓库更新 `.harness/skills.json` 中 4 个技能指纹，保持 `schema=1`、`guide` 与 `check` 入口不变；PR/回执记录对应本仓提交号。
3. 用本仓只读命令核对：`python -I -B scripts/skill_contracts.py impact <该仓库根>` 应返回 `aligned`（退出码 `0`）。
4. 运行该仓库自身校验与独立复核。AVS 由 AVS 总管负责建立 `.harness/skills.json`；建立前保持 `missing_contract`。

## 诚实边界与残余缺口

- **文件一致不等于运行时生效**：指纹、`in_sync` 与合成演练只证明文件内容、状态机与回滚快照一致；真实客户端是否加载、是否选用正确入口、新会话是否读取该版本，仍需客户端读取回执，未观察到时记为未知。
- **真实发布/真实安装/真实回滚为 pending_user**：正式发布、真实用户目录安装/卸载/回滚、权限变更与生产验证均未在本切片执行，需用户本人操作或明确授权后按 [固定版本安装与恢复](install.md) 与 [连接同步](connect-sync.md) 的步骤执行。
- **合成演练不代表真机**：`scripts/rollback_drill.py` 的通过结果不能替代真实客户端验收，也不能作为已发布或已加载证据。
- **对齐尚未闭环**：当前仅本仓 `aligned`；5 个下游仍为 `changed`，AVS 为 `missing_contract`。跨项目“版本 → 清单 → 安装副本 → 项目配置 → CI 证据”的单一流水线尚未建立，各下游需按本文口径分别完成重 pin 与证据留档。
- **契约不含上游提交字段**：`.harness/skills.json` 只保存内容指纹；需要追溯来源提交时，必须另行保存 manifest、PR 或回执记录。
