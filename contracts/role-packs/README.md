# 角色包清单契约 `personal-skills.role-pack/v1`

本目录定义**最小角色包**的离线确定性清单与差异契约：每个角色只获得完成本职所需的最小技能集，清单可逐字节复现，任何偏差都被分列拒绝。清单由 [`scripts/skill_profiles.py`](../../scripts/skill_profiles.py) 编译与核对，结构由 [`role-pack.v1.schema.json`](role-pack.v1.schema.json)（JSON Schema Draft 2020-12）描述。全部计算只读本仓库技能目录，不联网，不写仓库外配置，不执行任何技能副本中的代码。

## 三类最小角色

| 角色 | 引用的既有 profile | 技能（按 profile 顺序） | 手动限制 `manualRestrictions` |
| --- | --- | --- | --- |
| `orca-coordinator` | `coordination` | `session-coordinator`、`worktree-coordinator`、`agent-dispatch-coordinator`（目录存在时） | `no-pmo-skills`、`no-executor-skills` |
| `pmo` | `governance` | `engineering-controls-auditor`、`quality-assurance-coordinator`、`open-source-maintainer`；`project-portfolio-coordinator` 仅在目录入库后纳入 | `read-only`、`no-executor-skills` |
| `executor` | `engineering`、`manual-git` | `bug-diagnostician`、`test-first-developer`、`design-reviewer`、`complexity-reviewer`、`semantic-decision-optimizer`、`worktree-change-classifier`、`technical-proposal-writer`、`fast-forward-synchronizer`、`single-commit-rebaser` | `no-pmo-skills`、`no-coordination-skills` |

- 角色包只**引用** `skill_profiles.py` 已注册的 profile 与规范名，绝不重复注册技能；一个技能在一个清单中只出现一次。
- `manual-git` 两个技能带 `disable-model-invocation`，清单以 `explicitOnly=true` 标记，只能显式点名调用。
- `personal`、`frontend`、`maintainer` profile 不属于任何最小角色；出现在任一角色包中即按 `unauthorized_resource` 拒绝。
- **PMO 只读**：PMO 清单不授予安装、同步、派发或写入权限。**非 PMO 角色严禁包含 PMO 技能**（`governance` profile 的全部技能及 `project-portfolio-coordinator`），不论其声明的路径或 profile。

### 条件存在式技能：`project-portfolio-coordinator`

该技能由后续切片入库，当前仓库为 5 类 22 项，目录 `skills/engineering/project-portfolio-coordinator` **尚不存在**。契约采用动态发现规则：

- 目录内的 `SKILL.md` 存在时，`pmo` 清单把它列入 `skills`，并在 `optionalSkills` 中记为 `status="present"`；仅 `pmo` 角色包可纳入。
- 目录缺席时，`pmo` 清单的 `optionalSkills` 明确记为 `status="absent"`，`skills` 中不出现任何虚构条目；其他角色的 `optionalSkills` 恒为空列表。
- 该规则不改动既有 profile 注册表：22 项基线下 `--profile`/`--skill`/`--installed`/`--exact` 的输出与 22 项单测保持不变。

## 清单字段

| 字段 | 约束 |
| --- | --- |
| `schemaVersion` | 固定 `personal-skills.role-pack/v1`，其他值在比对前即拒绝 |
| `role` | `orca-coordinator`、`pmo`、`executor` 之一 |
| `sourceCommit` | 编译来源检出的完整 40 位提交号；非 Git 目录为 `null` |
| `profiles` | 角色引用的既有 profile，按编译顺序 |
| `skills[]` | 每项含规范 `name`、精确仓库相对路径 `path`（`skills/<category>/<name>`）、来源 `profile`、`explicitOnly`、整目录指纹 `sha256` 与入口文件指纹 `entrySha256` |
| `optionalSkills[]` | 仅 `pmo` 一条，其余角色为空 |
| `manualRestrictions[]` | `id` + `text`，文本改写视为削弱 |
| `manifestSha256` | 去掉本字段后的规范序列化的 SHA-256 |

## 确定性复现

同一技能目录与同一 `sourceCommit` 连续编译两次，输出**逐字节一致**：

- 序列化固定为 UTF-8、键排序、分隔符 `(",", ":")`、`ensure_ascii`，末尾一个换行；文件字节即该序列化。
- 技能顺序由 profile 顺序决定，profile 内按注册顺序；不包含时间戳、主机路径、用户名或环境信息。
- `sha256` 由 `skills/meta/skill-evaluator/scripts/evidence.py` 的 `skill_version()` 计算（忽略点文件、`__pycache__`、`node_modules` 与符号链接），`entrySha256` 为 `SKILL.md` 文件摘要。
- 技能内容或目录结构变化、`SKILL.md` 变化、来源 profile 变化都会改变 `manifestSha256`。

## 差异检测项

`--diff-role-pack` 把已授权基线清单与实际清单或实际技能目录逐项比对，以下 6 类任一出现即 `status="drifted"`、退出码 `1`，并在 `differences` 中按类精确分列：

