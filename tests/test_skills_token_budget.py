#!/usr/bin/env python3
"""Deterministic offline tests for scripts/skills_token_budget.py.

Logic tests use a synthetic skill tree with injected fake encoders so they do
not depend on repository skill content or on tiktoken. CLI tests that need the
real tokenizer run against the repository and fail closed when the pinned
encoder or its local cache is unavailable. The real repository must match
the reviewed 22-skill baseline.
"""

from __future__ import annotations

import contextlib
from datetime import date, datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from catalog_names import DISPATCH, DISPATCH_DIR, EXPECTED_SKILLS, WITH_DISPATCH

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "skills_token_budget.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import skills_token_budget as budget

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CACHE_FILES = {
    "o200k_base": "fb374d419588a4632f3f557e76b4b70aebbca790",
    "cl100k_base": "9b5ad71b2ce5302211f9c61530b329a4922fc6a4",
}
ALPHA_DESC = "Alpha 技能描述"
BETA_DESC = "Beta description"
ALPHA_BODY = (
    "# Alpha\n\nRead [a](references/a.md) and `references/b.md`.\n"
    "Link to [tool](scripts/tool.py).\n\n"
    "```md\n[hidden](references/hidden.md)\n```\n"
)
BETA_BODY = "# Beta\n\nNo references here.\n"
NEW_PATH_OTHER_DESC = "Other description"
NEW_PATH_KEY = "skills/writing/fresh"
NEW_PATH_OTHER = "skills/writing/other"
# SK-2027-OKR1 G03: the reviewed S01 budget-reduction (plan A+B) and link-fix targets.
# path -> (pre-S01 description, reviewed S01 target description)
G03_DESCRIPTIONS = {
    "skills/engineering/bug-diagnostician": (
        "排查难以复现、偶发或多处都可能引起的故障，用对照实验定位根因。排除纯设计评审和原因已明确的小修。",
        "排查难复现、偶发或多因故障，对照实验定位根因；非纯设计评审与原因已明的小修。",
    ),
    "skills/engineering/complexity-reviewer": (
        "用 YAGNI 评估过度设计、复杂重构和最小兼容改法，核对共享逻辑的调用方。疑难故障定位另选。",
        "用 YAGNI 评估过度设计、复杂重构与最小兼容改法，核对共享逻辑调用方；疑难故障定位另选。",
    ),
    "skills/meta/custom-skill-creator": (
        "创建、审查或改造可跨项目复用的 Agent Skill。执行原业务另选。",
        "创建、审查或改造可跨项目复用的 Agent Skill。执行原业务另选。",
    ),
    "skills/engineering/design-reviewer": (
        "核对方案、设计与实现偏差。用户只要求评审时交付设计结论与验证建议，授权落地再实施验证。",
        "核对方案、设计与实现偏差；评审、拟案与授权落地。",
    ),
    "skills/git-workflow/fast-forward-synchronizer": (
        "仅在明确要求 Git 快进同步时使用。保护暂存、未暂存和未跟踪改动，分叉即停。",
        "仅在明确要求 Git 快进同步时用，保护未提交改动。",
    ),
    "skills/engineering/semantic-decision-optimizer": (
        "任务、编码或审阅时，识别语义判断并设计分流、组合选路、反例复核与成本对照。排除纯规则计算与常识问答。",
        "任务、编码或审阅时识别语义判断，设计分流、组合选路、反例复核与成本对照；非纯规则计算与常识问答。",
    ),
    "skills/writing/technical-proposal-writer": (
        "撰写或评审技术设计、RFC、ADR、实施计划。排除工作消息。",
        "撰写或评审技术设计、RFC、ADR、实施计划；非工作消息。",
    ),
    "skills/engineering/test-first-developer": (
        "用户要求 TDD、先写失败测试再实现，或需要逐个公开行为验证复杂规则和回归修复时使用。简单文案和纯评审无需套用。",
        "要求 TDD、先写失败测试再实现，或需逐个公开行为验证复杂规则与回归修复；简单文案和纯评审不套用。",
    ),
    "skills/frontend-qa/ui-screenshot-comparator": (
        "同状态 Web 或 Figma-Web 双截图样式验收，单图缺证则停。排除自然图。",
        "同状态 Web 或 Figma-Web 双截图样式验收；非自然图。",
    ),
    "skills/frontend-qa/web-performance-optimizer": (
        "定位和复测 Web 加载、LCP、INP、交互和包体积等性能问题。排除单纯文案改写。",
        "定位复测 Web 加载、LCP、INP、交互和包体积等性能问题；非单纯文案改写。",
    ),
    "skills/writing/workplace-writer": (
        "起草或改写工作消息、进展、评审意见。不发出，排除私人创作。",
        "起草或改写工作消息、进展、评审意见；非私人创作。",
    ),
    "skills/git-workflow/worktree-change-classifier": (
        "大型脏工作区只读分桶，核对提交范围、他人改动、排除和待审路径。",
        "大型脏工作区分桶，核对提交范围、他人改动、排除和待审路径。",
    ),
}
G03_TARGET_DESCRIPTIONS = {path: after for path, (_before, after) in G03_DESCRIPTIONS.items()}
G03_LINK_FIX = (
    "skills/meta/custom-skill-creator",
    "6. Use [the final report](assets/templates/final-report.md) to record structural results and actual behavior evidence separately.",
    "6. Use [the final report](assets/templates/final-report.md) to record structural results and actual behavior evidence separately, and follow [the output format](references/output-format.md) for the reply sections.",
)
G03_OLD_RESIDENT = {"o200k_base": 703, "cl100k_base": 906}
G03_TARGET_RESIDENT = {"o200k_base": 647, "cl100k_base": 837}
G03_LIMIT = 718
G03_MARGIN = 71
G03_EXPIRES = "2027-01-15"
G03_OLD_UNREFERENCED = ("custom-skill-creator", "references/output-format.md")
# Reviewed totals of the 21 non-dispatch skills per whole-group state; the frozen
# dispatch entry is added by the smoke test from its actual documents.
G03_SMOKE_STATES = {
    "old": {
        "descriptions": {"o200k_base": 690, "cl100k_base": 894},
        "instructions": {"o200k_base": 23305, "cl100k_base": 29119},
        "references": {"o200k_base": 80893, "cl100k_base": 102356},
        "on_demand": {"o200k_base": 104077, "cl100k_base": 131355},
        "combined": {"o200k_base": 104198, "cl100k_base": 131475},
        "max_static": 15003,
        "margin": {"dispatch": 15, "plain": 28},
        "unreferenced": True,
    },
    "target": {
        "descriptions": {"o200k_base": 634, "cl100k_base": 825},
        "instructions": {"o200k_base": 23267, "cl100k_base": 29069},
        "references": {"o200k_base": 80893, "cl100k_base": 102356},
        "on_demand": {"o200k_base": 104160, "cl100k_base": 131425},
        "combined": {"o200k_base": 104160, "cl100k_base": 131425},
        "max_static": 14995,
        "margin": {"dispatch": 71, "plain": 84},
        "unreferenced": False,
    },
}


def g03_skill_state(report, baseline, path):
    """'old', 'target' or None for one registered S01 skill inside a report."""
    skill = next(item for item in report["skills"] if item["path"] == path)
    target = baseline["transitions"][path]
    if skill["documents_sha256"] == baseline[path]:
        return "old"
    if (skill["documents_sha256"] == target["documents_sha256"]
            and skill["description_tokens"] == target["description_tokens"]):
        return "target"
    return None


