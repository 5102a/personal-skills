## 变更目的

关联 Issue（如有），说明可复现场景、影响、现有能力能否覆盖以及为何选择此改动。

## 变更范围

- [ ] 普通 Skill 或文档，注明风险及影响范围
- [ ] [受保护治理路径](../docs/control-partition.md)，使用独立治理 PR 与提交

## 验证回执

列出改动前确定的预期结果和应保留的行为。附修复前证据、实际命令、退出码、脱敏输出及回归结果。未执行的检查注明原因。

```bash
python3 -B scripts/gate.py --strict
python3 -B -m unittest discover -s tests -p 'test_*.py'
bash tests/test_install.sh
bash -ec 'shopt -s nullglob; for script in skills/*/*/tests/test_*.sh; do bash "$script"; done'
```

新增或重大修改 Skill 时，附[行为场景](../docs/skill-evals.md)的触发正例、近邻反例及边界例，说明客户端和实际结果。

## 使用后复验

如需要真实使用反馈，写明要复验的场景和回填的 Issue。复现或出现退化时在原 Issue 更新证据。

## 提交前核对

- [ ] 未新增检查抑制、测试跳过或未经确认的断言削弱
- [ ] 未提交个人路径、凭据、内部标识或临时产物
- [ ] 新增、重命名或删除 Skill 时已同步 README 索引
