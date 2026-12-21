# 接入、同步与状态命令

`scripts/skills_cli.py` 提供一个项目自带的离线 CLI，用**单一权威来源**管理合成设备中的客户端、角色、项目入口与受管副本。它只读写显式传入的 `--device` 目录和 `--source` 仓库，不访问真实用户目录、不联网、不修改客户端配置，也不声称能触发真实客户端热加载。

## 基本用法

在仓库根目录运行：

```bash
# 预览接入（默认只读，不创建设备目录或状态文件）
python -I -B scripts/skills_cli.py connect \
  --device /tmp/synthetic-device \
  --client agents --client claude \
  --global workplace-writer \
  --role personal \
  --project alpha \
  --json

# 确认后接入
python -I -B scripts/skills_cli.py connect \
  --device /tmp/synthetic-device \
  --client agents --client claude \
  --global workplace-writer \
  --role personal \
  --project alpha \
  --mode copy --apply --json

# 一条命令完成 接入 -> 同步 -> 状态
python -I -B scripts/skills_cli.py run \
  --device /tmp/synthetic-device --source . \
  --client agents --role personal \
  --global workplace-writer --mode copy --json

# 只读查询；--offline 不读取来源仓库
python -I -B scripts/skills_cli.py status --device /tmp/synthetic-device --source . --json
python -I -B scripts/skills_cli.py status --device /tmp/synthetic-device --source . --offline --json
```

`connect` 与 `sync` 默认是**零写入预览**，必须显式加 `--apply` 才会写入。`status` 是只读查询；不存在的设备目录不会因查询或预览被创建。

### 子命令

| 子命令 | 主要选项 | 说明 |
| --- | --- | --- |
| `connect` | `--client`、`--global`、`--role`、`--project`、`--project-skill`、`--mode auto\|copy\|symlink`、`--apply`、`--revoke-role`、`--retire-skill`、`--replacement` | 预览或应用客户端、角色、项目与技能分配；处理角色撤权与技能退役 |
| `sync` | `--apply`、`--offline`、`--fault interrupted\|fingerprint`、`--resume` | 从权威目录同步更新；清理相同/旧名副本；离线报告最后已知版本；模拟中断或指纹错误并续接 |
| `status` | `--offline`、`--operation-id <id>` | 查询设备、角色、技能版本、冲突、待重载会话与执行记录 |
| `load` | `--client`、`--role`、`--project`、`--skill`、`--session`、`--open-session`、`--explicit` | 解析可见入口并去重；记录或核对合成会话加载版本；强制显式调用技能需 `--explicit` |
| `run` | 复用 `connect`/`sync` 选项与 `--offline`、`--fault`、`--resume`、`--preview` | 以同一 `correlation_id` 串联 `connect`、`sync`、`status` 三个阶段 |

所有命令都接受 `--device`（显式合成设备根目录）、`--source`（权威仓库根，默认当前仓库）与 `--json`。加 `--json` 时输出稳定排序的 JSON；不加时输出简洁人读摘要。

### 接入范围与角色隔离

- `--client agents|claude|codex|trae`：只向所选客户端写入 `--global` 技能。
- `--role <profile>`：分配 `scripts/skill_profiles.py` 中该角色的完整技能组，写入 `roles/<role>/skills`。
- `--project <name>` 与 `--project-skill <skill>`：项目专用入口；未在 `--project-skill` 列出的项目私有技能保持原样并可从项目范围解析。
- 角色专用技能不会出现在未分配该角色的客户端/角色范围；`load` 对未授权技能返回 `state: "blocked"`、`reason: "not_authorized"`，退出码 3。
- `disable-model-invocation: true` 的技能（如 `single-commit-rebaser`）在 `load --skill` 未带 `--explicit` 时返回 `state: "blocked"`、`reason: "explicit_only"`，退出码 4。
- 同一技能同时出现在客户端全局目录与角色目录且版本、来源一致时，`load` 只返回一个有效入口，并在 `locations` 中合并两处位置；版本或来源不一致时标记为冲突。

### 单一来源、更新与冲突

权威来源是 `--source` 下的 `skills/<category>/<skill>`。每次安装都会写 `.personal-skills-install-source` 标记（copy 模式）或指向权威目录的符号链接（symlink 模式），并用完整目录指纹（`skill-evaluator/scripts/evidence.py` 的 `skill_version`）核对版本。

