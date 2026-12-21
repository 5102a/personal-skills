# Skill Token 预算测量（KR2.2 短期基线脚本）

本页说明 `scripts/skills_token_budget.py` 的固定加载口径、精确 tokenizer 与离线缓存要求、输出结构与退出码，并记录 2026-12-21 的 21 个 Skill 基线数字。脚本只读扫描仓库，不修改任何 Skill、门禁规则或安装目录；它提供可重复的短期基线度量，不替代真实客户端加载观测。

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

缓存文件不提交到仓库；需在受控环境中预置与上表 SHA-256 一致的本地缓存。缓存文件位于系统临时目录时可能被清理，缺失时脚本按 fail-closed 报错，不会降级。

## 运行方式与退出码

```bash
python -I -B scripts/skills_token_budget.py
python -I -B scripts/skills_token_budget.py --json
python -I -B scripts/skills_token_budget.py --check
```

- `--json`：输出稳定 JSON 报告（见下节）。
- `--check`：主口径常驻 description 总量超过阈值时退出码 `1`；附注口径超限只报告，不导致 `--check` 失败。
- `--repo PATH`：只读扫描指定的仓库根（默认当前仓库），仍复用本仓库的链接语法实现。
- `--max-resident N`：仅用于测试或本地探针，覆盖主口径常驻阈值；报告的 `thresholds.resident_description_max_source` 会标明 `override:--max-resident`，不改变脚本默认阈值。

| 退出码 | 含义 |
| --- | --- |
| `0` | 测量成功；使用 `--check` 时主口径在阈值内 |
| `1` | `--check` 下主口径常驻 description 总量超过阈值 |
| `2` | 参数错误、`tiktoken`/PyYAML 不可用、版本不符、缓存缺失或校验失败、Skill 树结构错误 |

### 阈值 718 的来源与边界

默认主口径阈值 `718` 来自主线文档 `docs/SKILLS-MAINLINE-20261220.md` 的 KR2.2 中期要求（"常驻 description 总量维持在不超过 718 估算 tokens"）。本脚本只读取并比较该数值，**不修改任何既有门槛或门禁规则**；阈值变更需另立治理变更并同步文档与测试。

## `--json` 输出结构

顶层字段固定为：`schema`、`methodology`、`encoder`、`skills`、`totals`、`resident_description_total`、`max_single_skill_static`、`unreferenced_references`、`thresholds`、`evaluation`。

- `methodology`：口径说明、计数规则、编码角色、离线缓存 pin 与诚实边界。
- `encoder`：`library`、`version` 与每个编码的缓存文件 SHA-256/字节数。
- `skills[]`：每项包含 `name`、`category`、`path`、`description_chars`、`description_tokens`、`frontmatter_tokens`、`skill_md_tokens`、`references`（`path`、`tokens`、`reachable`）、`references_tokens`、`reachable_references`、`unreferenced_references`、`on_demand_total`、`directory_tokens`。
- `totals`：`skill_count`、`description_tokens`、`skill_md_tokens`、`references_files`、`references_tokens`、`on_demand_total`、`skill_md_plus_all_references`、`directory_tokens`、`unreferenced_reference_count` 等汇总。
- `resident_description_total`：常驻 description 总量（按编码分键）。
- `max_single_skill_static`：各编码下单 Skill 静态按需（`on_demand_total`）最大值及其 Skill 名。
- `unreferenced_references`：未静态可达 references 列表（`skill`、`path`、`tokens`）。
- `thresholds` / `evaluation`：阈值来源、主口径判定（`enforced: true`）与附注口径读数（`enforced: false`、`check_passed` 只取决于主口径）。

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

`tests/test_skills_token_budget.py` 使用合成 Skill 树与注入的假编码器验证：frontmatter description 解析、references 递归/行内链接/围栏代码块忽略、未引用 references 检测、双口径分键不混用、阈值判定（通过、主口径超限失败、附注超限不失败）、`--json` 结构、错误退出码、`tiktoken`/缓存缺失或校验失败的 fail-closed、清除 `PYTHONUTF8` 后含中文路径与内容的 UTF-8 输出稳定性、只读性。真实仓库 smoke 在同一文件中断言复现上表基线数字；若运行环境缺少固定 tokenizer 或缓存，则断言脚本的 fail-closed 退出码 `2` 与清晰错误信息，不以跳过代替。

## 诚实边界

- **静态估算不等于真实注入量**：本脚本只测算静态文件内容；真实客户端的按需加载率（"95% 场景只加载 SKILL.md 与必要 references"）与单次任务实际注入 token 量目前观测样本 `n=0`，仍未闭环，需要真实客户端/会话日志另立切片采集。
- **Tokenizer 覆盖面**：`tiktoken` 仅覆盖 OpenAI 编码族；其他客户端真实 tokenizer 计数可能不同，本脚本并列记录两种 OpenAI 编码以减少口径歧义，不代表所有客户端。
- **阈值来源**：718 为既有主线文档估算上限，仓库内没有其原始推导；本脚本不重新定义或放宽门槛。
- **增长趋势**：常驻增长 ≤10% 需要多个时间点的同一脚本快照，本脚本只提供单次测量能力，不构成纵向结论。
- **静态可达性局限**：未引用 references 可能仍被客户端按任务读取，静态可达集合可能低估"必要 references"；`custom-skill-creator/references/output-format.md` 即为一例，本脚本只如实单列。
- **环境依赖**：本地缓存是易失资产且不提交；缺少固定版 `tiktoken` 或校验通过的缓存的运行环境只能得到 fail-closed 错误，本切片未修改 CI 依赖安装。
- **能力等价未验证**：本脚本不改动 Skill 内容，也不证明 Skill 能力不缩水或真实行为等价；真实安装、客户端加载与实验属于另行授权范围。
