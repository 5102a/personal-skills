# 固定版本安装与恢复

从[任务表](../README.zh-CN.md#按任务选择)选一个入口。下面用 `open-source-maintainer` 演示。只想检查目录时直接跳到[只读核验](#只读核验)。安装和卸载会改变本机的技能目录，先确认没有其他进程在更新它。

## 固定一个提交

在 Bash 中准备一个全新目录。需要 Git、Python 3.12 和 PyYAML 6.0.3（建议在虚拟环境运行 `python -m pip install PyYAML==6.0.3`）。仅在确认仓库和提交可信后运行其中的脚本。

```bash
git clone -c core.autocrlf=false --no-checkout https://github.com/5102a/personal-skills.git skills-pin
cd skills-pin
pin=$(git rev-parse --verify 'origin/main^{commit}')
git log -1 --format='%H %s' "$pin"
```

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
bash scripts/install.sh --dry-run --targets agents "$name"
bash scripts/install.sh --targets agents "$name"
test -L "$dest/$name" && test "$dest/$name" -ef "skills/engineering/$name"
```

遇到 `[preserve]` 或 `Skip unknown skill` 时停止并查明来源，即使退出码是 0 也不能认定安装成功。重复安装同一链接应显示 `[skip]`。检查所有客户端来源，避免重复启用。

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

失败后先检查实际目录，判断哪些步骤已生效。不要直接重试整批安装。

- **复制中断或内容损坏**。确认副本归属后，将该副本移到扫描目录外保留。从同一干净检出重新复制，再用 `--installed` 核对原指纹。可先在临时目录运行[故障样例](../CONTRIBUTING.md#复现单技能副本损坏)。
- **链接安装中断**。逐项检查实际链接。已正确链接的项目无需处理。确认缺失的项目可以按名补装。修复后重新[验收客户端](../README.zh-CN.md#验收客户端)。
- **卸载链接**。从原检出执行下列步骤。先看预览，确认每个待移除的链接都属于本次安装再继续。独立副本由使用者移出扫描目录，安装器不会删除它。

```bash
name=open-source-maintainer
dest="$HOME/.agents/skills"
bash scripts/install.sh --dry-run --uninstall --targets agents "$name"
bash scripts/install.sh --uninstall --targets agents "$name"
test ! -L "$dest/$name" && test ! -e "$dest/$name"
```

只需停用时到此为止，重新扫描确认入口已消失。若目录已搬迁或链接失效，先用 `ls -ld "$dest/$name"` 和 `readlink "$dest/$name"` 比对原记录。可恢复原检出路径后再预览卸载。目标不同、归属不明或是普通目录时保留原物，避免覆盖、递归删除或在同一目录合并复制。

## 客户端差异

安装器的 `--targets` 只决定写到哪里。下表列出文档或脚本声明，具体安装仍需在目标客户端验收。

| 客户端 | 目录和调用限制 |
| --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | 用户级可用 `agents`。同时检查项目的 `.agents/skills`。两个手动 Git 技能在 `agents/openai.yaml` 中声明 `allow_implicit_invocation: false`。 |
| [Claude Code](https://code.claude.com/docs/en/skills) | `claude` 写入 `~/.claude/skills`。两个手动入口在前置元数据中声明 `disable-model-invocation: true`。 |
| [OpenCode](https://opencode.ai/docs/skills/) | 兼容目录包括 `~/.agents/skills` 与 `~/.claude/skills`。避免重复安装，核实手动限制后再启用 Git 写操作入口。 |
| 其他布局 | `codex` 和 `trae` 分别写入 `~/.codex/skills` 和 `~/.trae/skills`。先核对本机版本实际扫描路径及调用策略。 |

无法确认手动限制时只装所需的非 Git 写操作技能。按[行为评测](skill-evals.md)分别记录描述选路、实际加载和执行结果。没有客户端轨迹时记加载未知，点名成功只说明该次显式调用的结果。
