# Skill Token 预算与 CI 准入

S01 预算精简（#87）已落地并收口：22 项技能常驻描述实测 **647 / 718**（`o200k_base`，余量 **71**；附注 `cl100k_base` 为 **837**），静态引用 **64 / 64** 全部可达，[逐技能基线](../tests/token-baseline.json) 为单态基线（`transitions: {}`，无 `new_path_transitions`）。`gate` 作业在严格质量检查前执行 `python3 -I -B scripts/skills_token_budget.py --check --json`，不传阈值覆盖参数。脚本、本文及逐技能基线均属 [G 治理分区](control-partition.md)，由 `@5102a` 审查。

## 口径定义

脚本发现 `skills/<category>/<skill>/SKILL.md` 全部条目，按下列口径分别统计两种编码：

| 指标 | 定义 | 是否计入常驻预算 |
| --- | --- | --- |
| 常驻 description | `SKILL.md` YAML frontmatter 中的 `description` 标量值 | 是（模型选择 Skill 时常驻的说明文本） |
| `frontmatter_tokens` | 含 `---` 分隔行的整块 frontmatter，参考字段 | 否，仅参考 |
| `SKILL.md` | 整份 `SKILL.md`（含 frontmatter） | 否，按需加载入口 |
| `references` | 该 Skill 下 `references/**/*.md` 文件 | 否，按需读取 |
| 可达 references | 从 `SKILL.md` 出发，经仓库链接语法（`validate_skill.resource_links(..., include_inline=True)`）传递可达的 references | 并入静态按需代理 |
| 未引用 references | `references/**/*.md` 中不可从 `SKILL.md` 静态传递到达的文件 | 单列报告 |
| `on_demand_total` | `SKILL.md` + 可达 references 的 token 数 | 静态按需代理，非真实加载量 |
| `directory_tokens` | 该 Skill 目录下全部文件（含 `scripts/`、`assets/`、`tests/` 等） | 否，仅参考 |

明确不包含：系统提示、工具/函数 schema、聊天模板、客户端包装或额外注入开销、Markdown 渲染结果；不做 Unicode 归一化。token 计数规则为对 UTF-8 解码后的原始文本调用 `len(encoder.encode(text, disallowed_special=()))`。

### 双口径规则（不混用）

- **主口径**：`o200k_base`。`--check` 只按主口径判定常驻 description 总量上限。
- **附注口径**：`cl100k_base`。与主口径并列记录在报告的独立键下，只报告、不判失败，输出与 JSON 中明确标记 `enforced: false`。
- 所有 token 字段均按编码名分键（`{"o200k_base": …, "cl100k_base": …}`），不会把两种编码相加或互相替代。

## Tokenizer 版本与离线要求

- 固定使用 `tiktoken 0.14.0`；其他版本或缺失 `tiktoken` 时脚本以退出码 `2` 失败，不回退到字符估算或近似口径。
- 编码文件只从本地缓存加载，脚本**不发起网络下载**。缓存目录优先级与 tiktoken 一致：`TIKTOKEN_CACHE_DIR`、`DATA_GYM_CACHE_DIR`、系统临时目录下的 `data-gym-cache`；缓存目录变量为空视为禁用缓存并失败。
- 加载前按固定的文件名（编码 URL 的 SHA-1）与内容 SHA-256 校验，任一缺失或不匹配即以退出码 `2` 失败，绝不触发重新下载：

| 编码 | 角色 | 缓存文件名 | 内容 SHA-256 |
| --- | --- | --- | --- |
| `o200k_base` | 主口径 | `fb374d419588a4632f3f557e76b4b70aebbca790` | `446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d` |
| `cl100k_base` | 附注口径 | `9b5ad71b2ce5302211f9c61530b329a4922fc6a4` | `223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7` |

