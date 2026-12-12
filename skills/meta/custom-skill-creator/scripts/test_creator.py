import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import scaffold_skill
import validate_skill


class CreatorTest(unittest.TestCase):
    def test_frontmatter(self):
        for header in (
            "---\nname: sample\ndescription: unfinished",
            "---\nname: sample\nname: duplicate\ndescription: text\n---\n",
            "---\nname: sample\ndescription: {a: b}\n---\n",
        ):
            self.assertIsNotNone(validate_skill.parse_frontmatter(header)[2])

    def test_scaffold_and_validation(self):
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent) / "on"
            args = ["scaffold", str(path), "--name", "on", "--description",
                    "Create a document: accept a title and body."]
            with patch.object(sys, "argv", args):
                self.assertEqual(scaffold_skill.main(), 0)
            self.assertEqual(list(path.iterdir()), [path / "SKILL.md"])
            text = (path / "SKILL.md").read_text(encoding="utf-8")
            self.assertEqual(validate_skill.parse_frontmatter(text), ("on", args[-1], None))
            with patch.object(sys, "argv", ["validate", str(path)]):
                self.assertEqual(validate_skill.main(), 1)
                complete = "---".join(text.split("---", 2)[:2]) + (
                    "---\nCreate the requested document.\n"
                    "Do not use for editing a draft. Verify that the document includes the requested title.\n"
                )
                (path / "SKILL.md").write_text(complete, encoding="utf-8")
                self.assertEqual(validate_skill.main(), 0)

    def test_invalid_metadata_does_not_create_directory(self):
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent) / "sample"
            args = ["scaffold", str(path), "--name", "invalid name", "--description", "Description"]
            with patch.object(sys, "argv", args), self.assertRaises(SystemExit):
                scaffold_skill.main()
            self.assertFalse(path.exists())

    def test_resource_references(self):
        self.assertEqual(validate_skill.resource_links(
            "[ref](references/guide.md) and " + chr(96) + "scripts/tool.py" + chr(96)
        ), ["references/guide.md", "scripts/tool.py"])

    def test_missing_and_external_resource_references(self):
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent) / "sample"
            path.mkdir()
            (path.parent / "outside.md").touch()
            (path / "references/fake.md").mkdir(parents=True)
            text = "[outside](../outside.md) [missing](assets/missing.md) [directory](references/fake.md)\n"
            text += "~~~md\n[example](references/example.md)\n~~~\n"
            self.assertEqual(validate_skill.invalid_resource_links(path, text), [
                "../outside.md", "assets/missing.md", "references/fake.md",
            ])

    def test_sensitive_term_is_not_echoed(self):
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent) / "sample"
            term = "private-fixture-value"
            path.mkdir()
            (path / "SKILL.md").write_text(
                "---\nname: sample\ndescription: Describe the outcome clearly.\n---\n"
                "Do not use for editing. Verify the requested title.\n" + term,
                encoding="utf-8",
            )
            stdout = io.StringIO()
            with patch.object(sys, "argv", ["validate", str(path), "--forbid-term", term]):
                with contextlib.redirect_stdout(stdout):
                    self.assertEqual(validate_skill.main(), 1)
            self.assertNotIn(term, stdout.getvalue())
            self.assertEqual(json.loads(stdout.getvalue())["generic_coupling_hits"][0]["term_index"], 1)

    def test_guidance_accepts_natural_chinese_and_rejects_empty_sections(self):
        self.assertEqual(validate_skill.guidance_issues(
            "整理会议议程时不用本技能。\n检查输出，逐行核对负责人。"
        ), [])
        self.assertEqual(len(validate_skill.guidance_issues(
            "## Do Not Use When\n<!-- explain -->\n## Verification\n\n"
        )), 2)
        self.assertEqual(len(validate_skill.guidance_issues(
            "---\nname: sample\ndescription: Boundary and verification\n---\n"
        )), 2)


if __name__ == "__main__":
    unittest.main()
