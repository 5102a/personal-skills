# Control Partition & Risk Routing

本文件定义 `personal-skills` 仓库的**受保护内核边界**、**可替换黑盒边界**、**风险路由**与 **Red/Green/Dispute 薄契约**。

## 1. 受保护状态内核与门禁路径（Owner: `@5102a`）

以下路径决定质量标尺、防改闸元门禁、CI 权限边界与宿主机安装安全，均受 [`.github/CODEOWNERS`](../.github/CODEOWNERS) 保护：

- `scripts/gate.py` — 质量准入与单测总门禁
- `scripts/meta_gate.py` — 防改闸 / 防抑制 / 防削弱断言元门禁
- `scripts/install.sh` — 宿主机软链安装与卸载脚本（触及 `~/.*/skills` 状态）
- `skills/meta/custom-skill-creator/scripts/validate_skill.py` — 创建器和门禁共用的结构校验
- `tests/**` — 仓库级门禁与安装器回归测试
- `.github/workflows/**` — CI 流水线与权限配置
- `.github/CODEOWNERS` — 所有权边界
- `docs/admission-gate.md`、`docs/control-partition.md` — 门禁与分区规范
- `LICENSE`、`SECURITY.md` — 许可与安全报告政策

**硬规则**：上述路径的改动必须与业务 Skill 改动分开提交并分别开 PR，使用治理提交前缀（`chore(harness):` / `ci:` / `build(gate):`）并经维护者确认。PR 的元门禁以目标分支版本运行，比较 PR 实际 base 和 head。候选变更仍由质量门禁与回归测试验证。

## 2. 可替换黑盒边界

以下路径属于可独立演进、可整块替换或回滚的黑盒范围：

- `skills/<category>/<skill-name>/**` — 单个 Skill 的指令、参考文档、模板、辅助脚本与单测，受保护的共用校验脚本除外
- `README.md` 中的 Skill 索引条目与使用说明

## 3. 风险路由表

| 风险等级 | 变更范围 | 必需本地验证 | 必需治理约束 |
| --- | --- | --- | --- |
| **Low** | 单 Skill 文档/模板、`README.md` | `python3 -B scripts/gate.py --strict` | 常规 PR 审查 |
| **Medium** | Skill 可执行脚本、测试、依赖清单 | `python3 -B scripts/gate.py --strict` + `meta_gate.py` | 禁止新增抑制/跳过注释或净减少断言 |
| **High** | 受保护门禁、CI、CODEOWNERS、`install.sh` | `gate.py --strict` + `meta_gate.py` + 实测探针 | 独立治理 PR 与提交 + `@5102a` 审批 |

## 4. Red / Green / Dispute 薄契约

- **Red**：修 Bug 或改脚本契约前，先给出可复现失败命令/用例。
- **Green**：仅以真实执行的命令、退出码与关键输出作为通过凭据；禁止为了变绿而修改受保护门禁或削弱测试。
- **Dispute**：若认为既有门禁规则或测试断言本身有误，先提 Issue/PR 说明争议点并等维护者裁决，不私自绕过。