def assert_exact_g03_atomic_state(case, report, baseline):
    """Fail unless all 12 registered S01 skills are pre-S01 or all are the target.

    Every partial landing (1..11 skills, a missing custom-skill-creator link fix
    included) is rejected here; returns the state name.
    """
    states = {path: g03_skill_state(report, baseline, path) for path in baseline["transitions"]}
    case.assertEqual(len(states), 12)
    observed = set(states.values())
    case.assertEqual(len(observed), 1, f"partial S01 state: {states}")
    state = observed.pop()
    case.assertIn(state, ("old", "target"), f"unreviewed S01 state: {states}")
    unreferenced = [(item["skill"], item["path"]) for item in report["unreferenced_references"]]
    if state == "old":
        case.assertEqual(report["resident_description_total"], G03_OLD_RESIDENT)
        case.assertEqual(unreferenced, [G03_OLD_UNREFERENCED])
    else:
        case.assertEqual(report["resident_description_total"], G03_TARGET_RESIDENT)
        case.assertEqual(unreferenced, [])
    return state


WRAPPER = (
    "import sys\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import skills_token_budget as module\n"
    "class FakeEncoder:\n"
    "    def __init__(self, factor):\n"
    "        self.factor = factor\n"
    "    def encode(self, text, disallowed_special=()):\n"
    "        if disallowed_special != ():\n"
    "            raise AssertionError('disallowed_special must be ()')\n"
    "        return [0] * (len(text) * self.factor)\n"
    "def fake_load():\n"
    "    encoders = {'o200k_base': FakeEncoder(1), 'cl100k_base': FakeEncoder(2)}\n"
    "    meta = {'library': 'fake', 'version': 'test', 'encodings': {}}\n"
    "    return encoders, meta\n"
    "module.load_encoders = fake_load\n"
    "raise SystemExit(module.main(sys.argv[2:]))\n"
)


def child_env(**overrides):
    env = os.environ.copy()
    env.pop("PYTHONUTF8", None)
    env.pop("PYTHONIOENCODING", None)
    env.update(overrides)
    return env


class FakeEncoder:
    def __init__(self, factor):
        self.factor = factor
        self.calls = 0

    def encode(self, text, disallowed_special=()):
        if disallowed_special != ():
            raise AssertionError("token counting must pass disallowed_special=()")
        self.calls += 1
        return [0] * (len(text) * self.factor)


def fake_encoders():
    encoders = {"o200k_base": FakeEncoder(1), "cl100k_base": FakeEncoder(2)}
    meta = {
        "library": "fake",
        "version": "test",
        "encodings": {
            "o200k_base": {"role": "primary"},
            "cl100k_base": {"role": "annotation"},
        },
    }
    return encoders, meta


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def skill_text(name, description, body=""):
    quoted = json.dumps(description, ensure_ascii=False)
    return f"---\nname: {name}\ndescription: {quoted}\n---\n{body}"


def build_fixture_repo(root):
    repo = Path(root)
    alpha_dir = repo / "skills/engineering/alpha"
    write_text(alpha_dir / "SKILL.md", skill_text("alpha", ALPHA_DESC, ALPHA_BODY))
    alpha_text = (alpha_dir / "SKILL.md").read_text(encoding="utf-8")
    alpha_refs = {
        "references/a.md": "See [c](c.md)\n",
        "references/b.md": "B body\n",
        "references/c.md": "C body\n",
        "references/orphan.md": "Orphan body\n",
        "references/hidden.md": "Hidden body\n",
        "references/notes.txt": "not markdown\n",
        "scripts/tool.py": "print('tool')\n",
    }
    for rel, content in alpha_refs.items():
        write_text(alpha_dir / rel, content)
    beta_dir = repo / "skills/writing/beta"
    write_text(beta_dir / "SKILL.md", skill_text("beta", BETA_DESC, BETA_BODY))
    beta_text = (beta_dir / "SKILL.md").read_text(encoding="utf-8")
    write_text(beta_dir / "assets/blob.txt", "asset data\n")
    return repo, alpha_text, beta_text


def run_cli(*args, env=None):
    command = [sys.executable, "-B", str(SCRIPT), *[str(arg) for arg in args]]
    return subprocess.run(
        command,
        cwd=str(ROOT),
        capture_output=True,
        creationflags=NO_WINDOW,
        env=env,
        timeout=120,
    )


def run_wrapper(*args, env=None):
    command = [sys.executable, "-B", "-c", WRAPPER, str(SCRIPTS), *[str(arg) for arg in args]]
    return subprocess.run(
        command,
        cwd=str(ROOT),
        capture_output=True,
        creationflags=NO_WINDOW,
        env=env,
        timeout=60,
    )


class TokenBudgetTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.repo, self.alpha_text, self.beta_text = build_fixture_repo(self.tmp / "repo")

    def report(self, *, max_resident=None):
        encoders, meta = fake_encoders()
        return budget.build_report(self.repo, encoders, meta, max_resident=max_resident)

    def run_main(self, argv):
        out = io.StringIO()
        err = io.StringIO()
        with patch.object(budget, "load_encoders", side_effect=fake_encoders):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = budget.main([str(arg) for arg in argv])
        return code, out.getvalue(), err.getvalue()

    def test_description_and_reference_reachability(self):
        report = self.report()
        alpha = next(skill for skill in report["skills"] if skill["name"] == "alpha")
        self.assertEqual(alpha["description_chars"], len(ALPHA_DESC))
        self.assertEqual(alpha["description_tokens"], {
            "o200k_base": len(ALPHA_DESC),
            "cl100k_base": len(ALPHA_DESC) * 2,
        })
        self.assertEqual(alpha["skill_md_tokens"], {
            "o200k_base": len(self.alpha_text),
            "cl100k_base": len(self.alpha_text) * 2,
        })
        self.assertEqual(alpha["reachable_references"], [
            "references/a.md",
            "references/b.md",
            "references/c.md",
        ])
        self.assertEqual(alpha["unreferenced_references"], [
            "references/hidden.md",
            "references/orphan.md",
        ])
        self.assertEqual([entry["path"] for entry in alpha["references"]], [
            "references/a.md",
            "references/b.md",
            "references/c.md",
            "references/hidden.md",
            "references/orphan.md",
        ])
        reachable_o = sum(
            len((self.repo / "skills/engineering/alpha" / path).read_text(encoding="utf-8"))
            for path in alpha["reachable_references"]
        )
        self.assertEqual(alpha["on_demand_total"], {
            "o200k_base": len(self.alpha_text) + reachable_o,
            "cl100k_base": (len(self.alpha_text) + reachable_o) * 2,
        })

    def test_dual_encoding_totals_are_not_mixed(self):
        report = self.report()
        self.assertEqual(report["resident_description_total"], {
            "o200k_base": len(ALPHA_DESC) + len(BETA_DESC),
            "cl100k_base": (len(ALPHA_DESC) + len(BETA_DESC)) * 2,
        })
        self.assertEqual(report["totals"]["description_tokens"], report["resident_description_total"])
        alpha_ref_total = sum(
            len((self.repo / "skills/engineering/alpha" / rel).read_text(encoding="utf-8"))
            for rel in ("references/a.md", "references/b.md", "references/c.md",
                        "references/hidden.md", "references/orphan.md")
        )
        self.assertEqual(report["totals"]["references_tokens"], {
            "o200k_base": alpha_ref_total,
            "cl100k_base": alpha_ref_total * 2,
        })
        self.assertEqual(report["totals"]["references_files"], 5)
        self.assertEqual(report["totals"]["skills_with_references"], 1)
        self.assertEqual(report["totals"]["skills_without_references"], 1)
        alpha_on_demand = report["skills"][0]["on_demand_total"]
        self.assertEqual(report["max_single_skill_static"]["o200k_base"], {
            "skill": "alpha", "tokens": alpha_on_demand["o200k_base"],
        })
        self.assertEqual(report["max_single_skill_static"]["cl100k_base"], {
            "skill": "alpha", "tokens": alpha_on_demand["cl100k_base"],
        })
        skill_md_sum = len(self.alpha_text) + len(self.beta_text)
        self.assertEqual(report["totals"]["skill_md_tokens"], {
            "o200k_base": skill_md_sum,
            "cl100k_base": skill_md_sum * 2,
        })
        self.assertEqual(report["totals"]["skill_md_plus_all_references"], {
            "o200k_base": skill_md_sum + alpha_ref_total,
            "cl100k_base": (skill_md_sum + alpha_ref_total) * 2,
        })

    def test_unreferenced_references_listing(self):
        report = self.report()
        items = {(item["skill"], item["path"]): item["tokens"] for item in report["unreferenced_references"]}
        self.assertEqual(items, {
            ("alpha", "references/hidden.md"): {
                "o200k_base": len("Hidden body\n"), "cl100k_base": len("Hidden body\n") * 2,
            },
            ("alpha", "references/orphan.md"): {
                "o200k_base": len("Orphan body\n"), "cl100k_base": len("Orphan body\n") * 2,
            },
        })
        self.assertEqual(report["totals"]["unreferenced_reference_count"], 2)

    def test_thresholds_primary_enforced_annotation_reported_only(self):
        encoders, meta = fake_encoders()
        primary_total = len(ALPHA_DESC) + len(BETA_DESC)
        passing = budget.build_report(self.repo, encoders, meta, max_resident=primary_total)
        self.assertTrue(passing["evaluation"]["primary"]["within_threshold"])
        self.assertTrue(passing["evaluation"]["primary"]["enforced"])
        self.assertFalse(passing["evaluation"]["annotation"]["within_threshold"])
        self.assertFalse(passing["evaluation"]["annotation"]["enforced"])
        self.assertEqual(passing["evaluation"]["annotation"]["value"], primary_total * 2)
        self.assertEqual(passing["thresholds"]["resident_description_max"], primary_total)
        self.assertEqual(passing["thresholds"]["resident_description_max_source"], "override:--max-resident")
        self.assertTrue(passing["evaluation"]["check_passed"])
        failing = budget.build_report(self.repo, encoders, meta, max_resident=primary_total - 1)
        self.assertFalse(failing["evaluation"]["primary"]["within_threshold"])
        self.assertFalse(failing["evaluation"]["check_passed"])
        default = budget.build_report(self.repo, encoders, meta)
        self.assertEqual(default["thresholds"]["resident_description_max"], 718)
        self.assertEqual(default["thresholds"]["resident_description_max_source"], "default")
        self.assertTrue(default["evaluation"]["primary"]["within_threshold"])
        for limit, passed in ((primary_total, True), (primary_total - 1, False)):
            code, out, err = self.run_main(["--repo", self.repo, "--json", "--max-resident", limit])
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(json.loads(out)["evaluation"]["check_passed"], passed)

    def test_check_forbids_explicit_limit(self):
        for limit in (999, 718, 1):
            with self.subTest(limit=limit):
                result = run_cli("--check", "--max-resident", limit)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b"--max-resident", result.stderr)
                self.assertIn(b"--check", result.stderr)
                self.assertEqual(result.stdout, b"")

    def transition_fixture(self, description="Original", reference="After", body="[read](references/a.md)"):
        self.repo = self.tmp / "transition"
        key = "skills/writing/sample"
        original = {"SKILL.md": skill_text("sample", "Original", "[read](references/a.md)"),
                    "references/a.md": "Before"}
        target = {"SKILL.md": skill_text("sample", description, body), "references/a.md": reference}

        def fingerprint(documents):
            return hashlib.sha256(json.dumps(documents, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

        transition = {
            "reason": "Review shorter instructions", "expires": "2099-12-31",
            "documents_sha256": fingerprint(target),
            "description_tokens": {"o200k_base": len(description), "cl100k_base": 2 * len(description)},
        }
        baseline = {key: fingerprint(original), "transitions": {key: transition}}
        return key, original, target, baseline

    def check_transition(self, key, docs, baseline, expected):
        directory = self.repo / key
        for path, content in docs.items():
            write_text(directory / path, content)
        write_text(self.repo / "tests/token-baseline.json", json.dumps(baseline))
        code, out, err = self.run_main(["--repo", self.repo, "--json", "--check"])
        self.assertEqual(code, expected, err)
        if expected == 2:
            self.assertEqual(out, "")
            self.assertIn("transition", err)
        else:
            self.assertEqual(json.loads(out)["evaluation"]["check_passed"], expected == 0)
        return err

    def test_transition_accepts_only_reviewed_states(self):
        for description, reference in (("Original", "After"), ("Short", "Before")):
            key, original, target, baseline = self.transition_fixture(description, reference)
            self.check_transition(key, original, baseline, 0)
            self.check_transition(key, target, baseline, 0)
            for field in target:
                self.check_transition(key, {**target, field: target[field] + "!"}, baseline, 1)
            (self.repo / key / "references/a.md").unlink()
            self.check_transition(key, {"SKILL.md": target["SKILL.md"]}, baseline, 1)
            for encoding in budget.ENCODINGS:
                counts = baseline["transitions"][key]["description_tokens"]
                counts[encoding] += 1
                self.check_transition(key, target, baseline, 1)
                counts[encoding] -= 1
            baseline[key] = baseline.pop("transitions")[key]["documents_sha256"]
            self.check_transition(key, target, baseline, 0)
            self.check_transition(key, original, baseline, 1)

    def test_transition_rejects_reviewed_broken_links_or_orphans(self):
        for changes in ({"body": "No link"}, {"reference": "[lost](missing.md)"}):
            key, _, target, baseline = self.transition_fixture(**changes)
            self.check_transition(key, target, baseline, 1)

    def test_transition_cannot_exceed_catalog_limit(self):
        key, _, target, baseline = self.transition_fixture("x" * 710)
        other = "skills/writing/other"
        entry = skill_text("other", "123456789")
        write_text(self.repo / other / "SKILL.md", entry)
        baseline[other] = hashlib.sha256(json.dumps({"SKILL.md": entry}).encode()).hexdigest()
        self.assertEqual(self.check_transition(key, target, baseline, 1), "")

    def test_transition_malformed_even_when_original_matches(self):
        key, original, _, baseline = self.transition_fixture()
        item = baseline["transitions"][key]
        malformed = [{}, {**item, "skip": True}, {**item, "reason": " "},
                     {**item, "expires": "2000-01-01"}, {**item, "expires": "bad"},
                     {**item, "documents_sha256": "*"}, {**item, "documents_sha256": baseline[key]},
                     {**item, "description_tokens": {}},
                     {**item, "description_tokens": {"o200k_base": True, "cl100k_base": 2}}]
        malformed.extend({k: v for k, v in item.items() if k != missing} for missing in item)
        for value in [None, [], {"*": item}, {"skills/writing/missing": item},
                      *({key: bad} for bad in malformed)]:
            with self.subTest(value=value):
                self.check_transition(key, original, {**baseline, "transitions": value}, 2)

    def fingerprint(self, documents):
        return hashlib.sha256(
            json.dumps(documents, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()

    def new_path_case(self, *, description="Fresh skill description",
                      body="[read](references/a.md)", reference="New reference body",
                      expires="2099-12-31", reason="Register the reviewed new skill path",
                      root="new_path"):
        repo = self.tmp / root
        other_doc = skill_text("other", NEW_PATH_OTHER_DESC, "No references here.\n")
        documents = {"SKILL.md": skill_text("fresh", description, body)}
        if reference is not None:
            documents["references/a.md"] = reference
        files = dict(documents)
        write_text(repo / NEW_PATH_OTHER / "SKILL.md", other_doc)
        primary_total = len(description) + len(NEW_PATH_OTHER_DESC)
        item = {
            "documents_sha256": self.fingerprint(documents),
            "directory_sha256": self.fingerprint(files),
            "description_tokens": {
                "o200k_base": len(description), "cl100k_base": 2 * len(description)},
            "resident_description_total": {
                "o200k_base": primary_total, "cl100k_base": 2 * primary_total},
            "resident_description_margin": budget.RESIDENT_DESCRIPTION_LIMIT - primary_total,
            "reference_count": len(documents) - 1,
            "reason": reason,
            "expires": expires,
        }
        baseline = {
            NEW_PATH_OTHER: self.fingerprint({"SKILL.md": other_doc}),
            "transitions": {},
            "new_path_transitions": {NEW_PATH_KEY: item},
        }
        return repo, files, item, baseline

    def write_new_path(self, repo, files):
        directory = repo / NEW_PATH_KEY
        if directory.exists():
            shutil.rmtree(directory)
        for rel, content in files.items():
            write_text(directory / rel, content)

    def check_new_path(self, repo, baseline, expected):
        write_text(repo / "tests/token-baseline.json", json.dumps(baseline))
        code, out, err = self.run_main(["--repo", repo, "--json", "--check"])
        self.assertEqual(code, expected, err)
        if expected == 2:
            self.assertEqual(out, "")
            self.assertIn("transition", err)
        else:
            self.assertEqual(json.loads(out)["evaluation"]["check_passed"], expected == 0)
        return err

    def test_new_path_transition_accepts_absent_and_exact_target(self):
        repo, files, _item, baseline = self.new_path_case()
        self.check_new_path(repo, baseline, 0)
        self.write_new_path(repo, files)
        self.check_new_path(repo, baseline, 0)

    def test_new_path_transition_rejects_third_state(self):
        repo, files, _item, baseline = self.new_path_case()
        for rel in files:
            with self.subTest(tampered=rel):
                self.write_new_path(repo, {**files, rel: files[rel] + "!"})
                self.check_new_path(repo, baseline, 1)
        self.write_new_path(repo, {**files, "scripts/tool.py": "print('tool')\n"})
        self.check_new_path(repo, baseline, 1)

    def test_new_path_transition_rejects_unregistered_paths(self):
        repo, files, _item, baseline = self.new_path_case()
        self.write_new_path(repo, files)
        self.check_new_path(repo, {k: v for k, v in baseline.items() if k != "new_path_transitions"}, 1)
        self.write_new_path(repo, {"references/a.md": "orphaned without an entry\n"})
        self.check_new_path(repo, baseline, 1)

    def test_new_path_transition_requires_complete_reachable_references(self):
        for changes in ({"body": "No link here"}, {"reference": "[lost](missing.md)"}):
            with self.subTest(changes=changes):
                repo, files, _item, baseline = self.new_path_case(**changes)
                self.write_new_path(repo, files)
                self.check_new_path(repo, baseline, 1)
        repo, files, item, baseline = self.new_path_case()
        baseline["new_path_transitions"][NEW_PATH_KEY]["reference_count"] = item["reference_count"] + 1
        self.write_new_path(repo, files)
        self.check_new_path(repo, baseline, 1)

    def test_new_path_transition_enforces_catalog_budget(self):
        for total, expected in ((718, 0), (719, 1)):
            with self.subTest(total=total):
                description = "x" * (total - len(NEW_PATH_OTHER_DESC))
                repo, files, _item, baseline = self.new_path_case(description=description)
                self.write_new_path(repo, files)
                self.check_new_path(repo, baseline, expected)
        repo, _files, _item, baseline = self.new_path_case(
            description="x" * (719 - len(NEW_PATH_OTHER_DESC)))
        self.check_new_path(repo, baseline, 1)

    def test_new_path_transition_registration_must_be_well_formed(self):
        repo, files, item, baseline = self.new_path_case()
        self.write_new_path(repo, files)
        malformed = [
            {}, {**item, "skip": True}, {**item, "reason": " "},
            {**item, "expires": "2000-01-01"}, {**item, "expires": "bad"},
            {**item, "documents_sha256": "*"}, {**item, "directory_sha256": "*"},
            {**item, "description_tokens": {}},
            {**item, "description_tokens": {"o200k_base": True, "cl100k_base": 2}},
            {**item, "resident_description_total": {}},
            {**item, "resident_description_margin": "0"},
            {**item, "resident_description_margin": item["resident_description_margin"] + 1},
            {**item, "reference_count": -1},
            {**item, "reference_count": True},
        ]
        malformed.extend({k: v for k, v in item.items() if k != missing} for missing in item)
        values = [None, [], {"*": item}, {"skills/writing/Fresh": item},
                  {"skills/writing/fresh/extra": item},
                  {NEW_PATH_KEY: item, NEW_PATH_OTHER: item},
                  *({NEW_PATH_KEY: bad} for bad in malformed)]
        for value in values:
            with self.subTest(value=value):
                self.check_new_path(repo, {**baseline, "new_path_transitions": value}, 2)

    def test_new_path_transition_rejects_symlinked_third_states(self):
        repo, _files, _item, baseline = self.new_path_case(root="symlink_dangling_root")
        os.symlink("missing-target", repo / NEW_PATH_KEY)
        self.check_new_path(repo, baseline, 1)

        repo, _files, _item, baseline = self.new_path_case(root="symlink_dir_root")
        os.symlink("other", repo / NEW_PATH_KEY)
        self.check_new_path(repo, baseline, 1)

        repo, _files, _item, baseline = self.new_path_case(root="symlink_file_root")
        write_text(repo / "payload.md", "not a skill directory\n")
        os.symlink("../../payload.md", repo / NEW_PATH_KEY)
        self.check_new_path(repo, baseline, 1)

        repo, files, _item, baseline = self.new_path_case(root="symlink_dangling_inside")
        self.write_new_path(repo, files)
        os.symlink("missing.md", repo / NEW_PATH_KEY / "extra")
        self.check_new_path(repo, baseline, 1)

        repo, files, _item, baseline = self.new_path_case(root="symlink_dir_inside")
        self.write_new_path(repo, files)
        os.symlink("../other", repo / NEW_PATH_KEY / "extra")
        self.check_new_path(repo, baseline, 1)

        repo, files, _item, baseline = self.new_path_case(root="symlink_file_inside")
        self.write_new_path(repo, files)
        write_text(repo / "payload.md", files["references/a.md"])
        (repo / NEW_PATH_KEY / "references/a.md").unlink()
        os.symlink("../../../../payload.md", repo / NEW_PATH_KEY / "references/a.md")
        self.check_new_path(repo, baseline, 1)

    def test_new_path_transition_rejects_illegal_path_keys(self):
        repo, _files, item, baseline = self.new_path_case(root="illegal_keys")
        keys = [
            "skills/engineering/a--b",
            "skills/engineering/end-",
            "skills/engineering/" + "x" * 49,
            "skills/a/-",
            "skills/unlisted/omega",
        ]
        for key in keys:
            with self.subTest(key=key):
                self.check_new_path(repo, {**baseline, "new_path_transitions": {key: item}}, 2)

    def run_new_path_check(self, repo, baseline):
        write_text(repo / "tests/token-baseline.json", json.dumps(baseline))
        code, out, err = self.run_main(["--repo", repo, "--json", "--check"])
        return code, (json.loads(out) if out else None), err

    def test_new_path_transition_rejects_unlistable_subdirectories(self):
        repo, files, _item, baseline = self.new_path_case(root="unlistable")
        self.write_new_path(repo, files)
        hidden = repo / NEW_PATH_KEY / "hidden"
        hidden.mkdir()
        os.symlink("missing.md", hidden / "dangling.md")
        self.assertEqual(self.run_new_path_check(repo, baseline)[0], 1)
        try:
            hidden.chmod(0o100)
            self.assertEqual(self.run_new_path_check(repo, baseline)[0], 1)
            hidden.chmod(0o700)
            self.assertEqual(self.run_new_path_check(repo, baseline)[0], 1)
        finally:
            hidden.chmod(0o700)
        shutil.rmtree(hidden)
        self.assertEqual(self.run_new_path_check(repo, baseline)[0], 0)

    def test_new_path_transition_rejects_symlinked_categories(self):
        for state in ("absent", "target"):
            for count in (1, 2):
                with self.subTest(state=state, count=count):
                    repo, files, _item, baseline = self.new_path_case(
                        root=f"category_{state}_{count}")
                    if state == "target":
                        self.write_new_path(repo, files)
                    if count == 2:
                        write_text(repo / "skills/engineering/extra/SKILL.md",
                                   skill_text("extra", "Extra description text"))
                    moved = []
                    for category in sorted((repo / "skills").iterdir()):
                        real = repo / f"{category.name}-real"
                        category.rename(real)
                        os.symlink(f"../{real.name}", category)
                        moved.append((category, real))
                    code, report, err = self.run_new_path_check(repo, baseline)
                    self.assertEqual(code, 1, err)
                    self.assertEqual(report["skills"], [])
                    self.assertFalse(report["evaluation"]["check_passed"])
                    for link, real in moved:
                        link.unlink()
                        real.rename(link)

    def test_new_path_transition_rejects_symlinked_skills_root(self):
        repo, _files, _item, baseline = self.new_path_case(root="skills_root_symlink")
        real = repo / "skills-real"
        (repo / "skills").rename(real)
        os.symlink("skills-real", repo / "skills")
        try:
            code, report, err = self.run_new_path_check(repo, baseline)
            self.assertEqual(code, 1, err)
            self.assertEqual(report["skills"], [])
            self.assertFalse(report["evaluation"]["check_passed"])
        finally:
            (repo / "skills").unlink()
            real.rename(repo / "skills")

    def test_new_path_transition_is_optional_and_keeps_transitions_strict(self):
        repo, _files, _item, baseline = self.new_path_case()
        self.check_new_path(repo, {k: v for k, v in baseline.items() if k != "new_path_transitions"}, 0)
        unknown = {"skills/writing/missing": {
            "documents_sha256": "0" * 64,
            "description_tokens": {"o200k_base": 1, "cl100k_base": 1},
            "reason": "Reviewed", "expires": "2099-12-31"}}
        self.check_new_path(repo, {**baseline, "transitions": unknown}, 2)
        self.check_new_path(repo, {**baseline, "transitions": {NEW_PATH_KEY: unknown["skills/writing/missing"]}}, 2)

    def test_json_schema_keys_and_determinism(self):
        report = self.report()
        self.assertEqual(set(report), {
            "schema", "methodology", "encoder", "skills", "totals",
            "resident_description_total", "max_single_skill_static",
            "unreferenced_references", "thresholds", "evaluation",
        })
        self.assertEqual(report["schema"], 1)
        skill_keys = {
            "name", "category", "path", "description_tokens", "skill_md_tokens",
            "references", "on_demand_total",
        }
        for skill in report["skills"]:
            self.assertTrue(skill_keys.issubset(skill))
            self.assertEqual(set(skill["description_tokens"]), {"o200k_base", "cl100k_base"})
            self.assertEqual(set(skill["skill_md_tokens"]), {"o200k_base", "cl100k_base"})
            self.assertEqual(set(skill["on_demand_total"]), {"o200k_base", "cl100k_base"})
            for entry in skill["references"]:
                self.assertEqual(set(entry), {"path", "tokens", "reachable"})
                self.assertEqual(set(entry["tokens"]), {"o200k_base", "cl100k_base"})
        self.assertEqual(report["methodology"]["primary_encoding"], "o200k_base")
        self.assertEqual(report["methodology"]["annotation_encoding"], "cl100k_base")
        self.assertIn("offline_requirement", report["methodology"])
        self.assertEqual(set(report["evaluation"]), {"primary", "annotation", "check_passed"})
        self.assertEqual(set(report["thresholds"]), {
            "primary_encoding", "annotation_encoding", "resident_description_max",
            "resident_description_max_source", "annotation_enforced",
        })
        first = json.dumps(self.report(), ensure_ascii=False, indent=2)
        second = json.dumps(self.report(), ensure_ascii=False, indent=2)
        self.assertEqual(first, second)

    def test_cli_json_and_summary_with_fake_encoder(self):
        code, out, err = self.run_main(["--repo", self.repo, "--json"])
        self.assertEqual((code, err), (0, ""))
        parsed = json.loads(out)
        self.assertEqual(parsed["totals"]["skill_count"], 2)
        self.assertEqual(parsed["resident_description_total"]["o200k_base"], len(ALPHA_DESC) + len(BETA_DESC))
        code, out, err = self.run_main(["--repo", self.repo])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Resident description total:", out)
        self.assertIn("Check result: PASS", out)
        self.assertIn("alpha", out)
        code, _out, _err = self.run_main(["--repo", self.repo, "--check"])
        self.assertEqual(code, 0)

    def test_cli_error_exit_codes_for_bad_input(self):
        code, out, err = self.run_main(["--repo", self.tmp / "missing"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("skills directory not found", err)
        empty = self.tmp / "empty"
        (empty / "skills").mkdir(parents=True)
        code, _out, err = self.run_main(["--repo", empty])
        self.assertEqual(code, 2)
        self.assertIn("no skills found", err)
        bad = self.tmp / "bad"
        write_text(bad / "skills/engineering/gamma/SKILL.md", "# no frontmatter\n")
        code, _out, err = self.run_main(["--repo", bad])
        self.assertEqual(code, 2)
        self.assertIn("missing YAML frontmatter", err)
        mismatch = self.tmp / "mismatch"
        write_text(mismatch / "skills/engineering/gamma/SKILL.md",
                   skill_text("delta", "Description text long enough."))
        code, _out, err = self.run_main(["--repo", mismatch])
        self.assertEqual(code, 2)
        self.assertIn("does not match directory", err)
        duplicate = self.tmp / "duplicate"
        write_text(duplicate / "skills/engineering/gamma/SKILL.md",
                   skill_text("gamma", "Description text long enough."))
        write_text(duplicate / "skills/writing/gamma/SKILL.md",
                   skill_text("gamma", "Description text long enough."))
        code, _out, err = self.run_main(["--repo", duplicate])
        self.assertEqual(code, 2)
        self.assertIn("duplicate skill name", err)
        no_desc = self.tmp / "nodesc"
        write_text(no_desc / "skills/engineering/gamma/SKILL.md", "---\nname: gamma\n---\nbody\n")
        code, _out, err = self.run_main(["--repo", no_desc])
        self.assertEqual(code, 2)
        self.assertIn("description", err)
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                self.run_main(["--repo", self.repo, "--max-resident", "-1"])
        self.assertEqual(raised.exception.code, 2)

    def test_missing_tiktoken_and_pyyaml_fail_closed(self):
        with patch.dict(sys.modules, {"tiktoken": None}):
            with self.assertRaises(budget.BudgetError) as raised:
                budget.load_encoders()
        self.assertIn("tiktoken", str(raised.exception))
        with patch.object(budget, "yaml", None):
            with self.assertRaises(budget.BudgetError) as raised:
                budget.load_encoders()
        self.assertIn("PyYAML", str(raised.exception))

    def test_check_rejects_missing_dependencies(self):
        for dependency, mock in (("tiktoken", patch.dict(sys.modules, {"tiktoken": None})),
                                 ("PyYAML", patch.object(budget, "yaml", None))):
            with self.subTest(dependency=dependency), mock:
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    self.assertEqual(budget.main(["--check", "--json"]), 2)
                self.assertEqual(out.getvalue(), "")
                self.assertIn(dependency, err.getvalue())

    def test_check_rejects_missing_or_corrupt_cache(self):
        cache = self.tmp / "missing"
        env = child_env(TIKTOKEN_CACHE_DIR=str(cache))
        res = run_cli("--check", "--json", env=env)
        self.assertEqual(res.returncode, 2)
        stderr = res.stderr.decode("utf-8", errors="strict")
        self.assertEqual(res.stdout, b"")
        self.assertIn("error:", stderr)
        self.assertTrue("cache" in stderr or "tiktoken" in stderr or "PyYAML" in stderr, stderr)
        self.assertIn("missing offline encoding files", stderr)
        for encoding, filename in CACHE_FILES.items():
            with self.subTest(encoding=encoding):
                write_text(cache / filename, "corrupted encoding data")
                res = run_cli("--check", "--json", env=env)
                self.assertEqual(res.returncode, 2)
                self.assertEqual(res.stdout, b"")
                self.assertIn(f"checksum mismatch for {encoding}", res.stderr.decode("utf-8"))
                (cache / filename).unlink()

    def test_check_requires_a_readable_unambiguous_repository_baseline(self):
        write_text(self.repo / "scripts/skills_token_budget.py", "")
        for content in (None, "{", "[]", '{"same": "a", "same": "b"}'):
            with self.subTest(content=content):
                if content is not None:
                    write_text(self.repo / "tests/token-baseline.json", content)
                code, out, err = self.run_main(["--repo", self.repo, "--check", "--json"])
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("baseline", err)

    def test_real_tokenizer_default_limit(self):
        for total, expected in ((718, 0), (719, 1)):
            with self.subTest(total=total):
                for name, count in (("one", 240), ("two", 240), ("three", total - 480)):
                    write_text(self.tmp / f"skills/engineering/{name}/SKILL.md",
                               skill_text(name, "x" + " x" * (count - 1)))
                res = run_cli("--repo", self.tmp, "--check", "--json")
                self.assertEqual(res.returncode, expected, res.stderr)
                report = json.loads(res.stdout)
                self.assertEqual(report["evaluation"]["primary"]["value"], total)
                self.assertEqual(report["evaluation"]["primary"]["margin"], 718 - total)
                self.assertEqual(report["evaluation"]["check_passed"], total == 718)
                self.assertEqual(report["thresholds"]["resident_description_max_source"], "default")

    def test_check_rejects_catalog_drift_even_at_equal_token_totals(self):
        repo = self.tmp / "catalog"
        shutil.copytree(ROOT / "skills", repo / "skills")
        baseline = repo / "tests/token-baseline.json"
        write_text(baseline, (ROOT / "tests/token-baseline.json").read_text(encoding="utf-8"))
        baseline_data = json.loads(baseline.read_text(encoding="utf-8"))
        pristine = run_cli("--repo", repo, "--check", "--json")
        self.assertEqual(pristine.returncode, 0, pristine.stderr)
        pristine_report = json.loads(pristine.stdout)
        # The whole group must be all pre-S01 or all reviewed target, never partial.
        assert_exact_g03_atomic_state(self, pristine_report, baseline_data)
        resident = pristine_report["resident_description_total"]
        entry = repo / DISPATCH_DIR.relative_to(ROOT) / "SKILL.md"
        ref = next((entry.parent / "references").glob("*.md"))
        for case, target, replacement in (
            ("description", entry, entry.read_bytes().replace(b"Coordinate Orca", b"Manage Orca")),
            ("entry", entry, entry.read_bytes() + b"\nChanged body\n"),
            ("missing entry", entry, None),
            ("broken link", ref, None),
            ("baseline", baseline, b"{}"),
        ):
            with self.subTest(case=case):
                original = target.read_bytes()
                self.assertNotEqual(original, replacement)
                try:
                    if replacement is None:
                        target.unlink()
                    else:
                        target.write_bytes(replacement)
                    res = run_cli("--repo", repo, "--check", "--json")
                    self.assertEqual(res.returncode, 1, res.stderr)
                    report = json.loads(res.stdout)
                    self.assertTrue(report["evaluation"]["primary"]["within_threshold"])
                    self.assertFalse(report["evaluation"]["check_passed"])
                    self.assertIn("baseline mismatch", res.stderr.decode("utf-8"))
                    if case != "missing entry":
                        self.assertEqual(report["resident_description_total"], resident)
                finally:
                    target.write_bytes(original)
        restored = run_cli("--repo", repo, "--check", "--json")
        self.assertEqual(restored.returncode, 0, restored.stderr)

    def test_cache_and_version_fail_closed_subprocess(self):
        fake_dir = self.tmp / "fake_tiktoken"
        fake_dir.mkdir()
        write_text(fake_dir / "tiktoken.py", '__version__ = "9.9.9"\n')
        res = run_cli("--json", env=child_env(PYTHONPATH=str(fake_dir), TIKTOKEN_CACHE_DIR=str(self.tmp / "cache")))
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, b"")
        err = res.stderr.decode("utf-8")
        self.assertIn("0.14.0", err)
        self.assertIn("9.9.9", err)
        write_text(
            fake_dir / "tiktoken.py",
            '__version__ = "0.14.0"\n'
            "def get_encoding(name):\n"
            "    raise AssertionError('encoder must not load without a verified cache')\n",
        )
        empty_cache = self.tmp / "empty_cache"
        empty_cache.mkdir()
        res = run_cli("--json", env=child_env(PYTHONPATH=str(fake_dir), TIKTOKEN_CACHE_DIR=str(empty_cache)))
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, b"")
        self.assertIn("missing", res.stderr.decode("utf-8").lower())
        self.assertIn("cache", res.stderr.decode("utf-8").lower())
        bad_cache = self.tmp / "bad_cache"
        bad_cache.mkdir()
        for cache_name in CACHE_FILES.values():
            write_text(bad_cache / cache_name, "corrupted encoding data")
        res = run_cli("--json", env=child_env(PYTHONPATH=str(fake_dir), TIKTOKEN_CACHE_DIR=str(bad_cache)))
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, b"")
        self.assertIn("checksum mismatch", res.stderr.decode("utf-8").lower())
        res = run_cli("--json", env=child_env(PYTHONPATH=str(fake_dir), TIKTOKEN_CACHE_DIR=""))
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, b"")
        self.assertIn("disabled", res.stderr.decode("utf-8").lower())

    def test_utf8_output_without_pythonutf8(self):
        repo = self.tmp / "utf8_repo"
        description = "中文技能描述用于校验输出稳定性"
        reference_text = "参考内容"
        skill = repo / "skills/engineering/zh-skill"
        write_text(skill / "SKILL.md", skill_text(
            "zh-skill", description, "No reference link here.\n",
        ))
        write_text(skill / "references/用例.md", reference_text)
        env = child_env()
        self.assertNotIn("PYTHONUTF8", env)
        self.assertNotIn("PYTHONIOENCODING", env)
        res = run_wrapper("--repo", repo, "--json", env=env)
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        text = res.stdout.decode("utf-8", errors="strict")
        parsed = json.loads(text)
        entry = parsed["skills"][0]
        self.assertEqual(entry["name"], "zh-skill")
        self.assertEqual(entry["description_chars"], len(description))
        self.assertEqual(entry["description_tokens"]["o200k_base"], len(description))
        self.assertEqual(entry["references"][0]["path"], "references/用例.md")
        self.assertEqual(entry["unreferenced_references"], ["references/用例.md"])
        res = run_wrapper("--repo", repo, env=env)
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        summary = res.stdout.decode("utf-8", errors="strict")
        self.assertIn("references/用例.md", summary)
        self.assertIn("zh-skill", summary)

    def test_scan_is_read_only(self):
        def snapshot():
            return {
                path.relative_to(self.repo).as_posix(): path.read_bytes()
                for path in sorted(self.repo.rglob("*")) if path.is_file()
            }
        before = snapshot()
        self.report()
        code, _out, _err = self.run_main(["--repo", self.repo, "--json", "--check"])
        self.assertEqual(code, 0)
        self.assertEqual(snapshot(), before)

    def test_dispatch_description_matches_reviewed_text(self):
        self.assertTrue(WITH_DISPATCH)
        entries = list((ROOT / "skills").glob(f"*/{DISPATCH}/SKILL.md"))
        expected = DISPATCH_DIR / "SKILL.md"
        self.assertEqual(entries, [expected] if WITH_DISPATCH else [])
        if WITH_DISPATCH:
            description, _, _ = budget.parse_skill_metadata(
                expected, expected.read_text(encoding="utf-8"), DISPATCH
            )
            self.assertEqual(description, "Coordinate Orca dispatch via AgentOS. Exclude assigned workers.")

    def test_real_repo_baseline_smoke(self):
        res = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), "--check", "--json"],
            cwd=str(ROOT),
            capture_output=True,
            creationflags=NO_WINDOW,
            env=child_env(),
            timeout=120,
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        report = json.loads(res.stdout.decode("utf-8"))
        self.assertEqual(report["encoder"]["version"], "0.14.0")
        baseline_data = json.loads((ROOT / "tests/token-baseline.json").read_text(encoding="utf-8"))
        state = assert_exact_g03_atomic_state(self, report, baseline_data)
        expected = G03_SMOKE_STATES[state]
        workflow = (ROOT / ".github/workflows/skill-gate.yml").read_text(encoding="utf-8")
        guide = (ROOT / "docs/skills-token-budget.md").read_text(encoding="utf-8")
        for name, filename in CACHE_FILES.items():
            digest = report["encoder"]["encodings"][name]["cache_sha256"]
            self.assertIn(f'{name}.tiktoken" -o {filename}', workflow)
            self.assertIn(f"{digest}  {filename}", workflow)
            self.assertIn(f"`{filename}` | `{digest}`", guide)
        self.assertTrue(report["evaluation"]["check_passed"])
        self.assertEqual(report["totals"]["skill_count"], 22)
        design, = [item for item in report["skills"] if item["name"] == "design-reviewer"]
        self.assertEqual(design["reachable_references"], ["references/design-version.md"])
        self.assertEqual(report["totals"]["references_files"], 64)
        self.assertEqual(report["totals"]["skills_with_references"], 14)
        descriptions = dict(expected["descriptions"])
        instructions = dict(expected["instructions"])
        references = dict(expected["references"])
        on_demand = dict(expected["on_demand"])
        combined = dict(expected["combined"])
        files = 60
        if WITH_DISPATCH:
            entry, = [item for item in report["skills"] if item["name"] == DISPATCH]
            entry_tokens = {"o200k_base": 13, "cl100k_base": 12}
            self.assertEqual(entry["description_tokens"], entry_tokens)
            descriptions = {name: descriptions[name] + entry_tokens[name] for name in budget.ENCODINGS}
            # Only the description is frozen before the implementation PR.
            # Count its new documents directly, requiring every reference to be reachable.
            text = (DISPATCH_DIR / "SKILL.md").read_text(encoding="utf-8")
            refs = [path.read_text(encoding="utf-8")
                    for path in (DISPATCH_DIR / "references").rglob("*.md") if path.is_file()]
            files += len(refs)
            encoders, _ = budget.load_encoders()
            for name, encoder in encoders.items():
                body = len(encoder.encode(text, disallowed_special=()))
                extra = sum(len(encoder.encode(ref, disallowed_special=())) for ref in refs)
                instructions[name] += body
                references[name] += extra
                on_demand[name] += body + extra
                combined[name] += body + extra
        self.assertEqual(report["totals"]["skill_count"], EXPECTED_SKILLS)
        self.assertEqual(report["resident_description_total"], descriptions)
        self.assertEqual(report["totals"]["skill_md_tokens"], instructions)
        self.assertEqual(report["totals"]["references_files"], files)
        self.assertEqual(report["totals"]["references_tokens"], references)
        self.assertEqual(report["totals"]["on_demand_total"], on_demand)
        self.assertEqual(report["totals"]["skill_md_plus_all_references"], combined)
        self.assertEqual(report["max_single_skill_static"]["o200k_base"], {
            "skill": "ui-screenshot-comparator", "tokens": expected["max_static"],
        })
        unreferenced = [{
            "skill": "custom-skill-creator",
            "path": "references/output-format.md",
            "tokens": {"o200k_base": 121, "cl100k_base": 120},
        }] if expected["unreferenced"] else []
        self.assertEqual(report["unreferenced_references"], unreferenced)
        self.assertEqual(report["evaluation"]["primary"]["value"], descriptions["o200k_base"])
        self.assertEqual(report["evaluation"]["primary"]["limit"], 718)
        self.assertEqual(report["evaluation"]["primary"]["margin"],
                         expected["margin"]["dispatch" if WITH_DISPATCH else "plain"])
        self.assertTrue(report["evaluation"]["primary"]["within_threshold"])
        self.assertTrue(report["evaluation"]["primary"]["enforced"])
        self.assertEqual(report["evaluation"]["annotation"]["value"], descriptions["cl100k_base"])
        self.assertFalse(report["evaluation"]["annotation"]["enforced"])
        check = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), "--check"],
            cwd=str(ROOT),
            capture_output=True,
            creationflags=NO_WINDOW,
            env=child_env(),
            timeout=120,
        )
        self.assertEqual(check.returncode, 0, check.stderr.decode("utf-8", "replace"))
        self.assertIn("Check result: PASS", check.stdout.decode("utf-8"))


