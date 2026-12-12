import re
import unittest

from catalog_names import MIGRATIONS, ROOT


ROLES = {
    "auditor", "clarifier", "classifier", "comparator", "coordinator", "creator",
    "developer", "diagnostician", "evaluator", "maintainer", "optimizer", "rebaser",
    "reviewer", "synchronizer", "writer",
}


class SkillNamesTest(unittest.TestCase):
    def test_migration_is_one_to_one_and_documented(self):
        docs = (ROOT / "docs/skill-naming.md").read_text(encoding="utf-8")
        seen = set()
        for category, old, new in MIGRATIONS:
            for value in (category, old, new):
                self.assertRegex(value, r"^[a-z0-9]+(-[a-z0-9]+)*$")
            for name in (old, new):
                self.assertNotIn(name, seen)
                seen.add(name)
            self.assertIn(f"| {category} | `{old}` | `{new}` |", docs)
            folder = ROOT / "skills" / category
            self.assertNotEqual((folder / old / "SKILL.md").is_file(), (folder / new / "SKILL.md").is_file())
            self.assertIn(new.rsplit("-", 1)[-1], ROLES)

    def test_role_and_client_references(self):
        legacy = {old for _, old, _ in MIGRATIONS}
        for entry in (ROOT / "skills").glob("*/*/SKILL.md"):
            name = entry.parent.name
            if name not in legacy:
                self.assertIn(name.rsplit("-", 1)[-1], ROLES, name)
                self.assertIn("-", name)
            config = entry.parent / "agents/openai.yaml"
            if config.is_file():
                for target in re.findall(r"\$([a-z][a-z0-9-]*)", config.read_text(encoding="utf-8")):
                    self.assertEqual(target, name)