按[完整质量检查](admission-gate.md#完整质量检查)复验。CI 安装 `tiktoken==0.14.0`，在独立步骤从 `https://openaipublic.blob.core.windows.net/encodings/` 下载 `o200k_base.tiktoken` 和 `cl100k_base.tiktoken`，以上表文件名保存，逐一校验 SHA-256。下载或校验失败立即停止。文件权限设为 444，目录设为 555，再将 `TIKTOKEN_CACHE_DIR` 传给计量和仓库测试。脚本在加载前复核两份缓存。离线复验可直接指向事先校验的缓存，缓存文件不入库。

## 运行方式与退出码

```bash
python -I -B scripts/skills_token_budget.py
python -I -B scripts/skills_token_budget.py --json
python -I -B scripts/skills_token_budget.py --check
```

- `--json`：输出稳定 JSON 报告（见下节）。
- `--check`：核对主口径硬顶和文档基线。附注口径超限只报告。
- `--repo PATH`：只读扫描指定的仓库根（默认当前仓库），仍复用本仓库的链接语法实现。
- `--max-resident N`：仅在报告模式覆盖阈值。与 `--check` 同用立即退出 2，即使 N 为 718。报告的 `thresholds.resident_description_max_source` 会标明 `override:--max-resident`，不改变脚本默认阈值。

| 退出码 | 含义 |
| --- | --- |
| `0` | 测量成功，使用 `--check` 时主口径在阈值内且适用基线匹配 |
| `1` | `--check` 下主口径超限或文档基线不符 |
| `2` | 参数错误、依赖缺失、版本不符、缓存缺失或校验失败、基线缺失或解析异常、Skill 树结构错误 |

### 阈值 718 的来源与边界

主口径硬顶 `718` 来自 `docs/SKILLS-MAINLINE-20261220.md` 的 KR2.2 中期要求。718 通过预算检查，719 阻断。为预留 10% 空间，运营警戒线定为 `718 - ceil(718 × 0.10) = 646`。当前单态 `647` 已低于硬顶（余量 71），但较 646 高 1 token，按 646 监测回升。646 不触发 CI 失败，变更硬顶须另立治理变更。

### 文档基线

脚本按技能目录路径核对 `tests/token-baseline.json`。每项指纹把 `SKILL.md` 和全部 `references/**/*.md` 的相对路径映射至 UTF-8 文本，以 `json.dumps(docs, sort_keys=True, ensure_ascii=False)` 序列化，取 UTF-8 字节的 SHA-256。增删或移动入口、改描述、改正文、删除引用文档都会触发差异，即使双编码常驻总量完全相同。辅助程序和资产由其他质量检查覆盖。

`directory_sha256` 用同一序列化规则覆盖该技能目录下**全部文件**的相对路径与文本，仅供新增路径双态过渡精确比对，不参与既有单态与 `transitions` 校验。

本仓必须有可读的基线。外部 `--repo` 若包含同名预算脚本或基线，也执行核对。仅含技能树的独立样本可单测硬顶。偏差路径输出至标准错误，JSON 仍返回计量结果。检查差异时用 `--json` 查看各技能的 `path` 和 `documents_sha256`，逐一核对源文件。顶层 `transitions` 缺省或为 `{}` 时，每项只接受现有指纹。

1. **G 注册**。保留原路径的指纹（from）。在 `transitions` 下用同一完整技能路径登记目标（to）。仅允许四个字段，分别为预审的 `documents_sha256`（入口和所有引用文档的联合指纹，64 位小写十六进制，须与原值不同）、`description_tokens`（仅含 `o200k_base` 和 `cl100k_base` 两个正整数）、非空字符串 `reason` 和 `expires`（UTC 日期 YYYY-MM-DD，当天有效）。同时预审受影响的回归测试固定总量。禁止通配、跳过和从待测树生成期望值。未知技能键、结构错误或过期均退出 2，原态也不能绕过。
2. **S 落地**。只提交已审内容。目标指纹和两项描述计数必须同时匹配，引用文档须可达，资源链接须有效。仅改引用可保持常驻增量为零。第三种内容、断链、漏引用或实测主口径合计超过 718 均退出 1。附注计数用于识别目标，无总量硬顶。
3. **G 收口**。在期限内将已核实的目标指纹替换原指纹，删除该过渡项并固定新总量。复验新态通过、旧态被拒。若取消变更则恢复原态后删除过渡项。

### 新增路径双态过渡（`new_path_transitions`）

`transitions` 只覆盖**已在基线中的路径**（from → to）。新增技能路径没有 from 态，须用独立的顶层键 `new_path_transitions` 登记；两个键互不替代，`transitions` 的未知技能键、字段集与过期校验保持原样，仍然退出 `2`。

每个登记项恰好八个字段，缺一、多一或类型不符均退出 `2`：

| 字段 | 规范 |
| --- | --- |
| `documents_sha256` | 目标态 `SKILL.md` 与全部 `references/**/*.md` 的联合指纹，64 位小写十六进制 |
| `directory_sha256` | 目标态该技能目录下**全部文件**（含 `scripts/`、`assets/`、`tests/`）的联合指纹，64 位小写十六进制 |
| `description_tokens` | 目标态该技能 description 的双编码计数，仅 `o200k_base` 与 `cl100k_base`，正整数 |
| `resident_description_total` | 目标态**全仓**常驻 description 双编码总量，非负整数 |
| `resident_description_margin` | 主口径余量，须精确等于 `718 - resident_description_total.o200k_base`，非负才可放行 |
| `reference_count` | 目标态该技能 `references/**/*.md` 文件数，非负整数 |
| `reason` | 非空字符串 |
| `expires` | UTC 日期 `YYYY-MM-DD`，当天有效，早于当天即过期 |

路径键须恰好三段 `skills/<category>/<skill>`，禁止通配符、路径穿越与多段子路径；`category` 必须在受控分类白名单内（`engineering`、`frontend-qa`、`git-workflow`、`writing`、`meta`，与 `scripts/gate.py` 的 `ALLOWED_CATEGORIES` 对齐），`skill` 必须是严格 kebab-case（`[a-z0-9]+(?:-[a-z0-9]+)*`，不可双连字符、不可首尾连字符）且长度 `<= 48`（与 `validate_skill.validate_name` 对齐）。已由基线单态固定的路径不得再登记为新增路径。**非法路径键即使处于缺席态也立即退出 `2`**，例如 `skills/engineering/a--b`、`skills/engineering/end-`、49 个 `x` 的技能名、`skills/a/-`、`skills/unlisted/omega`。禁止从待测树自证：登记值必须来自 G 侧预审的目标文档，不得由被测树反推。

### 软链零容忍

计量与判定全程不跟随软链，也不把软链当普通文件或静默跳过：

- 缺席态必须**确证**该路径名下没有任何目录项（用 `os.path.lexists` 判定，悬空软链同样算存在）；登记路径本身是悬空软链、指向目录的软链或指向文件的软链，一律不是合法 absent，也不是合法 target，退出 `1`。
- 目标态扫描技能目录时用不跟随软链的遍历（`os.walk(..., followlinks=False)`）；技能根目录本身是软链、目录内存在悬空软链、目录软链，或用指向同文本的软链替换任意文件/资产，均判定为不合规第三态，退出 `1`。
- 两处遍历都带显式 `onerror` 回调：遇到不可列举的子目录（例如 `chmod 0100`）时记录遍历错误而不是静默跳过，该技能树视为**不可核验第三态**，退出 `1`；`skills[]` 的 `walk_errors` 字段如实列出这些错误。
- `skills` 顶层目录、`skills/<category>`、`skills/<category>/<skill>` 或其 `SKILL.md` 为软链时，枚举阶段即跳过且**不跟随**，该条目不进入 JSON `skills` 清单；因软链导致可计量清单为空时不再抛 `BudgetError`，而是保留空清单进入基线对比，在 `--check` 下稳定输出 JSON 并退出 `1`（真实空树、无软链时仍退出 `2`）。
- 真缺席仍退出 `0`；全部为常规文件且精确匹配 target 仍退出 `0`；常规文件内容差异仍退出 `1`。

**两态语义**：

| 状态 | 判定 | 退出码 |
| --- | --- | --- |
| absent | 该路径名下确无任何目录项（含悬空软链），且路径各层均非软链 | `0` |
| target | 路径存在且**同时**精确匹配：两个指纹、该技能双编码 description、`reference_count`、全仓双编码总量，且无未引用 references、无失效资源链接、目录内与路径各层均无软链 | `0` |

第三态一律退出 `1`：任一指纹不符、description 计数不符、全仓总量不符、引用数不符、目录内多出未登记文件、漏引用、断链、任何软链（根、目录内、悬空、目录、文件软链）、实测主口径合计超过 `718`（例如 `719`）、登记余量为负。**未登记**的新增路径仍按基线差异退出 `1`。恰好 `718` 且合规时退出 `0`。

登记项本身过期或畸形（缺字段、类型错误、`true` 冒充整数、非法日期、过期日期、通配符摘要、未知路径键、非法分类或非法技能名、与已固定路径重叠）一律退出 `2`，与树处于哪一态无关。顶层键缺省等价于 `{}`，现行单态基线（`transitions: {}`，647/718）行为完全不变。

收口同样分三步：G 登记目标 → S 只落地已审内容 → G 在期限内把目标指纹与总量写入单态基线并删除该登记项。

## `--json` 输出结构

顶层字段固定为：`schema`、`methodology`、`encoder`、`skills`、`totals`、`resident_description_total`、`max_single_skill_static`、`unreferenced_references`、`thresholds`、`evaluation`。

- `methodology`：口径说明、计数规则、编码角色、离线缓存 pin 与诚实边界。
- `encoder`：`library`、`version` 与每个编码的缓存文件 SHA-256/字节数。
- `skills[]`：每项包含 `name`、`category`、`path`、`documents_sha256`（`SKILL.md` 与全部 references 的联合指纹）、`directory_sha256`（该技能目录全部文件的联合指纹）、`description_chars`、`description_tokens`、`frontmatter_tokens`、`skill_md_tokens`、`references`（`path`、`tokens`、`reachable`）、`references_tokens`、`reachable_references`、`unreferenced_references`、`on_demand_total`、`directory_tokens`、`walk_errors`（遍历该技能目录时记录的权限或 OS 错误，正常为空列表）。
- `totals`：`skill_count`、`description_tokens`、`skill_md_tokens`、`references_files`、`references_tokens`、`on_demand_total`、`skill_md_plus_all_references`、`directory_tokens`、`unreferenced_reference_count` 等汇总。
- `resident_description_total`：常驻 description 总量（按编码分键）。
- `max_single_skill_static`：各编码下单 Skill 静态按需（`on_demand_total`）最大值及其 Skill 名。
- `unreferenced_references`：未静态可达 references 列表（`skill`、`path`、`tokens`）。
- `thresholds` / `evaluation`：阈值来源、主口径判定（`enforced: true`）与附注口径读数（`enforced: false`）。`check_passed` 记录主口径判定，使用 `--check` 时还要求适用的文档基线匹配。

## S01 收口后的单态基线（当前）

S01（#87）合入后按三步规则收口：12 项受影响技能的目标指纹已替换为单态指纹，`transitions` 清空为 `{}`，不再接受旧态（`703 / 906`）或任何部分落地。回退任一 S01 技能至旧描述、或去掉 `custom-skill-creator` 对 `references/output-format.md` 的链接，`--check` 退出 `1` 且回归单测失败。

| 项目 | `o200k_base`（主） | `cl100k_base`（附注） | 样本 |
| --- | ---: | ---: | --- |
| 常驻 description | 647 | 837 | 877 字符，2,305 字节 |
| 相对 718 余量 | 71 | −119 | 仅主口径执行硬顶 |
| 入口 | 24,077 | 30,104 | 22 份 |
| references | 87,090 | 109,987 | 64 份，涉及 14 项技能，全部静态可达 |
| 静态按需合计 | 111,167 | 140,091 | 入口与可达引用 |
| 入口及全部引用 | 111,167 | 140,091 | 86 份文档 |
| 全目录 | 477,146 | 527,783 | 225 个文件 |
| 单 Skill 静态按需最大值 | 14,995（`ui-screenshot-comparator`） | 18,703（`semantic-decision-optimizer`） | 22 Skill |
| 未引用 references | 0 | 0 | 无 |

阈值判定（默认 718）：主口径 `o200k_base` 为 `647 <= 718`，通过（余量 71）；附注口径 `cl100k_base` 为 `837`，较 718 高 119，仅作并列风险读数报告，不使 `--check` 失败。回归测试锁定该单态：`resident_description_total` 精确等于 `647 / 837`、`transitions == {}`、`new_path_transitions == {}`、`references_files == 64`、`unreferenced_references == []`。

## #74 合入后的基线

| 项目 | `o200k_base` | `cl100k_base` | 样本 |
| --- | ---: | ---: | --- |
| 常驻 description | 703 | 906 | 947 字符，2,515 字节 |
| 相对 718 余量 | 15 | −188 | 仅主口径执行硬顶 |
| 入口 | 24,084 | 30,113 | 22 份 |
| references | 85,637 | 108,117 | 63 份，涉及 13 项技能 |
| 静态按需合计 | 109,600 | 138,110 | 入口与可达引用 |
| 入口及全部引用 | 109,721 | 138,230 | 85 份文档 |
| 全目录 | 475,700 | 525,922 | 224 个文件 |

## 2026-12-21 基线数字

以下数字由本脚本在仓库 21 个 Skill 上实测复现，与同日 KR2.2 只读基线报告口径一致（frontmatter 解析、`validate_skill.resource_links(include_inline=True)` 可达性、`disallowed_special=()` 计数）：

| 项目 | `o200k_base`（主） | `cl100k_base`（附注） | 样本量 |
| --- | ---: | ---: | --- |
| 常驻 description 总量 | 690 | 894 | 21/21 Skill（description 字符 884、UTF-8 字节 2,452） |
| `SKILL.md` 合计 | 23,274 | 29,078 | 21 个文件 |
| `references` 合计 | 79,440 | 100,486 | 59 个文件（12 个 Skill 含 references，9 个自包含） |
| 静态按需合计（`SKILL.md` + 可达 references） | 102,593 | 129,444 | 21 Skill |
| 全部 `SKILL.md` + 全部 references | 102,714 | 129,564 | 21 Skill / 80 个文档 |
| 全目录合计 | 456,454 | 504,606 | 216 个文件 |
| 单 Skill 静态按需最大值 | 14,670（`ui-screenshot-comparator`） | 18,705（`semantic-decision-optimizer`） | 21 Skill |
| 未引用 references | 121 | 120 | `custom-skill-creator/references/output-format.md` |

阈值判定（默认 718）：主口径 `o200k_base` 为 `690 <= 718`，通过（余量 28）；附注口径 `cl100k_base` 为 `894`，较 718 高 176，仅作并列风险读数报告，不使 `--check` 失败。

## 测试

```bash
python -B -m unittest discover -s tests -p 'test_skills_token_budget.py'
```

合成样本检查解析、引用可达性、双编码分离、UTF-8、只读性和错误处理。真实 tokenizer 验证 718/719 边界和临时副本篡改。旧版在缓存缺失时把退出 2 当作成功，也会放行将 `Coordinate` 换为 `Manage` 的等量描述。复验时，缺依赖或缺缓存的独立负例必须得到 2，等量替换必须得到 1。真实仓库测试只接受退出 0 和匹配的双编码读数。

## 诚实边界

- **静态估算不等于真实注入量**：本脚本只测算静态文件内容；真实客户端的按需加载率（"95% 场景只加载 SKILL.md 与必要 references"）与单次任务实际注入 token 量目前观测样本 `n=0`，仍未闭环，需要真实客户端/会话日志另立切片采集。
- **Tokenizer 覆盖面**：`tiktoken` 仅覆盖 OpenAI 编码族；其他客户端真实 tokenizer 计数可能不同，本脚本并列记录两种 OpenAI 编码以减少口径歧义，不代表所有客户端。
- **阈值来源**：718 为既有主线文档估算上限，仓库内没有其原始推导；本脚本不重新定义或放宽门槛。
- **增长趋势**：常驻增长 ≤10% 需要多个时间点的同一脚本快照，本脚本只提供单次测量能力，不构成纵向结论。
- **静态可达性局限**：未引用 references 可能仍被客户端按任务读取，静态可达集合可能低估"必要 references"；当前 S01 单态下 64/64 均静态可达，但新增引用若未从 `SKILL.md` 链接仍会被单列。
- **环境依赖**：临时缓存可能被清理。任一编码文件不可用时须重新预置，CI 下载源不可用也会阻断。
- **能力等价未验证**：本脚本不改动 Skill 内容，也不证明 Skill 能力不缩水或真实行为等价；真实安装、客户端加载与实验属于另行授权范围。