| 类别 | 含义 |
| --- | --- |
| `added` | 实际侧多出基线未授权的条目（含 `optionalSkills` 由 `absent` 变为 `present`） |
| `removed` | 基线条目在实际侧缺失 |
| `drifted` | 同名条目的 `path`、`profile`、`explicitOnly`、`sha256` 或 `entrySha256` 与基线不同；两侧顶层 `profiles` 列表不同时也记一条 `{"scope":"profiles","field":"profiles","expected":[...],"actual":[...]}` |
| `duplicate_name` | 同一清单内同名技能重复出现（`side` 标明 `expected` 或 `actual`） |
| `unauthorized_resource` | 角色未获授权的技能与 profile，基线与实际两侧按同一允许集合对称检查（`side` 标明 `expected` 或 `actual`）：技能名不在角色允许集（含非 PMO 角色混入 PMO 技能）记 `{"side","name","path","role"}`；顶层 `profiles` 含非该角色 `ROLE_PACKS[role]` 允许的 profile（如 `personal`、`frontend`、`maintainer`）记 `{"side","scope":"profiles","profile","role","reason"}`；条目 `skills[].profile` 不在角色允许集或与该技能在注册表中的合法 profile（含 `project-portfolio-coordinator` 的条件登记）不符记 `{"side","scope":"skills","name","profile","role","reason"}`。基线自身越权同样拒绝，不返回 `aligned` |
| `missing_restriction` | 规范限制或基线附加限制缺失（`absent`）或文本被改写（`changed`），`side` 标明发生在哪一侧 |

规范限制（`ROLE_PACK_RESTRICTIONS[role]`）是不可削弱的基线：基线清单不能改写或覆盖它，只能追加 `id` 不冲突的附加限制；实际侧必须同时保留规范限制与基线附加限制。`optionalSkills` 由 `present` 退回 `absent` 时只输出一条 `removed`。

没有静默放行：以下情况退出码 `2`，不产生 `aligned`：文件缺失或超过 1 MiB、JSON 无法解析、嵌套过深、含重复键或 `NaN`/`Infinity` 常量、缺少字段、未知字段、`schemaVersion` 错误、字段格式不符（含任何换行或回车）、字段超过 schema 的 `maxLength`（`name`/`profile`/限制 `id` 48 字符、`path` 112 字符、限制 `text` 240 字符）、限制 `text` 仅含空白（Tab、LF、VT、FF、CR、空格、U+0085、U+00A0、U+1680、U+2000–U+200A、U+2028、U+2029、U+202F、U+205F、U+3000、U+FEFF、U+001C–U+001F）或含 CR、LF、U+0085、U+2028、U+2029、U+FEFF、U+001C–U+001F、`role` 不是字符串、编译结果自身不合契约（如技能路径超过 112 字符）、`path` 与 `name` 不一致、`pmo` 以外的角色带 `optionalSkills` 或 `pmo` 缺少该条目、`manifestSha256` 与内容不符、基线与实际 `role` 不同、未知角色、`--source-commit` 与 `--diff-role-pack` 混用、既有的 profile/技能选择参数与角色包参数混用、单值选项（`--compile-role-pack`、`--diff-role-pack`、`--role-pack-actual`、`--source-commit`）在命令行出现多于一次或任一次值为空串（含 `--role-pack-actual ""`、`--role-pack-actual=` 等写法，解析阶段即拒绝，不扫描当前目录）。参数省略时 `--role-pack-actual` 仍默认为当前仓库，显式传入 `.` 正常比对。

`sourceCommit` 变化但指纹全部一致时报告 `sourceCommitChanged=true`，仍判 `aligned`：对齐以内容指纹为准。

## 命令与纯函数

```bash
# 编译：标准输出即清单字节，可直接重定向保存
python -I -B scripts/skill_profiles.py --compile-role-pack pmo > pmo.role-pack.json
python -I -B scripts/skill_profiles.py --compile-role-pack executor --source-commit <40 位提交号>   # 仅编译可用

# 差异：实际目录默认为当前仓库，也可指定清单文件或技能目录
python -I -B scripts/skill_profiles.py --diff-role-pack pmo.role-pack.json
python -I -B scripts/skill_profiles.py --diff-role-pack pmo.role-pack.json --role-pack-actual <清单.json 或技能目录>
```

纯函数 API（`scripts/skill_profiles.py`）：

- `compile_role_pack(repo, role, *, source_commit=None)` 返回清单字典；`role_pack_bytes(manifest)` 返回可落盘字节。
- `validate_role_pack(data)` 校验单个清单，不合契约抛出 `ValueError`。
- `load_role_pack(path)` 以拒绝重复键的方式读取并校验清单文件。
- `diff_role_pack(expected, actual)`：`expected` 为基线清单字典或文件路径，`actual` 为清单字典、清单文件路径或技能目录路径（目录按基线角色现场重编译）。返回含 `status` 与 `differences` 的报告字典。

既有 `--skill`、`--profile`、`--installed`、`--exact` 的参数、输出与退出码保持不变；角色包参数与它们互斥，混用退出码 `2`。

## 与后续切片的对接

- **`G31`（仓级固定测试向量）**：在 `tests/` 中固定三类角色的清单向量，直接调用 `compile_role_pack` 与 `diff_role_pack`。向量只断言确定性输出与 6 类差异，不改动本契约；`project-portfolio-coordinator` 的 `present`/`absent` 两种场景用合成临时目录构造，不在仓库内创建该目录。`tests/**` 属 G 分区，必须与本 C 分区切片分开提交。
- **`G32` 及后续安装/分发切片**：以 `--compile-role-pack` 的输出字节作为发布清单，以 `--diff-role-pack <清单> --role-pack-actual <安装目录对应的技能源>` 做只读验收；`skill_profiles.report(..., installed=..., exact=True)` 继续负责扁平安装副本的逐技能指纹核对。
- 新角色或新技能进入最小角色包时，先修改本目录的 schema 与 `ROLE_PACKS`，再由 G 分区补固定向量。
