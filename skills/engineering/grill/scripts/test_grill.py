#!/usr/bin/env python3
"""Contract tests for the lightweight Grill skill."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "SKILL.md"
MODE_POLICY = ROOT / "references" / "mode-policy.md"
CHALLENGE = ROOT / "references" / "challenge-protocol.md"
OUTPUT = ROOT / "references" / "output-contract.md"
TEMPLATE = ROOT / "assets" / "templates" / "decision-review.md"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def normalized(text: str) -> str:
    return " ".join(text.split())


class LightweightGrillContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.skill = read(SKILL)
        self.mode_policy = read(MODE_POLICY)
        self.challenge = read(CHALLENGE)
        self.output = read(OUTPUT)

    def test_skill_routes_three_cost_modes(self) -> None:
        for mode in ("Fast", "Standard", "Deep"):
            self.assertIn(mode, self.skill)
            self.assertIn(mode, self.mode_policy)

    def test_fast_mode_has_no_subagent_tax(self) -> None:
        self.assertIn("Do not spawn a subagent", self.mode_policy)
        self.assertIn("zero-decision exit", self.skill)

    def test_agent_challenge_is_risk_triggered_and_bounded(self) -> None:
        self.assertNotIn("Use one fresh subagent", self.skill)
        self.assertIn("at most one fresh subagent", self.mode_policy)
        self.assertIn("at most one revision pass", self.challenge)

    def test_review_batches_same_layer_decisions(self) -> None:
        self.assertIn("up to five", self.output)
        self.assertIn("strict one-by-one", self.output)
        self.assertIn("Do not ask for confirmation", self.output)

    def test_progressive_disclosure_and_template_exist(self) -> None:
        for path in (MODE_POLICY, CHALLENGE, OUTPUT, TEMPLATE):
            self.assertTrue(path.exists(), f"missing routed resource: {path}")
        self.assertLessEqual(len(self.skill.splitlines()), 180)

    def test_grill_only_remains_read_only(self) -> None:
        self.assertIn("Do not write files or implement", self.skill)
        self.assertIn("Silence is never approval", self.output)

    def test_modes_have_bounded_user_interaction(self) -> None:
        mode_policy = normalized(self.mode_policy)
        for phrase in (
            "Fast**: zero-decision exit or one question turn",
            "Standard**: one decision batch",
            "Deep**: at most two dependency-ordered decision batches",
            "return only the changed item",
        ):
            self.assertIn(phrase, mode_policy)


if __name__ == "__main__":
    unittest.main(verbosity=2)
