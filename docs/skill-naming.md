# Skill 命名与迁移

## 一眼看懂职责

公开入口用英文小写的“对象 + 职责名词”，用连字符连接，通常 2 至 4 个词，最长 48 字符。先写处理的对象，再用末词表达主要职责。目录、frontmatter 的 name、客户端显式引用与安装参数使用同一拼写。分类只出现于路径，名称跨分类唯一。

- 审查用 reviewer，治理体检用 auditor，运行效果评测用 evaluator。用对象区分 design-reviewer 和 complexity-reviewer。
- 协调用 coordinator，写作用 writer，创建用 creator，维护用 maintainer。其余选具体角色，如 classifier、comparator、optimizer。新职责须在评审中解释与近邻的差异，并给命名测试补充对应词。
- 不串联多个操作，不用作者名、版本号、宣传词或工具箱式泛称。仅保留读者熟悉的缩写，如 UI、JS、TS。具体方法如 TDD、YAGNI 放入描述便于匹配。
- 名称只标明主要用途。是否写入、提交、发布由任务授权决定。安装组与触发方式另行声明，不能从名字推断权限。

## 兼容迁移

下表对应 [安装器映射](../scripts/skill-names.tsv)，按分类列出旧参数和目标入口。目录切换前仍使用原名。切换后旧参数和带分类的旧路径仍可传给安装器，实际只创建新名称。客户端的显式调用、脚本内硬编码的完整路径和第三方副本需按表更新。不要同时安装两套副本。

| 分类 | 旧名 | 新名 |
| --- | --- | --- |
| engineering | `grill` | `requirements-clarifier` |
| engineering | `yagni-ladder` | `complexity-reviewer` |
| engineering | `design-audit-implement` | `design-reviewer` |
| engineering | `agent-collaboration` | `worktree-coordinator` |
| engineering | `session-coordination` | `session-coordinator` |
| engineering | `project-open-source-gate` | `open-source-maintainer` |
| engineering | `ai-native-engineering-control` | `engineering-controls-auditor` |
| frontend-qa | `js-ts-coding-guidelines` | `js-ts-reviewer` |
| frontend-qa | `browser-perf-optimization` | `web-performance-optimizer` |
| frontend-qa | `ui-screenshot-compare` | `ui-screenshot-comparator` |
| git-workflow | `single-commit-rebase` | `single-commit-rebaser` |
| git-workflow | `safe-git-fast-forward-sync` | `fast-forward-synchronizer` |
| git-workflow | `git-dirty-worktree-bucketing` | `worktree-change-classifier` |
| writing | `technical-proposal-writing` | `technical-proposal-writer` |
| writing | `work-writing-style` | `workplace-writer` |
| meta | `skill-evolution` | `skill-evaluator` |

已安装的链接不会随目录移动。先在对应检出和客户端预览，确认归属后显式卸载，再安装并回读。例如迁移共享目录中的旧 grill 链接，切换到新目录版本后运行以下命令。卸载同时检查新旧名，只移除字面目标等于本检出对应源码的链接。其他仓库、外部链接和真实目录保留。

```bash
bash scripts/install.sh --targets agents --dry-run --uninstall grill
bash scripts/install.sh --targets agents --uninstall grill
bash scripts/install.sh --targets agents requirements-clarifier
```

回退时先在新版本显式卸载对应链接，再从原版本按旧名重装。已有脚本文件名、状态目录和证据库保持原样。历史回执按原名称保留，跨名称比较时记录对应关系，不把不同名称的回执自动合并。
