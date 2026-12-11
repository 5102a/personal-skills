---
name: git-dirty-worktree-bucketing
description: 在大型脏工作区（数十上百项未提交改动、禁止 git add -A）中，把改动只读分桶为「本次提交 / 交他方流程 / 必须排除」，并产出可直接 xargs git add 的精确文件清单。适用于单提交 PR/MR 收口、未跟踪目录与非 ASCII 文件名混杂、或宿主增量与三方组件/实验产物混在同一工作区的场景。
---

# 脏工作区分桶：产出可执行提交清单

目标：在禁止 `git add -A` / `git add .` 的前提下，将大型脏工作区切分为**互斥且完备**的桶，落盘为逐行文件清单，避免提交流程依赖临场推导导致漏提功能代码或误夹本地残留。

## 铁律

- **禁止 `git add -A` / `git add .`**；分桶阶段为纯只读分析，禁止 `reset` / `clean` / `stash`。
- **禁止按 basename（纯文件名）分桶**：这是最容易把主源码误排进排除桶的错误，必须按**显式路径语义**（目录前缀 + 路径片段）归类。
- **不擅自删除非本次创建的文件**：哪怕疑似临时垃圾，也只标进排除桶并列为待用户决定项。

## 不适用场景

- 工作区干净或仅有 1～3 个边界完全明确的改动文件时，直接按常规 `git add <file>` 处理即可，无需分桶。
- 用户明确要求丢弃全部本地修改或执行 `reset`/`clean` 时，不适用本只读分桶流程。

## 标准步骤

### 1. 读取全量并解码非 ASCII 文件名

Git 默认会对非 ASCII 路径做八进制转义（如 `\346\217\220...`），跳过解码会导致中文/emoji 文件静默失配或重复计数：

```python
import codecs, os, subprocess

def unesc(path: str) -> str:
    if "\\" in path:
        try:
            return codecs.escape_decode(path.encode())[0].decode("utf-8")
        except Exception:
            return path
    return path

raw = subprocess.run(
    ["git", "status", "--porcelain"],
    capture_output=True, text=True, cwd=REPO, check=True
).stdout
entries = [unesc(line[3:].strip().strip('"')) for line in raw.splitlines() if line.strip()]
```

### 2. 展开未跟踪目录为真实文件

`git status --porcelain` 中未跟踪**目录**只占 1 个条目，条目数 ≠ 文件数：

```python
def expand(entry: str, root: str) -> list[str]:
    full = os.path.join(root, entry)
    if entry.endswith("/") or os.path.isdir(full):
        return [
            os.path.relpath(os.path.join(r, f), root)
            for r, _, fs in os.walk(full)
            for f in fs
        ]
    return [entry]
```

交叉校验：`git status --porcelain --untracked-files=all | wc -l` 应与展开后的真实文件总数一致。

### 3. 按显式路径语义分桶（先排除、再他方流程、默认回落提交）

把最具体的排除规则放前面，**fallback 必须是提交桶**，这样规则未覆盖的新源码默认进入提交而不是被静默丢弃：

```python
def bucket(x: str) -> str:
    # C: 本地临时配置 / 实验产物 / 过程笔记（按当前仓库实际路径定制）
    if x.endswith((".local", ".bak")) or x.startswith(("tmp/", "generated-images/")):
        return "C_scratch"
    if x.startswith("HANDOFF_") and x.endswith(".md"):
        return "C_doc"
    # A: 走独立发版/他方流水线的子模块或 vendored SDK
    if x.startswith("vendor/") or "/third_party/" in x:
        return "A_other_pipeline"
    # B: 本次提交（单测与主源码分开计数，但必须同批提交）
    if "/src/test/" in x or "/Tests/" in x or "/__tests__/" in x:
        return "B_test"
    return "B_main"
```

### 4. 三项硬断言 + 主源码误排抽查

```python
assert not (set(ship) & set(excl)) and not (set(ship) & set(other))
assert set(ship) | set(excl) | set(other) == set(all_files)
assert all(os.path.exists(os.path.join(REPO, x)) for x in ship)

# 抽查：凡主源码路径绝不应落入 C 桶
for probe in ("/src/main/", "/src/", "/packages/", "/apps/"):
    for x in all_files:
        if probe in x and bucket(x).startswith("C"):
            print("SUSPECT:", bucket(x), x)  # 正常应为空
```

同时核对每个待提交文件确实仍被 `git status` 报为 dirty，防止清单混入幻觉路径。

### 5. 落盘清单并安全暂存

分别输出 `commit-file-list-B.txt`、`commit-exclude-list-C.txt`、`other-pipeline-list-A.txt`（均放到工作区外或临时目录，避免本身污染仓库）。

执行暂存：

```bash
xargs -a /tmp/commit-file-list-B.txt git add --
```

## 归属判断纪律

- **主源码永远进提交桶**，哪怕所在目录处于 untracked 状态。
- **测试与被测代码同批提交**，不把单测拆出导致功能失去回归保护。
- **来源不明或影响面广的归属配置**（如 `CODEOWNERS`、`owner.yml`）：先核对配置粒度（组件级 vs 文件级），不擅自修改或归类，标为待用户确认。
- **汇报口径**：同时报告「条目数」和「展开后的文件数」，并单列待用户决定的垃圾清理、过程文档与归属不明项。
