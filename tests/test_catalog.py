import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from meta_gate import (
    CONTRACT_OR_EVAL_EXACT_PATHS,
    CONTRACT_OR_EVAL_PREFIXES,
    GOVERNANCE_EXACT_PATHS,
    GOVERNANCE_PREFIXES,
    PROTECTED_EXACT_PATHS,
    PROTECTED_PREFIXES,
)


class CatalogTest(unittest.TestCase):
    def test_readme_matches_skill_directories(self):
        skills = [p.relative_to(ROOT).as_posix() for p in (ROOT / "skills").glob("*/*/SKILL.md")]
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        entries = re.findall(r"^\|\s*\[[^\]]+\]\((skills/[^\s)]+/SKILL\.md)\)", readme, re.M)
        self.assertCountEqual(entries, skills)

    def test_skill_evaluation_cases(self):
        skills = {p.parent.name for p in (ROOT / "skills").glob("*/*/SKILL.md")}
        evaluations = (ROOT / "docs/skill-evals.md").read_text(encoding="utf-8")
        sections = re.split(r"^##[ \t]+(.+)\n", evaluations, flags=re.M)
        covered = []
        for heading, body in zip(sections[1::2], sections[2::2]):
            if heading in skills:
                cases = re.findall(r"^\| \w+ (正例|近邻反例|边界例) \| [^|]+\| [^|]+\|", body, re.M)
                self.assertCountEqual(cases, ["正例", "近邻反例", "边界例"], heading)
                covered.append(heading)
            for row in body.splitlines():
                cells = [cell.strip() for cell in row.strip("|").split("|")]
                if len(cells) == 4 and cells[0].startswith(chr(96)):
                    name = cells[0].strip(chr(96))
                    self.assertTrue(all("→" in cell and all(piece.strip() for piece in cell.split("→", 1))
                                        for cell in cells[1:]), name)
                    covered.append(name)
        self.assertCountEqual(covered, skills, f"Missing skills: {sorted(skills.difference(covered))}")

    def test_codeowners_matches_meta_gate_rules(self):
        rules = [line.split()[0] for line in (ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
        self.assertCountEqual(rules, [f"/{path}" for path in (*PROTECTED_EXACT_PATHS, *PROTECTED_PREFIXES)])

    def test_control_partition_doc_lists_every_protected_path(self):
        doc = (ROOT / "docs/control-partition.md").read_text(encoding="utf-8")
        for path in (*GOVERNANCE_EXACT_PATHS, *CONTRACT_OR_EVAL_EXACT_PATHS):
            with self.subTest(path=path):
                self.assertIn(f"`{path}`", doc)
        for prefix in (*GOVERNANCE_PREFIXES, *CONTRACT_OR_EVAL_PREFIXES):
            with self.subTest(prefix=prefix):
                self.assertIn(f"`{prefix}**`", doc)