class G03TransitionRegistrationTest(unittest.TestCase):
    """SK-2027-OKR1 G03: exact registration of the 12 reviewed S01 transitions."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.baseline = json.loads((ROOT / "tests/token-baseline.json").read_text(encoding="utf-8"))
        self.transitions = self.baseline["transitions"]

    def state_repo(self, name, states, link_fix=True):
        """Isolated copy pinned to an explicit per-path state, whatever the tree holds."""
        repo = self.tmp / name
        shutil.copytree(ROOT / "skills", repo / "skills")
        write_text(repo / "tests/token-baseline.json",
                   (ROOT / "tests/token-baseline.json").read_text(encoding="utf-8"))
        for path in G03_DESCRIPTIONS:
            self.set_state(repo, path, states.get(path, "old"), link_fix)
        return repo

    def rewrite_description(self, text, old, new):
        for old_line, new_line in (
            (f"description: {old}\n", f"description: {new}\n"),
            (f"description: {json.dumps(old, ensure_ascii=False)}\n",
             f"description: {json.dumps(new, ensure_ascii=False)}\n"),
        ):
            if old_line in text:
                return text.replace(old_line, new_line, 1)
        self.fail(f"unreviewed description form: {old!r}")

    def set_state(self, repo, path, state, link_fix=True):
        """Normalize one skill to the pre-S01 or the reviewed S01 target state."""
        skill_file = repo / path / "SKILL.md"
        text = skill_file.read_text(encoding="utf-8")
        description, _meta, _raw = budget.parse_skill_metadata(skill_file, text, Path(path).name)
        before, after = G03_DESCRIPTIONS[path]
        wanted = before if state == "old" else after
        if description != wanted:
            text = self.rewrite_description(text, description, wanted)
        if path == G03_LINK_FIX[0]:
            old_line, new_line = G03_LINK_FIX[1], G03_LINK_FIX[2]
            if state == "target" and link_fix and new_line not in text:
                self.assertIn(old_line, text)
                text = text.replace(old_line, new_line, 1)
            elif (state == "old" or not link_fix) and new_line in text:
                text = text.replace(new_line, old_line, 1)
        skill_file.write_text(text, encoding="utf-8")

    def run_check(self, repo):
        return subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), "--repo", str(repo), "--check", "--json"],
            cwd=str(ROOT), capture_output=True, creationflags=NO_WINDOW,
            env=child_env(), timeout=300,
        )

    def equal_token_variant(self, text, encoders):
        counts = {name: len(encoder.encode(text, disallowed_special=()))
                  for name, encoder in encoders.items()}
        for index, char in enumerate(text):
            for replacement in "，。、；：与非即":
                if replacement == char:
                    continue
                candidate = text[:index] + replacement + text[index + 1:]
                if {name: len(encoder.encode(candidate, disallowed_special=()))
                        for name, encoder in encoders.items()} == counts:
                    return candidate
        self.fail("no equal-token variant found")

    def test_g03_registration_is_exact_and_avoids_pinned_skills(self):
        expected = set(G03_TARGET_DESCRIPTIONS)
        self.assertEqual(len(expected), 12)
        self.assertEqual(set(self.transitions), expected)
        self.assertEqual(self.baseline.get("new_path_transitions", {}), {})
        pinned = json.loads((ROOT / ".harness/skills.json").read_text(encoding="utf-8"))["skills"]
        today = datetime.now(timezone.utc).date()
        for path, item in self.transitions.items():
            name = Path(path).name
            self.assertNotIn(name, pinned)
            self.assertNotEqual(name, DISPATCH)
            self.assertEqual(set(item), {"documents_sha256", "description_tokens", "reason", "expires"})
            self.assertRegex(item["documents_sha256"], r"\A[0-9a-f]{64}\Z")
            self.assertNotEqual(item["documents_sha256"], self.baseline[path])
            self.assertEqual(set(item["description_tokens"]), set(budget.ENCODINGS))
            self.assertTrue(all(type(n) is int and n > 0 for n in item["description_tokens"].values()))
            self.assertTrue(item["reason"].strip())
            self.assertEqual(item["expires"], G03_EXPIRES)
            expires = date.fromisoformat(item["expires"])
            self.assertEqual(expires.isoformat(), item["expires"])
            self.assertGreaterEqual(expires, today)

    def test_g03_registered_targets_total_647_within_the_limit(self):
        encoders, _meta = budget.load_encoders()
        totals = dict.fromkeys(budget.ENCODINGS, 0)
        for path in self.baseline:
            if not path.startswith("skills/"):
                continue
            if path in self.transitions:
                counts = self.transitions[path]["description_tokens"]
            else:
                skill_file = ROOT / path / "SKILL.md"
                description, _meta, _raw = budget.parse_skill_metadata(
                    skill_file, skill_file.read_text(encoding="utf-8"), Path(path).name)
                counts = {name: len(encoder.encode(description, disallowed_special=()))
                          for name, encoder in encoders.items()}
            for name in budget.ENCODINGS:
                totals[name] += counts[name]
        self.assertEqual(totals, G03_TARGET_RESIDENT)
        self.assertLessEqual(totals["o200k_base"], G03_LIMIT)
        self.assertEqual(G03_LIMIT - totals["o200k_base"], G03_MARGIN)

    def test_g03_real_dual_state_smoke_and_tamper(self):
        # Complete pre-S01 state, built explicitly instead of assumed from the tree.
        old = self.run_check(self.state_repo("old", {}))
        self.assertEqual(old.returncode, 0, old.stderr.decode("utf-8", "replace"))
        old_report = json.loads(old.stdout.decode("utf-8"))
        self.assertEqual(assert_exact_g03_atomic_state(self, old_report, self.baseline), "old")
        self.assertEqual(old_report["resident_description_total"], G03_OLD_RESIDENT)
        self.assertEqual([(item["skill"], item["path"]) for item in old_report["unreferenced_references"]],
                         [G03_OLD_UNREFERENCED])

        # Complete reviewed S01 target state.
        repo = self.state_repo("target", dict.fromkeys(G03_DESCRIPTIONS, "target"))
        landed = self.run_check(repo)
        self.assertEqual(landed.returncode, 0, landed.stderr.decode("utf-8", "replace"))
        report = json.loads(landed.stdout.decode("utf-8"))
        self.assertEqual(report["resident_description_total"], G03_TARGET_RESIDENT)
        self.assertEqual(report["evaluation"]["primary"]["margin"], G03_MARGIN)
        self.assertEqual(report["totals"]["references_files"], 64)
        self.assertEqual(report["unreferenced_references"], [])
        self.assertEqual(assert_exact_g03_atomic_state(self, report, self.baseline), "target")

        # Equal-token tampering: same description tokens, different documents.
        encoders, _meta = budget.load_encoders()
        tampered_path = "skills/engineering/bug-diagnostician"
        skill_file = repo / tampered_path / "SKILL.md"
        text = skill_file.read_text(encoding="utf-8")
        description, _meta2, _raw = budget.parse_skill_metadata(skill_file, text, "bug-diagnostician")
        variant = self.equal_token_variant(description, encoders)
        skill_file.write_text(self.rewrite_description(text, description, variant), encoding="utf-8")
        tampered = self.run_check(repo)
        self.assertEqual(tampered.returncode, 1)
        self.assertIn(tampered_path, tampered.stderr.decode("utf-8"))
        skill_file.write_text(text, encoding="utf-8")

        # Third state: neither the baseline nor the registered target.
        third = repo / "skills/writing/workplace-writer/SKILL.md"
        third_text = third.read_text(encoding="utf-8")
        third.write_text(third_text + "\n", encoding="utf-8")
        result = self.run_check(repo)
        self.assertEqual(result.returncode, 1)
        self.assertIn("skills/writing/workplace-writer", result.stderr.decode("utf-8"))
        third.write_text(third_text, encoding="utf-8")

        # Broken link inside a target-state skill.
        linked = repo / "skills/engineering/design-reviewer/SKILL.md"
        linked_text = linked.read_text(encoding="utf-8")
        self.assertIn("references/design-version.md", linked_text)
        linked.write_text(linked_text.replace("references/design-version.md", "references/absent.md", 1),
                          encoding="utf-8")
        broken = self.run_check(repo)
        self.assertEqual(broken.returncode, 1)
        self.assertIn("skills/engineering/design-reviewer", broken.stderr.decode("utf-8"))
        linked.write_text(linked_text, encoding="utf-8")

    def test_g03_missing_link_fix_is_rejected_by_the_atomic_guard(self):
        # 11 reductions landed, custom-skill-creator left without its link fix.
        repo = self.state_repo("unlinked", dict.fromkeys(G03_DESCRIPTIONS, "target"), link_fix=False)
        result = self.run_check(repo)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        report = json.loads(result.stdout.decode("utf-8"))
        self.assertEqual([(item["skill"], item["path"]) for item in report["unreferenced_references"]],
                         [G03_OLD_UNREFERENCED])
        self.assertEqual(report["totals"]["references_files"], 64)
        with self.assertRaises(AssertionError):
            assert_exact_g03_atomic_state(self, report, self.baseline)

    def test_g03_partial_landings_are_rejected_by_the_atomic_guard(self):
        encoders, meta = budget.load_encoders()
        paths = list(G03_DESCRIPTIONS)
        mixes = [dict.fromkeys(paths, "target") for _ in paths]
        for omitted, states in zip(paths, mixes):
            states[omitted] = "old"
        mixes.append({path: ("target" if index % 2 == 0 else "old") for index, path in enumerate(paths)})
        for index, states in enumerate(mixes):
            with self.subTest(mix=index):
                repo = self.state_repo(f"mix-{index}", states)
                report = budget.build_report(repo, encoders, meta)
                with self.assertRaises(AssertionError):
                    assert_exact_g03_atomic_state(self, report, self.baseline)


if __name__ == "__main__":
    unittest.main()