```bash
# 修改来源中的 SKILL.md、脚本或 references 后同步
python -I -B scripts/skills_cli.py sync --device /tmp/synthetic-device --source . --apply --json
```

- 更新先在设备内 `.skills-cli/staging/` 完整复制并校验指纹，再原子替换目标目录，正文、脚本与参考材料不会出现新旧混用。
- 受管副本产生本地改动时，`sync` 不覆盖、不删除，返回 `conflicts`（`reason: "local_modified"`）与 `diff`（`local_only`、`source_only`、`modified`），退出码 1；把独有改动合入权威来源后可再次同步。
- `sync` 识别与权威来源内容一致的普通副本（无标记）并替换为受管副本；识别 `scripts/skill-names.tsv` 中的旧名副本（如 `grill` → `requirements-clarifier`），先确认新路径已验证再移除旧副本；有独有修改的旧副本保留并报告冲突。
- 无关技能或无法判定归属的内容只报告 `unrelated`，不会自动删除。
- 重复执行相同 `sync --apply` 不重写已对齐的受管入口；无变化时返回 `changed: false`，状态文件也不会产生字节变化。

### 两个设备：离线与重连

用两个合成设备目录模拟甲（在线）与乙（离线）。乙离线期间 `status --offline` / `sync --offline` 报告最后已知版本与来源版本；甲连续两次同步后，乙重连执行一次 `sync --apply` 会直接对齐当前权威版本，不回退到中间版本，也不会产生第二个入口。重连后重复同步幂等。

```bash
python -I -B scripts/skills_cli.py sync --device /tmp/device-b --source . --offline --json
python -I -B scripts/skills_cli.py status --device /tmp/device-b --source . --offline --json
python -I -B scripts/skills_cli.py sync --device /tmp/device-b --source . --apply --json
```

### 失败与断点续接

`sync --apply --fault interrupted` 模拟复制中断，`--fault fingerprint` 模拟暂存副本指纹不匹配。失败时目标保留上一已验证版本，其它技能仍可用，输出 `failures`（含受影响目标、原因与 `last_success_version`）和 `operation_id`，退出码 1。

- 权威来源资源引用断裂时返回 `reason: "broken_reference"` 与 `details.links`，不安装不完整版本。
- 修复原因后执行 `sync --apply --resume` 复用最近失败/部分操作的 `operation_id`，`attempts` 递增，不重复已完成的副作用。
- 每次操作记录输入、状态、变更、冲突/失败原因、下一步与 `correlation_id`，可通过 `status --operation-id <id>` 查询。

### 运行时生效与合成会话

`load` 区分 `source_version`、`distributed_version`、`loaded_version`：

```bash
# 记录旧会话已加载版本
python -I -B scripts/skills_cli.py load --device /tmp/synthetic-device --source . \
  --client agents --role personal --skill workplace-writer --open-session old --json

# 更新来源并同步后：旧会话提示重载，新会话直接加载新版本
python -I -B scripts/skills_cli.py load --device /tmp/synthetic-device --source . \
  --client agents --role personal --skill workplace-writer --session old --json
python -I -B scripts/skills_cli.py load --device /tmp/synthetic-device --source . \
  --client agents --role personal --skill workplace-writer --json
```

旧会话版本落后时返回 `state: "pending_reload"`、`reload_required: true` 与 `loaded_version`，退出码 5；`status` 的 `pending_reload` 列出待重载会话。未记录过的会话返回 `state: "unknown"`、`loaded_version: null`、`verified: false`。这里的状态由 CLI 对目录与合成会话快照的解析推导，**不能证明真实客户端已热加载**。

### 撤下角色授权与退役

```bash
# 撤下角色授权：移除该角色受管入口，其他角色与共享原件不受影响
python -I -B scripts/skills_cli.py connect --device /tmp/synthetic-device --source . \
  --apply --revoke-role engineering --json

# 退役旧技能并迁移到替代技能：先安装并校验替代项，再移除旧入口；来源原件保留
python -I -B scripts/skills_cli.py connect --device /tmp/synthetic-device --source . \
  --apply --retire-skill requirements-clarifier --replacement workplace-writer --json
```

