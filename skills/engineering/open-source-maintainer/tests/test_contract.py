"""Catch broken guidance that a syntax or link check alone cannot exercise."""

from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT / "references"
sys.path.insert(0, str(ROOT / "scripts"))
from assess import assess


class GuideTests(unittest.TestCase):
    def test_documented_snapshot_works_and_points_to_real_guides(self):
        guide = (GUIDES / "project-assessment.md").read_text(encoding="utf8")
        example = re.search(r"```json\n(.+?)\n```", guide, re.S)
        self.assertIsNotNone(example)
        with tempfile.TemporaryDirectory() as work:
            snapshot = Path(work) / "facts.json"
            snapshot.write_text(example[1], encoding="utf8")
            args = dict(re.findall(r"--(project|branch|revision) (\S+)", guide))
            report = assess(Path(work).resolve(), snapshot.resolve(), **args)
        self.assertEqual(report["snapshot"]["ci"]["job_seconds"], 60)
        self.assertIn("review_capacity", [note["code"] for note in report["follow_up"]])
        for note in report["follow_up"]:
            self.assertTrue((GUIDES / (note["guide"] + ".md")).is_file())

    def test_entry_keeps_release_gate_reachable(self):
        entry = (ROOT / "SKILL.md").read_text(encoding="utf8")
        self.assertIn("references/open-source-readiness.md", entry)
        self.assertIn("NO-GO", entry)
        gate = (GUIDES / "open-source-readiness.md").read_text(encoding="utf8")
        names = set(re.findall(r"^\| ([^|\n]+?) \|", gate, re.M))
        required = {
            "许可证与版权", "第三方依赖", "历史与当前敏感信息", "路径、主机与设备标识",
            "数据与隐私", "安全策略", "公开 API 与配置", "构建与测试复现",
            "发布产物与 SBOM", "CI 与分支保护", "开源治理文档", "品牌、商标与资产",
            "仓库公开设置与回滚", "生产内容隔离",
        }
        self.assertFalse(required - names, required - names)
        self.assertRegex(gate, r"扫描范围被截断[^\n]*NO-GO")
        self.assertIn("open-source-readiness.md", (GUIDES / "release.md").read_text(encoding="utf8"))


if __name__ == "__main__":
    unittest.main()
