# 固定版本安装与恢复

从[任务表](../README.zh-CN.md#按任务选择)选一个入口。下面用 `open-source-maintainer` 演示。只想检查目录时直接跳到[只读核验](#只读核验)。安装和卸载会改变本机的技能目录，先确认没有其他进程在更新它。

## Orca 与旧端的边界

Orca 会话中仅使用 `bash scripts/install.sh --list` 和 `bash scripts/install.sh --dry-run`。预演不创建软链探针，`auto` 按可创建软链展示计划。需要核对受管副本时用 `--dry-run --mode copy`。不带目标和技能名的预演以 `agents` 全库为例。

- 检测到任何 `ORCA_*` 环境变量（包括 `ORCA_SESSION_ID`、`ORCA_AGENT_SESSION_ID`、`ORCA_TERMINAL_HANDLE`、`ORCA_CLI_COMMAND`）时，安装和卸载均拒绝执行。改动旧端请在独立的普通终端按授权操作。改 HOME 或加批量确认都不能解除限制。
- 目标只能是 `agents`、`claude`、`codex`、`trae`。一个客户端用 `--target agents`，多个用一次 `--targets agents,codex`。兼容旧写法 `--targets agents`。路径、Orca（任意大小写）、未知目标、空项、重复目标和重复目标参数都会被拒绝。不要用空格分隔客户端。
- 写入前检查 HOME、所有客户端目录、技能目录及软链探针目录的原路径与物理路径。任何一处指向 `.orca`、`Orca`（含 workspaces、sessions）、`Orca.app`、`bots`、`.bots` 等目录时，整次请求失败。检查不区分大小写。原有指向本检出的技能软链按链接本身核对归属和卸载，不沿它写入源码。执行期间不要并发改动目标或父链。
- 安装器不自动扫描、迁移或清理旧全局链接。无参调用返回 1。安装与卸载都要指定旧端和技能名。全量用 `--all`，按分类用 `--category`，两者都须加 `--legacy-global`，不能与点名选择混用。批量确认不扩大客户端范围。全库和 Git 分类包含两个手动调用的 Git 技能，先核对客户端权限。

以下仅预览。核对清单后才可去掉 `--dry-run`。卸载时另加 `--uninstall`，先从原检出预演。

```bash
bash scripts/install.sh --dry-run --target agents --all --legacy-global
bash scripts/install.sh --dry-run --targets agents,codex --category writing --legacy-global
```

## PMO 专属技能的分发边界

`project-portfolio-coordinator` 以及 `skills/pmo/` 分组下的技能只供 PMO 角色使用，由 PMO 负责人通过单独授权的分发渠道管理。`install.sh` 和 `scripts/skills_cli.py` 都不是该渠道，没有任何参数能让它们写入或移除这些技能；需要时请按[行为评测](skill-evals.md)另行验收 PMO 渠道的客户端读取。两处判定都不依赖源仓当前是否完整：设备上的条目只要名称命中保留名、软链目标或受管副本的来源标记位于 `skills/pmo/`，即按 PMO 处理。

### `install.sh`

- **保留选择子在参数阶段拒绝。** 技能名或 `--category` 的任一项，经大小写折叠、反斜杠转斜杠、`.` 与 `..` 规范化后，若含 `pmo` 段或以 `project-portfolio-coordinator` 结尾（例如 `PMO`、`skills/pmo/x`、`writing/../pmo/x`、`Engineering/Project-Portfolio-Coordinator`、`--category writing,pmo`），整次请求立即以退出码 `1` 失败并输出 `[pmo] Refused selector`，不依赖检出内容，`--dry-run`、`--strict`、`--targets` 与否都一样。混入的其他技能不会写入。
- **技能名段级拦截。** 无论检出内 `skills/pmo/<name>/SKILL.md` 是否损坏，`skills/pmo/` 下任一目录名（含断裂软链）与保留名 `project-portfolio-coordinator` 都会进入保留集合，收集与点名、路径、`--category` 比对全程不区分大小写（如 `skills/pmo/Risk-Board` 使 `skills/writing/risk-board`、`skills/aaa/risk-board` 同样受限）：点名、路径写法或批量遇到其他分类下的同名目录时，点名以退出码 `1` 失败，`--all`/`--category` 以 `[pmo] Excluded from bulk selection` 跳过，不允许字典序遮蔽绕过隔离。
- **批量选择自动排除。** `--all`、`--category` 和默认预演只处理非 PMO 的真实目录技能，并在 stderr 用 `[pmo] Excluded from bulk selection` 列出被排除的条目。`--list` 会列出真实的 PMO 目录，只用于核对；批量卸载同样排除，已有的 PMO 条目保持原样。
- **软链目录不是来源。** 分类目录或技能目录本身是软链，或其物理路径不在本检出的 `skills/` 下时，该条目不会进入 `--list`、批量选择或点名安装，stderr 输出 `[source] Excluded symlinked or external skill directory`；点名这类别名按未知技能处理（`--target` 下退出码 `1`）。
- **客户端目录不得逃出 HOME。** 无论目标目录的叶子是否存在，从 `$HOME` 向下到目标目录的每一级已存在及其祖先目录（含软链）的物理路径都必须位于 HOME 的物理路径之内（`pwd -P` 核验），否则整次请求以退出码 `1` 失败（`Refusing a client directory outside HOME`），不创建任何文件；检查止于词法 `$HOME`，不越过 HOME 检查其父目录，因此软链 `$HOME` 或字面 `/tmp/...` 下的合法安装仍可执行；`$HOME/.claude -> outside` 且 `outside/skills -> $HOME/real_skills` 的回跳写法同样拒绝，断裂父目录软链给出明确错误而非 `cd` 原始报错。`--dry-run` 同样执行路径边界检查，逃逸或回跳时返回 `1`。
- **`skills/` 根目录不得为软链。** 检出的 `skills/` 自身是软链或物理路径不在本检出内时，安装器在参数与选择校验之后立即以退出码 `1` 失败（`[source] Refusing a symlinked skills directory`），`--list`、批量预演和安装都不输出、不写入任何技能。

### `scripts/skills_cli.py`

| 请求 | 结果 |
| --- | --- |
| `connect --role pmo` | `invalid_role`，退出码 `2` |
| `connect` 的 `--global`、`--project-skill`、`--retire-skill`、`--replacement` 指向 PMO 技能 | `pmo_restricted`，退出码 `2`，不创建条目 |
| `connect` 的 `--revoke-role` 对应目录内有 PMO 条目 | `pmo_restricted`，退出码 `1`，不删除任何条目 |
| `connect` 的 `--retire-skill` 指向保留名或 `skills/pmo/` 分组技能（如 `risk-board`） | `pmo_restricted`，退出码 `2`，不创建条目、不改写 `state.json`；`--apply`、预览或无该设备条目时都相同 |
| 已保存状态（`assignments`、`installed`、`retired`）、目标设备客户端/角色/项目目录下未登记入 `state.json` 的现有 PMO 条目（按名称、软链目标或受管副本来源标记判定）含 PMO 技能时的 `connect`、`sync`（含 `--apply`、`--resume`、`--offline`）、`run` | 在任何计划或写入之前以 `pmo_restricted` 退出码 `1` 整单失败；`sync --offline` 在源仓可用时同样加载来源目录核对分组 PMO 技能（如 `risk-board`）；`state.json` 字节不变，同一状态下的非 PMO 更新也不应用，需先由 PMO 渠道移除相关记录 |
| `connect`/`sync` 的源仓里软链分类或技能目录、物理路径在源仓 `skills/` 之外的目录 | 不进入来源目录；点名时返回 `missing_source_skill`（退出码 `2`） |
| `connect`/`sync` 的目标范围目录（如 `clients/agents/skills`）及其已存在祖先目录（如 `clients/agents`、`clients`）经软链指向设备根之外，即使叶子目录尚不存在 | `target_outside_device`，退出码 `1`，零写入 |
| `connect --revoke-role <role>` 撤销前，该角色目录（含 `roles/<role>/skills`）及其祖先经软链指向设备根之外 | `target_outside_device`，退出码 `1`，设备外零删除、`state.json` 字节不变 |
| 目标目录下未登记裸目录/悬空软链与 `catalog` 中 PMO 条目同名 | 计入 `pmo_violations`，退出码 `1`、`state.json` 不变（与 `load --skill` 对称） |
| `load --skill <PMO 技能>`（含 `--explicit`、`--open-session`） | `pmo_restricted`，退出码 `3`，`state: blocked`，不写入会话 |
| `load` 的可见列表中出现 PMO 条目 | 该条目 `state: restricted`，列表请求退出码 `1`；`--open-session` 只在点名技能未被拒绝时才记录会话，且会话快照不含受限条目 |

### 来源比对与拒绝时的写入

- 软链目标按操作系统语义解析（先经过软链再处理 `..`），再与期望来源的物理路径比较；例如 `hop/../skills/x` 在 `hop` 是软链时不会被词法折叠成仓内路径。macOS 上 `/var` 与 `/private/var` 视为同一路径，合法受管软链仍为 `symlink_current`。
- 来源标记与软链目标按路径段判定，忽略空段和尾斜杠，同时检查原始分段与 `..` 栈折叠后的分段：指向 `skills/pmo/` 或 `skills/writing/project-portfolio-coordinator/`（含尾斜杠、`/sub/..`、`/./sub/..` 等写法）的标记与链接，即使设备侧目录被重命名，仍按 PMO 条目拒绝，不会被 `--revoke-role` 或受管清理删除。
- 受管副本的 `.personal-skills-install-source` 标记本身是软链或不可读时 fail-closed 按 PMO 条目处理，不尝试沿软链解析来源。
- 同名真实技能目录跨分类重复时（如 `skills/writing/risk-board` 与 `skills/pmo/risk-board`），目录来源标记具有粘性：任一命中 PMO 即整名按 PMO 技能处理，普通分类的同名目录不能解除隔离。
- 指向其他来源的软链或受管副本记为 `foreign_source`，悬空软链记为 `broken_link`：`connect` 与 `sync` 以冲突（退出码 `1`）保留原条目，不覆盖该目标条目；`load` 将悬空软链视为无效条目（退出码 `1`）。
- `foreign_source`/`broken_link` 冲突时的落盘：`connect --apply` 与 `sync --apply` 仍会写入 `state.json`，其中 `assignments.targets` 记录本次请求的目标范围与技能，`installed` 不新增该目标条目（保留已有记录），`operations` 追加或更新一条 `status: failed`（无其他成功变更时）或 `partial` 的操作记录并列出 `conflicts`、`changed` 与 `next`；目标设备上的冲突条目本身逐字节保持不变，不创建新条目或暂存目录。`--dry-run`/预览不写 `state.json`。

### Orca 环境变量

`install.sh` 检测到任何 `ORCA_*` 环境变量时拒绝安装和卸载（退出码 `1`）。`scripts/skills_cli.py` 不读取 `ORCA_*` 变量，它的写入边界是显式的 `--device` 目录与上表中的目标目录校验。

## 固定一个提交

在 Bash 中准备一个全新目录。需要 Git、Python 3.12 和 PyYAML 6.0.3（建议在虚拟环境运行 `python -m pip install PyYAML==6.0.3`）。仅在确认仓库和提交可信后运行其中的脚本。

```bash
git clone --no-checkout https://github.com/5102a/personal-skills.git skills-pin
cd skills-pin
pin=$(git rev-parse --verify 'origin/main^{commit}')
git log -1 --format='%H %s' "$pin"
```

仓库的 `.gitattributes` 已强制 `*.sh` 以 LF 检出，默认 `core.autocrlf` 设置即可，`-c core.autocrlf=false` 不再是必需。在该属性加入之前已克隆的 Windows 检出，工作树仍为 CRLF：重新克隆，或执行 `git rm --cached -r . && git reset --hard`，新属性才会生效。

审阅上面显示的版本。首次使用可以选这个提交。复现已有安装时，先重新赋值 `pin=已记录的完整提交号`。逐条执行，任一步失败就停下。

```bash
git switch --detach "$pin"
git rev-parse HEAD
test "$(git rev-parse HEAD)" = "$pin"
git status --short
git log -1 --format='%H %s' -- skills/engineering/open-source-maintainer
```

工作区应干净。记录 `git rev-parse HEAD` 输出的完整提交号，最后一行只表示最近一次改动这个技能的提交。保留该目录，不在其中切换版本或编辑文件。软链会立即反映源码变化。换机器时重新检出同一提交，比较下文的 `version`，再在新机器上安装。不要跨机器复制绝对链接。检出换行转换也会影响指纹。

## 安装一个入口

在该检出根目录运行。示例目标是用户级 `~/.agents/skills`。需要真实目录软链，Windows 无权限时改用[独立复制](../README.zh-CN.md#windows-无软链权限时)。

```bash
name=open-source-maintainer
dest="$HOME/.agents/skills"
bash scripts/install.sh --dry-run --target agents "$name"
bash scripts/install.sh --target agents "$name"
test -L "$dest/$name" && test "$dest/$name" -ef "skills/engineering/$name"
```

遇到 `[preserve]`、`[drift]` 或 `Skip unknown skill` 时停止并查明来源。为避免把空格分隔的客户端误当技能，实际执行时用 `--target` 指定未知名称或将未知名称与已知技能混用都会报错。旧式 `--targets` 在全部名称未知时默认只警告并退出，不创建目录。需要统一拦截未知名称、漂移与冲突时，加上 `--strict`（见下节）。重复安装且内容与模式一致时显示 `[skip]`，视为已安装并返回 `0`。检查所有客户端来源，避免重复启用。

## 严格模式、漂移判定与回滚语义

- **`--strict`（可选严格模式）**：在触及任何目标目录前执行只读预检。检测到未知技能名、同名冲突（`[preserve]`：外链、其他来源受管副本、非受管文件或目录）、受管副本内容漂移（`[drift]`）或模式不匹配（`[drift]`：例如期望受管副本但目标为软链，或反之）时，汇总报告问题并以退出码 `1` 终止，不做任何写入。`--dry-run --strict` 同样执行预检并返回对应退出码。
- **漂移判定**：软链模式校验 `readlink` 指向是否与源目录一致；受管副本模式除 `.personal-skills-install-source` 单行来源标记外，还逐项核对目录结构、文件类型、软链目标及常规文件字节摘要（仅忽略顶层标记文件）。发现差异时报告 `[drift]` 且不自动覆盖。
- **事务回滚**：正式执行（非 `--dry-run`）会记录本次新建目录、新建软链、新建受管副本、安装暂存目录（`.skill-copy.*`）以及卸载前的暂存备份（软链原目标或受管副本临时备份目录 `.skill-backup.*`）。任意步骤失败（含跨技能或跨 `--targets` 失败）或收到 `INT`/`TERM` 时，按逆序回滚本次改动并返回非零退出码；不会删除安装前已存在且非本次写入的文件或目录。卸载全部成功后才清理暂存备份。
- **退出码**：`0` 表示完成（含内容一致的重复安装、非严格模式下的 `[preserve]`/`[drift]`、旧式未知名称空操作及 `--dry-run` 预演通过）；`1` 表示参数或模式校验失败、`--mode symlink` 下环境不支持软链、`--strict` 预检失败、运行期步骤失败并触发回滚，或提交阶段清理暂存备份失败（输出 `[cleanup-error]`）；`130`/`143` 表示收到 `INT`/`TERM` 并触发回滚。

## 只读核验

在要比对的源码检出中执行。用实际扁平目录替换示例路径。

```bash
python -B scripts/skill_profiles.py --skill open-source-maintainer
python -B scripts/skill_profiles.py --skill open-source-maintainer --installed "$HOME/.agents/skills"
```

两条都应报告 `count=1`，同一规范名和同一 `version`。该 SHA-256 由[现有内容指纹算法](../skills/meta/skill-evaluator/scripts/evidence.py)计算，忽略隐藏文件、缓存、日志等。另查链接归属，指纹相同不能证明来源或客户端已加载。

- `--skill` 只接受清单里的规范名，可重复传入取并集。旧名、分类路径、未知名称或与 `--profile` 混用都会返回 2。
- 独占测试目录可加 `--exact`，发现额外的本库入口就失败。共享目录有意装了多项时，列全所需项或省略此选项。无关第三方技能不在检查范围内。
- `missing` 先检查路径和失效链接，`version mismatch` 先核对提交、换行和副本差异。核验不会修复文件，也不会执行安装目录中的脚本。

## 验收一次升级

1. **固定目标。** 从已审阅的提交生成清单，记录完整提交号、受管名称、目标目录和每个技能的 `version`。清单由验收方保存，不能用待验副本重新生成期望值。按角色只核对相应组。若客户端使用专用适配，分别固定适配内容和来源。
2. **先对账。** 在旧版检出核对当前副本、原链接目标、同名入口和用户改动。来源不明或内容漂移的先保留，禁止直接合并覆盖。新版本在扫描目录外准备，留一份旧版及入口映射供恢复。技能文本使用 LF，旧检出遇到版本不一致时用 `git ls-files --eol -- skills` 定位换行差异，不要在比较时忽略字节差异。
3. **先验包，再验客户端。** 用上一节的命令比对新副本。示例只验收一个入口，其他目录仍可保留。只在受控的独立目录或已指定完整安装组合时使用 `--exact`。开始分发前在独立目录模拟只修改一个引用文件，核验应失败。恢复原文件后再次核对。按授权切换，原入口和新入口不要同时启用。
4. **分开记录四件事。** 完整目录指纹是否一致，目标客户端是否发现唯一启用路径，新会话是否实际读取这一版，结果是否满足约定。客户端回执保留入口与引用文件的摘要、调用结果和读取时间。只看见列表、仅答对问题或工具只返回了内容都不能证明加载成功。无读取回执时标为未知。点名、未点名和近邻问题分别开无历史提示的新会话，见[行为复验](skill-evals.md#分发与执行复验)。
5. **判定和恢复。** 批量分发时，先核对每个目标的独立结果。版本不符、入口重名或手动限制失效时停止扩面。恢复前先比对当前目标与切换记录，发现他人修改就停止并核对归属。确认一致才按已保存的映射恢复原入口，再核对源、包、路径与调用。未观察到自动选用时先排查路由，不能据此宣布内容错误或已恢复。

需要追踪实际效果时，在获准登记后把验收方确认的目录 SHA-256 传给 [评测工具](../skills/meta/skill-evaluator/SKILL.md) 的 `--expected-version`。它能拒绝执行后版本发生变化的记录，仍需独立保存客户端读取证据。

## 恢复和卸载

失败后先检查实际目录与 stderr 中的 `[rollback]`/`[rollback-error]`/`[cleanup-error]` 日志，判断回滚是否完整生效。若出现 `[rollback-error]` 或 `[cleanup-error]`，不要直接重试整批安装。

- **复制中断或内容损坏**。确认副本归属后，将该副本移到扫描目录外保留。从同一干净检出重新复制，再用 `--installed` 核对原指纹。可先在临时目录运行[故障样例](../CONTRIBUTING.md#复现单技能副本损坏)。
- **链接安装中断**。常规失败会自动按逆序移除本次新建链接与新建空目录；如日志提示回滚部分失败，逐项检查实际链接，已正确链接的项目无需处理，确认缺失的项目可以按名补装。修复后重新[验收客户端](../README.zh-CN.md#验收客户端)。
- **卸载链接或受管副本**。从原检出执行下列步骤。先看预览，确认每个待移除的条目都属于本次安装再继续。卸载失败时会尝试从本次暂存备份恢复已移除项；若出现非本库受管副本或归属不明目录，安装器会保留原物（`--strict` 下返回 `1`）。

```bash
name=open-source-maintainer
dest="$HOME/.agents/skills"
bash scripts/install.sh --dry-run --uninstall --target agents "$name"
bash scripts/install.sh --uninstall --target agents "$name"
test ! -L "$dest/$name" && test ! -e "$dest/$name"
```

只需停用时到此为止，重新扫描确认入口已消失。若目录已搬迁或链接失效，先用 `ls -ld "$dest/$name"` 和 `readlink "$dest/$name"` 比对原记录。可恢复原检出路径后再预览卸载。目标不同、归属不明或是普通目录时保留原物，避免覆盖、递归删除或在同一目录合并复制。

## 跨项目对齐与合成回滚演练

跨项目技能契约对齐口径与各下游重 pin 责任见[分发对齐清单](skills-distribution-alignment.md)。在系统临时目录、合成 HOME 与合成项目内验证安装预览、安装、幂等、故障恢复、卸载与回滚快照，可运行：

```bash
python -I -B scripts/rollback_drill.py --mode auto --json
```

演练仅在核实合成 HOME 和客户端目录未重定向后，为安装器子进程移除继承的 Orca 变量，保留父进程环境。该演练只证明脚本与合成环境流程，不代表真实客户端已加载；真实发布、安装、卸载与回滚仍需按上述验收与恢复步骤由授权方执行。

## 客户端差异

安装器的 `--targets` 只决定写到哪里。下表列出文档或脚本声明，具体安装仍需在目标客户端验收。

| 客户端 | 目录和调用限制 |
| --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | 用户级可用 `agents`。同时检查项目的 `.agents/skills`。两个手动 Git 技能在 `agents/openai.yaml` 中声明 `allow_implicit_invocation: false`。 |
| [Claude Code](https://code.claude.com/docs/en/skills) | `claude` 写入 `~/.claude/skills`。两个手动入口在前置元数据中声明 `disable-model-invocation: true`。 |
| [OpenCode](https://opencode.ai/docs/skills/) | 兼容目录包括 `~/.agents/skills` 与 `~/.claude/skills`。避免重复安装，核实手动限制后再启用 Git 写操作入口。 |
| 其他布局 | `codex` 和 `trae` 分别写入 `~/.codex/skills` 和 `~/.trae/skills`。先核对本机版本实际扫描路径及调用策略。 |

无法确认手动限制时只装所需的非 Git 写操作技能。按[行为评测](skill-evals.md)分别记录描述选路、实际加载和执行结果。没有客户端轨迹时记加载未知，点名成功只说明该次显式调用的结果。