撤权或退役后，原入口在新解析中返回 `blocked` / `not_authorized`；替代技能缺失时命令在写入前失败（退出码 2），不删除旧入口。`connect` 与 `sync` 共用统一的变更计划：同一目标路径的动作会去重，替代项的安装与指纹验证排在旧入口清理之前；若替代项验证失败（例如来源引用断裂），旧入口保留并只报告替代项失败，不追加重复的 `replacement_not_verified`。失败后持久化的分配与退役映射仍受替代项验证门控：重复相同的 `connect --retire-skill ... --replacement ... --apply` 或不带 `--retire-*` 的 `connect --apply` 都保留旧入口、返回退出码 1，且旧入口清理动作标记为 `skipped`/`preserved`；修复来源后再次 `connect --apply`（带或不带退役参数）或 `sync --apply --resume` 都会先安装并验证替代项，再唯一一次 `remove_retired` 旧入口。低频不会单独触发删除；只清理显式授权的受管入口，无法判定归属的条目保留并报告冲突。

## 退出码

| 退出码 | 含义 |
| --- | --- |
| 0 | 成功：预览无冲突、应用完成、状态正常、或加载有效 |
| 1 | 冲突/部分失败：存在需处理的冲突、失败或预览/同步发现问题 |
| 2 | 用法、输入、来源或状态错误：未知客户端/角色、缺少来源技能、未接入设备、未知操作记录等 |
| 3 | 加载被阻止：技能未授权或未知 |
| 4 | 加载被阻止：显式调用限定技能未提供 `--explicit` |
| 5 | 加载版本落后：`out_of_date` 或 `pending_reload` |

`load` 列表模式与 `--skill` 单技能模式在存在冲突条目时都返回退出码 1。staging 路径被阻塞或权限等文件系统失败返回退出码 1，并在 `--json` 下输出结构化错误/失败项而非 traceback；目标保留旧版本，移除阻塞后可重试恢复。

## 机器可读输出与状态文件

- 公共字段：`schema`、`command`、`ok`、`state`、`device`、`device_path`、`source`、`actions`、`conflicts`、`failures`、`next`。
- `connect` 额外输出 `preview`、`mode`、`effective_mode`、`discovered`、`assignments`、`changed`、`operation_id`、`operation`、`correlation_id`；零变更应用未记录操作时 `operation_id` 与 `operation` 同为 `null`。
- `sync` 额外输出 `offline`、`changed`、`skills`、`last_success`、`last_known`、`operation_id`、`operation`。
- `status` 额外输出 `connected`、`mode`、`targets`、`skills`、`pending_reload`、`operations`、`unrelated`，查询单个操作时附 `operation`。
- `load` 额外输出 `context`、`skill`、`source_version`、`distributed_version`、`loaded_version`、`reload_required`、`explicit_only`、`verified`、`reason`、`visible`、`session`、`session_opened`。
- 错误输出：`{"schema":1,"command":...,"ok":false,"error":...,"reason":...}`（带 `--json` 时写到标准输出）。`install_entry` 的 staging/复制错误包装为 `install_failed` 失败项；`main()` 还捕获其它 `OSError`/`FileExistsError` 映射为 `reason: "filesystem_error"` 的结构化错误（退出码 1，不输出 traceback）。
- 状态文件位于显式 `--device` 下的 `.skills-cli/state.json`，写入使用临时文件加 `os.replace` 原子替换；暂存目录位于 `.skills-cli/staging/`，中断后的残留会在下次应用前清理。
- 操作记录字段：`id`、`command`、`correlation_id`、`status`（`succeeded`/`partial`/`failed`）、`attempts`、`changes`、`conflicts`、`failures`、`next`、`input`、`first_started`、`last_finished`。

## 已执行的验证与反例

回归测试位于 `tests/test_skills_cli.py`，使用 `tempfile` 合成设备、合成仓库与合成技能，测后清理，不访问真实用户目录；新增及迁移的退役恢复、文件系统错误、零变更字节稳定与契约用例使用完全自造的合成 Skill fixture（最小 `SKILL.md`、`references` 与空 `skill-names.tsv`），不依赖仓库真实 Skill 内容；其余既有兼容回归用例仍以临时目录复制仓库内置 Skill 构造场景。仓库级 `tests/test_*.py` 需单独运行，`scripts/gate.py` 只运行技能内的测试套件。

```bash
python -B -m unittest discover -s tests -p test_skills_cli.py
python -I -B scripts/skill_contracts.py impact .
python -B scripts/gate.py --strict --jobs 2 --timings
git diff --check
```

