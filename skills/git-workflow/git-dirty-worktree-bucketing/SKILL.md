---
name: git-dirty-worktree-bucketing
description: 在大型脏工作区（数十上百项未提交改动、禁止 git add -A）中，把改动只读分桶为「本次提交 / 交他方流程 / 必须排除」，并产出可按字面路径暂存的精确文件清单。适用于单提交 PR/MR 收口、未跟踪目录与非 ASCII 文件名混杂、或宿主增量与三方组件/实验产物混在同一工作区的场景。
---

# 脏工作区分桶：产出可执行提交清单

目标：在禁止 `git add -A` / `git add .` 的前提下，将大型脏工作区切分为**互斥且完备**的桶，落盘为 NUL 分隔清单，避免提交流程依赖临场推导导致漏提功能代码或误夹本地残留。

## 铁律

- **禁止 `git add -A` / `git add .`**；分桶阶段为纯只读分析，禁止 `reset` / `clean` / `stash`。
- **禁止按 basename（纯文件名）分桶**：这是最容易把主源码误排进排除桶的错误，必须按**显式路径语义**（目录前缀 + 路径片段）归类。
- **不擅自删除非本次创建的文件**：哪怕疑似临时垃圾，也只标进排除桶并列为待用户决定项。

## 不适用场景

- 工作区干净或仅有 1～3 个边界完全明确的改动文件时，直接按常规 `git add <file>` 处理即可，无需分桶。
- 用户明确要求丢弃全部本地修改或执行 `reset`/`clean` 时，不适用本只读分桶流程。

## 标准步骤

### 1. 读取完整文件状态

用 Git 展开未跟踪目录并保留路径的原始边界。关闭重命名检测后，重命名按旧路径删除和新路径新增分别审阅。把同一次重命名的两端放在同一桶。

```python
import os, subprocess

raw = subprocess.check_output(
    ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames"],
    cwd=REPO,
)
entries = {os.fsdecode(record[3:]): record[:2] for record in raw.split(b"\0") if record}
all_files = list(entries)
```

### 2. 按显式路径语义分桶（先排除、再他方流程、默认回落提交）

把最具体的排除规则放前面，对路径规则的默认项逐个确认任务归属，未确认的条目暂留待审：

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

### 3. 验收互斥与完备，抽查主源码误排

```python
assert not (set(ship) & set(excl) or set(ship) & set(other) or set(excl) & set(other))
assert set(ship) | set(excl) | set(other) == set(all_files)

# 抽查：凡主源码路径绝不应落入 C 桶
for probe in ("/src/main/", "/src/", "/packages/", "/apps/"):
    for x in all_files:
        if probe in x and bucket(x).startswith("C"):
            print("SUSPECT:", bucket(x), x)  # 正常应为空
```

重新读取状态，若待提交路径或暂存范围发生变化，重新审阅清单再暂存。

### 4. 落盘清单并安全暂存

把各桶的 NUL 清单写到临时目录。删除项也要保留路径。文本汇报采用可见转义，避免文件名里的换行被看成另一项。

```python
to_stage = [path for path in ship if entries[path][1:2] != b" "]
with open(ship_list, "wb") as manifest:
    manifest.write(b"".join(os.fsencode(path) + b"\0" for path in to_stage))
```

仅在用户已授权暂存时，从仓库根目录重读状态并核对待提交文件与已有暂存范围。同一文件同时有已暂存和未暂存改动、冲突状态或归属未确认时，停止自动暂存，保留现有索引并逐项确认范围。状态栏第二列为空的条目已经暂存，无需重复添加（包括已暂存删除）。清单为空时跳过 add，直接核对暂存范围。

```bash
git --literal-pathspecs add --pathspec-from-file="$ship_list" --pathspec-file-nul
git diff --cached --name-status
```

验收时核对实际暂存路径与已批准的清单及原有暂存状态。遇到计划外路径或差异时停止提交，保留索引供复核。

## 归属判断纪律

- **依据任务与来源归属源码**，未跟踪源码也要审阅，归属不明时先标为待确认。
- **测试与被测代码同批提交**，不把单测拆出导致功能失去回归保护。
- **来源不明或影响面广的归属配置**（如 `CODEOWNERS`、`owner.yml`）：先核对配置粒度（组件级 vs 文件级），不擅自修改或归类，标为待用户确认。
- **汇报口径**：报告各桶实际文件数，并单列待用户决定的垃圾清理、过程文档与归属不明项。