最初 10 个用例的实现前失败基线全部因缺少 `scripts/skills_cli.py` 失败（退出码 1）；实现后通过。复核修复轮扩展到 17 个用例，补充退役失败后重复 `connect`（带/不带退役参数）保留旧入口及修复后恢复、`main()` 文件系统错误的结构化 JSON、staging 阻塞的结构化错误、`load` 列表冲突退出码、`sync` 后重复 `connect` 的字节稳定与完全合成 fixture 契约；后续补充清除 UTF-8 环境的 UTF-8 stdio 回归与 Windows junction/symlink 入口识别及清理回归，当前 20 个用例全部通过（退出码 0）。

反例与预期（均已在测试中覆盖）：

- 预览接入不创建设备目录、不写状态文件；无中间状态变化时重复接入不追加零变更 operation、不重写 `state.json`（含 `sync` 后再次 `connect` 且目标/分配/模式/`last_known` 未变化），`operation_id` 与 `operation` 均为 `null`，设备快照（含 `.skills-cli/state.json`）逐字节不变；若状态本身发生变化则正常保存。
- 退役动作计划先去重并把替代项 install/update/noop 排在唯一 `remove_retired` 之前，无重复 `remove`；替代源引用断裂时旧入口与指纹保持不变，`failures` 仅含 `broken_reference`；退役失败后重复 `connect`（带或不带退役参数）仍保留旧入口且清理动作 `skipped`/`preserved`；修复后 `connect --apply` 或 `sync --apply --resume` 成功安装替代项再唯一一次清理旧入口。
- staging 路径被普通文件阻塞时 `sync --apply --json` 返回退出码 1、stdout 为可解析 JSON、stderr 无 traceback 且旧版本保留；移除阻塞后 `--resume` 恢复。
- `--device` 指向普通文件等触发 `main()` 捕获 `OSError`/`FileExistsError` 时返回退出码 1、stdout 为可解析 JSON（`reason: "filesystem_error"`）、stderr 为空且无 traceback。
- `load` 列表模式与 `--skill` 单技能模式遇冲突均返回退出码 1、`ok:false`、`state:conflict`。
- 未授权角色/项目请求返回退出码 3；显式限定技能隐式调用返回退出码 4；带 `--explicit` 返回 0。
- 受管副本本地改动：`status` 退出码 1，`sync --apply` 退出码 1，保留本地文件且不写入新内容。
- 旧名副本与新技能同源时先验证新入口再移除旧入口；有独有修改的旧副本保留并报告冲突。
- 离线设备显示最后已知版本；重连后直接对齐最新版本；重复同步退出码 0 且 `changed: false`。
- 中断、指纹错误、断裂资源引用均返回退出码 1，旧版本保持可加载；`--resume` 复用原操作标识并最终成功；替代技能缺失时在写入前返回退出码 2。
- 撤权后未授权角色加载返回 3；退役后旧入口被移除且来源原件保留，其他角色不受影响。
- 完全自造合成 Skill fixture 的接入、加载与来源更新契约用例不复制仓库真实 Skill 目录或映射文件。

## 缺口与边界

- 不控制真实客户端进程，不能证明真实热加载、真实自动触发或跨机网络传输；`load --session` 基于 CLI 记录的合成会话快照，无法证明运行版本的场景明确标为 `unknown`。
- Windows 无创建符号链接权限时 `--mode auto` 回退到受管拷贝（copy）并写来源标记；显式 `--mode symlink` 在此环境会以退出码 1 明确报错。回归测试仅在支持创建符号链接的环境覆盖 `--mode auto` 选择 symlink 及入口解析一致，并在 Windows（junction）/POSIX（symlink）条件测试中覆盖入口识别（`entry_status`、`managed_entry_kind`）与 `remove_entry` 清理；显式 `--mode symlink` 的成功/拒绝及 symlink 条目的更新、退役与冲突判定尚未直接覆盖。
- 项目私有技能要求 `SKILL.md` frontmatter 名称与目录名一致；不合法项目技能在解析中保持未知/不可加载，不做修复。
- 旧名清理依赖 `scripts/skill-names.tsv` 映射，并且只处理已配置目标范围内的旧副本；范围外或无法判定归属的同名/旧名目录保留并报告。
- 退役只迁移已接入目标内的旧入口与分配；不会改写设备外引用、任意文本文件或来源仓库中的历史说明。
- 无法创建符号链接的环境、真实跨设备同步通道和真实客户端加载行为属于后续集成验证范围。
