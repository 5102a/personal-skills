from datetime import date, timedelta
import json
import ast
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

GATE = Path(__file__).resolve().parents[1] / "scripts" / "meta_gate.py"
sys.path.insert(0, str(GATE.parent))
import meta_gate


class MetaGateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.env = {
            **{key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")},
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "core.hooksPath", str(self.repo / "no-hooks"))
        for path in ("skills/demo/tests/test_example.py", "scripts/install.sh", "LICENSE", "SECURITY.md", "tests/test_gate.py"):
            self.write(path, "assert result == 1\n")
        self.write("scripts/meta_gate.py", "VALUE = 1\n")
        self.write_allowlist([])
        self.base = self.commit("Initial")

    def make_allowlist_entry(self, path, state="approved", added=None, expires="AUTO", **overrides):
        today = date.today()
        entry = {
            "path": path,
            "state": state,
            "reviewer": "@5102a",
            "reason": "Requires bash-specific behavior for test fixture.",
            "review": "Maintainer semantic review with isolated temp probe and red check.",
            "review_ref": "fixture-review",
            "added": added if added is not None else today.isoformat(),
            "expires": (
                ((today + timedelta(days=15)).isoformat() if state == "pending" else None)
                if expires == "AUTO"
                else expires
            ),
        }
        entry.update(overrides)
        return entry

    def write_allowlist(self, entries):
        self.write(
            meta_gate.SHELL_TEST_ALLOWLIST_PATH,
            json.dumps({"schema": 1, "entries": entries}, ensure_ascii=False, indent=2) + "\n",
        )

    def allow_shell_tests(self, *paths, state="pending"):
        self.write_allowlist([self.make_allowlist_entry(path, state=state) for path in paths])
        return self.commit("chore(harness): allow shell test fixture")

    def rules_report(self, base=None, head="HEAD", branch="fix/test-case"):
        result = subprocess.run(
            [sys.executable, "-B", str(GATE), "--repo", str(self.repo),
             "--base", base or self.base, "--head", head, "--json"],
            env={**self.env, "PR_HEAD_REF": branch}, capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return result.returncode, json.loads(result.stdout)

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.repo, env=self.env, text=True
        ).strip()

    def write(self, path, content):
        destination = self.repo / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")

    def commit(self, subject):
        self.git("add", "-A")
        self.git("commit", "-qm", subject)
        return self.git("rev-parse", "HEAD")

    def rules(self, base=None, head="HEAD", branch="fix/test-case"):
        result = subprocess.run(
            [sys.executable, "-B", str(GATE), "--repo", str(self.repo),
             "--base", base or self.base, "--head", head, "--json"],
            env={**self.env, "PR_HEAD_REF": branch}, capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return {violation["rule"] for violation in json.loads(result.stdout)["violations"]}

    def test_pr_branch_is_the_unmodified_short_name(self):
        for branch in ("fix/relay-reconnect", "docs/v2", "ci/branch-checks", "feat/2fa"):
            with self.subTest(branch=branch):
                self.assertEqual(self.rules(branch=branch), set())
        for branch in ("", "main", "fix/", "/x", "fix/123", "fix/1-2", "fix/x/y",
                       "fix//x", "fix/x--y", "fix/-x", "fix/x-", "fix/x_y", "fix/X",
                       "fix/x y", "fix/中文", "fix／x", "user/x", "tool/docs/x",
                       "origin/fix/x", "refs/heads/fix/x", "fix/x\n"):
            with self.subTest(branch=branch):
                self.assertEqual(self.rules(branch=branch), {"invalid_branch"})

    def test_every_non_merge_title_including_empty_and_multiline(self):
        self.git("commit", "--allow-empty", "-qm", "feat(api)!: 添加入口")
        self.git("commit", "--allow-empty", "-qm", "fix!: change path")
        self.assertEqual(self.rules(), set())
        start = self.git("rev-parse", "HEAD")
        for bad in ("", "Merge topic", "unknown: text", "fix(): text", "fix(  ): text",
                    "Fix: text", "fix:text", "docs:   ", "docs: \nbody", "docs:  extra space"):
            with self.subTest(title=bad):
                self.git("commit", "-q", "--allow-empty", "--allow-empty-message", "--cleanup=verbatim", "-m", bad)
                self.assertEqual(self.rules(start), {"invalid_commit_title"})
                start = self.git("rev-parse", "HEAD")
        self.git("commit", "--allow-empty", "-qm", "docs: valid final title")
        self.assertEqual(self.rules(), {"invalid_commit_title"})
        self.assertEqual(self.rules(start), set())

    def test_real_merge_does_not_hide_a_bad_parent(self):
        self.git("checkout", "-qb", "topic")
        self.git("commit", "--allow-empty", "-qm", "bad subject")
        self.git("checkout", "-q", "--detach", self.base)
        self.git("merge", "--no-ff", "-qm", "Merge topic", "topic")
        self.assertEqual(self.rules(), {"invalid_commit_title"})

    def test_normal_breaking_title_cannot_authorize_governance(self):
        self.write("scripts/install.sh", "Changed\n")
        self.commit("ci!: change installer")
        self.assertEqual(self.rules(), {"protected_path_modified"})

    def test_missing_base_fails_closed(self):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(GATE), "--repo", str(self.repo), "--base", "missing-base"],
            env={**self.env, "PR_HEAD_REF": "docs/test"}, capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("META-GATE ERROR", result.stderr)

    def test_deleted_test_counted_against_its_own_path(self):
        self.write("skills/demo/notes.md", "Notes\n")
        (self.repo / "skills/demo/tests/test_example.py").unlink()
        self.commit("fix: remove fixture")
        self.assertEqual(self.rules(), {"net_assertion_decrease"})

    def test_protected_paths_and_rename_source(self):
        for path in ("scripts/install.sh", "LICENSE", "SECURITY.md", "tests/test_gate.py"):
            with self.subTest(path=path):
                base = self.git("rev-parse", "HEAD")
                (self.repo / path).rename(self.repo / (Path(path).name + ".moved"))
                self.commit("fix: move file")
                self.assertIn("protected_path_modified", self.rules(base))

    def test_renaming_test_out_of_collection_counts_as_removal(self):
        (self.repo / "skills/demo/tests/test_example.py").rename(self.repo / "skills/demo/helper.py")
        self.commit("fix: move fixture")
        self.assertEqual(self.rules(), {"net_assertion_decrease"})

    def test_renaming_test_to_undiscovered_helper_counts_as_removal(self):
        source = self.repo / "skills/demo/tests/test_example.py"
        original = source
        for filename in ("helper.py", "example.txt"):
            with self.subTest(filename=filename):
                destination = original.with_name(filename)
                source.rename(destination)
                self.commit("fix: move fixture")
                self.assertEqual(self.rules(), {"net_assertion_decrease"})
                source = destination

    def test_moving_test_below_an_uncollected_directory_is_a_removal(self):
        source = self.repo / "skills/demo/tests/test_example.py"
        folder = source.parent / "not_a_package"
        folder.mkdir()
        source.rename(folder / source.name)
        self.commit("test: move outside discovery")
        self.assertEqual(self.rules(), {"net_assertion_decrease"})

    def test_renaming_test_within_collection_preserves_assertions(self):
        (self.repo / "skills/demo/tests/test_example.py").rename(self.repo / "skills/demo/tests/test_moved.py")
        self.commit("fix: move fixture")
        self.assertEqual(self.rules(), set())

    def test_local_pr_recipe_matches_the_trusted_workflow_step(self):
        root = GATE.parents[1]
        workflow = yaml.safe_load((root / ".github/workflows/skill-gate.yml").read_text(encoding="utf-8"))
        steps = workflow["jobs"]["gate"]["steps"]
        step, = [item for item in steps if "PR_BASE_SHA" in item.get("env", {})]
        self.assertEqual(step["if"], "github.event_name == 'pull_request'")
        self.assertEqual(step["env"]["PR_BASE_SHA"], "${{ github.event.pull_request.base.sha }}")
        self.assertEqual(step["env"]["PR_HEAD_SHA"], "${{ github.event.pull_request.head.sha }}")
        self.assertEqual(step["env"]["PR_HEAD_REF"], "${{ github.event.pull_request.head.ref }}")
        self.assertNotIn("${{", step["run"])
        install = next(item for item in steps if "pip install" in item.get("run", ""))
        self.assertLess(steps.index(step), steps.index(install))
        self.assertFalse(step.get("continue-on-error", False))
        commands = step["run"].strip()
        self.assertIn('git show "$PR_BASE_SHA:scripts/meta_gate.py" > "$base_gate"', commands)
        self.assertIn('python3 -I -B "$base_gate"', commands)
        self.assertIn('--base "$PR_BASE_SHA" --head "$PR_HEAD_SHA"', commands)
        self.assertNotIn("--allow-governance", commands)
        guide = (root / "docs/admission-gate.md").read_text(encoding="utf-8")
        self.assertIn(f"\n{commands}\n", guide)
        self.assertLess(guide.index(commands), guide.index("pip install"))
        checks = [item["run"].strip() for item in steps[steps.index(install):] if "run" in item]
        local_block = "\n".join(["(", "set -euo pipefail", *checks, ")"])
        self.assertIn(f"\n{local_block}\n", guide)

    def test_governance_prefix_does_not_allow_mixed_skill_changes(self):
        self.write("scripts/install.sh", "Changed\n")
        self.write("skills/demo/SKILL.md", "Added\n")
        self.commit("chore(harness): mixed change")
        self.assertIn("mixed_governance_and_skills", self.rules())

    def test_token_budget_controls_are_governance_only(self):
        for path in ("scripts/skills_token_budget.py", "docs/skills-token-budget.md",
                     "tests/token-baseline.json"):
            with self.subTest(path=path):
                self.assertTrue(meta_gate.is_governance_path(path))
                self.assertFalse(meta_gate.is_contract_or_eval_path(path))
                base = self.git("rev-parse", "HEAD")
                self.write(path, "{}\n")
                self.commit("fix: replace budget control")
                self.assertEqual(self.rules(base), {"protected_path_modified"})

    def test_rollback_controls_are_governance_only(self):
        for path in ("scripts/rollback_drill.py", "docs/install.md"):
            with self.subTest(path=path):
                self.assertTrue(meta_gate.is_governance_path(path))
                self.assertFalse(meta_gate.is_contract_or_eval_path(path))
                base = self.git("rev-parse", "HEAD")
                self.write(path, "Changed\n")
                self.commit("fix: change rollback control")
                self.assertEqual(self.rules(base), {"protected_path_modified"})

    def test_token_budget_is_mandatory_before_quality_gate(self):
        root = GATE.parents[1]
        workflow = yaml.safe_load((root / ".github/workflows/skill-gate.yml").read_bytes())
        steps = workflow["jobs"]["gate"]["steps"]
        install, = [step for step in steps if "pip install" in step.get("run", "")]
        self.assertIn("tiktoken==0.14.0", install["run"])
        prepare, check, quality, tests = steps[steps.index(install) + 1:steps.index(install) + 5]
        for step in (install, prepare, check, tests):
            self.assertNotIn("if", step)
            self.assertFalse(step.get("continue-on-error", False))
        self.assertIn("set -euo pipefail", prepare["run"])
        self.assertIn("shasum -a 256 -c", prepare["run"])
        self.assertIn('chmod 444 "$TIKTOKEN_CACHE_DIR"/*', prepare["run"])
        self.assertIn('chmod 555 "$TIKTOKEN_CACHE_DIR"', prepare["run"])
        self.assertEqual(check["run"], "python3 -I -B scripts/skills_token_budget.py --check --json")
        self.assertIn("scripts/gate.py --strict", quality["run"])
        for step in (check, tests):
            self.assertEqual(step["env"]["TIKTOKEN_CACHE_DIR"], "${{ runner.temp }}/tiktoken")

    def test_governance_prefix_does_not_authorize_contract_changes_in_skill_pr(self):
        self.write("scripts/skill_eval.py", "VALUE = 1\n")
        self.commit("docs: evaluation contract update")
        self.assertEqual(self.rules(), {"protected_path_modified"})

    def test_new_contract_paths_are_protected_and_pure_contract_is_allowed(self):
        contract_paths = (
            "scripts/skill_eval.py",
            "scripts/skill_profiles.py",
            "scripts/skill_contracts.py",
            "scripts/benchmark.py",
            "scripts/skill-names.tsv",
            "docs/skill-evals.md",
            "docs/pr-review.md",
            ".harness/skills.json",
            ".github/scripts/helper.py",
        )
        for index, path in enumerate(contract_paths):
            with self.subTest(path=path, mode="unauthorized"):
                base = self.git("rev-parse", "HEAD")
                self.write(path, f"value = {index}\n")
                self.commit("fix: update contract")
                self.assertEqual(self.rules(base), {"protected_path_modified"})
            with self.subTest(path=path, mode="governance"):
                base = self.git("rev-parse", "HEAD")
                self.write(path, f"value = {index + 100}\n")
                self.commit("chore(harness): update contract")
                self.assertEqual(self.rules(base), set())

    def test_codeowners_protects_every_meta_gate_path(self):
        root = GATE.parents[1]
        entries: list[tuple[str, tuple[str, ...]]] = []
        for line in (root / ".github/CODEOWNERS").read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            pattern, *owners = stripped.split()
            entries.append((pattern, tuple(owners)))
        exact_entries = [(path.lstrip("/"), owners) for path, owners in entries if not path.endswith("/")]
        prefix_entries = [(path.lstrip("/"), owners) for path, owners in entries if path.endswith("/")]
        self.assertEqual(len(exact_entries), len({path for path, _ in exact_entries}))
        self.assertEqual(len(prefix_entries), len({path for path, _ in prefix_entries}))
        expected_exact = meta_gate.GOVERNANCE_EXACT_PATHS | meta_gate.CONTRACT_OR_EVAL_EXACT_PATHS
        expected_prefixes = set(meta_gate.GOVERNANCE_PREFIXES) | set(meta_gate.CONTRACT_OR_EVAL_PREFIXES)
        self.assertEqual({path for path, _ in exact_entries}, expected_exact)
        self.assertEqual({path for path, _ in prefix_entries}, expected_prefixes)
        self.assertIn(".harness/shell-test-allowlist.json", expected_exact)
        self.assertIn("scripts/benchmark.py", expected_exact)
        self.assertTrue(all(owners == ("@5102a",) for _, owners in entries))

    def test_pure_governance_and_pure_skill_partitions_are_allowed(self):
        self.write("scripts/gate.py", "VALUE = 1\n")
        self.commit("chore(harness): add governance helper")
        self.assertEqual(self.rules(), set())

        base = self.git("rev-parse", "HEAD")
        self.write("skills/demo/SKILL.md", "# Demo\n")
        self.commit("docs: add skill note")
        self.assertEqual(self.rules(base), set())

    def test_governance_and_evaluation_contract_cannot_mix(self):
        contract_paths = (
            "scripts/skill_eval.py",
            "docs/skill-evals.md",
            ".harness/skills.json",
            ".github/scripts/review_helper.py",
        )
        for index, path in enumerate(contract_paths):
            with self.subTest(path=path):
                base = self.git("rev-parse", "HEAD")
                self.write("scripts/gate.py", f"VALUE = {index + 2}\n")
                self.write(path, f"value = {index + 2}\n")
                self.commit("chore(harness): mix governance and contract")
                self.assertEqual(self.rules(base), {"mixed_governance_and_skills"})

    def test_contract_and_skill_changes_cannot_mix(self):
        self.write("scripts/skill_eval.py", "VALUE = 1\n")
        self.write("skills/demo/SKILL.md", "# Demo\n")
        self.commit("chore(harness): mix contract and skill")
        self.assertEqual(self.rules(), {"mixed_governance_and_skills"})

    def test_g00_partition_boundaries_are_classified(self):
        expected = (
            ("scripts/skills_cli.py", "governance"),
            ("scripts/skills_routing.py", "contract"),
            ("scripts/skills_trace.py", "contract"),
            ("contracts/registry.json", "contract"),
            ("contracts/schema/routing.schema.json", "contract"),
            ("contracts/proposal/P-001.md", "contract"),
        )
        for path, partition in expected:
            with self.subTest(path=path):
                self.assertTrue(meta_gate.is_protected_path(path))
                self.assertEqual(meta_gate.is_governance_path(path), partition == "governance")
                self.assertEqual(meta_gate.is_contract_or_eval_path(path), partition == "contract")
                self.assertFalse(meta_gate.is_skill_change_path(path))
        for path in ("contracts", "contracts.md", "docs/contracts/registry.json",
                     "scripts/skills_cli.py.bak", "scripts/skills_routing.py.orig",
                     "scripts/skills_trace.py.orig"):
            with self.subTest(path=path, mode="outside"):
                self.assertFalse(meta_gate.is_protected_path(path))
                self.assertFalse(meta_gate.is_governance_path(path))
                self.assertFalse(meta_gate.is_contract_or_eval_path(path))

    def test_partition_path_sets_are_disjoint(self):
        self.assertEqual(
            meta_gate.GOVERNANCE_EXACT_PATHS & meta_gate.CONTRACT_OR_EVAL_EXACT_PATHS, set()
        )
        self.assertEqual(
            set(meta_gate.GOVERNANCE_PREFIXES) & set(meta_gate.CONTRACT_OR_EVAL_PREFIXES), set()
        )

    def test_g00_pure_partitions_are_allowed(self):
        cases = (
            ("scripts/skills_cli.py", "chore(harness): governance control only"),
            ("scripts/skills_routing.py", "chore(harness): routing contract only"),
            ("scripts/skills_trace.py", "chore(harness): trace contract only"),
            ("contracts/registry.json", "chore(harness): shared contract only"),
            ("skills/demo/SKILL.md", "docs: skill note only"),
        )
        for index, (path, subject) in enumerate(cases):
            with self.subTest(path=path):
                base = self.git("rev-parse", "HEAD")
                self.write(path, f"value = {index}\n")
                self.commit(subject)
                self.assertEqual(self.rules(base), set())

    def test_g00_mixed_partitions_are_rejected(self):
        governance = "scripts/skills_cli.py"
        contract = ("scripts/skills_routing.py", "scripts/skills_trace.py", "contracts/registry.json")
        skill = "skills/demo/SKILL.md"
        cases = [(governance, path) for path in contract]
        cases.append((governance, skill))
        cases.extend((path, skill) for path in contract)
        for index, (first, second) in enumerate(cases):
            with self.subTest(first=first, second=second):
                base = self.git("rev-parse", "HEAD")
                self.write(first, f"first = {index}\n")
                self.write(second, f"second = {index}\n")
                self.commit("chore(harness): mix two partitions")
                self.assertEqual(self.rules(base), {"mixed_governance_and_skills"})

    def test_g00_cross_partition_rename_is_rejected(self):
        cases = (
            ("scripts/skills_cli.py", "scripts/skills_routing.py"),
            ("scripts/skills_cli.py", "skills/demo/g00_cli.py"),
            ("scripts/skills_trace.py", "skills/demo/g00_trace.py"),
            ("contracts/g00_proposal.md", "scripts/skills_cli.py"),
        )
        for index, (source, destination) in enumerate(cases):
            with self.subTest(source=source, destination=destination):
                target = self.repo / destination
                if target.exists():
                    target.unlink()
                self.write(source, f"value = {index}\n")
                self.commit("chore(harness): seed rename source")
                base = self.git("rev-parse", "HEAD")
                (self.repo / source).rename(target)
                self.commit("chore(harness): rename across partitions")
                self.assertEqual(self.rules(base), {"mixed_governance_and_skills"})

    def test_g00_codeowners_matches_partition_boundaries(self):
        root = GATE.parents[1]
        rules = {
            line.split()[0]
            for line in (root / ".github/CODEOWNERS").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }
        for path in ("scripts/skills_cli.py", "scripts/skills_routing.py", "scripts/skills_trace.py"):
            with self.subTest(path=path):
                self.assertIn(f"/{path}", rules)
        self.assertIn("/contracts/", rules)
        self.assertEqual(
            rules,
            {f"/{path}" for path in (*meta_gate.PROTECTED_EXACT_PATHS, *meta_gate.PROTECTED_PREFIXES)},
        )

    def test_new_suppression_patterns_are_reported(self):
        cases = (
            ("skills/demo/pragma_case.py", "# " + "pragma: no cover\n", "pragma_no_cover"),
            ("skills/demo/pragma_compact.py", "#" + "pragma:no cover\n", "pragma_no_cover"),
            ("skills/demo/pragma_upper.py", "# " + "PRAGMA : NO   COVER\n", "pragma_no_cover"),
            ("skills/demo/pragma_mixed.py", "# " + "Pragma: No Cover\n", "pragma_no_cover"),
            ("skills/demo/pyright_case.py", "# " + "py" + "right: ignore\n", "pyright_ignore"),
            ("skills/demo/mypy_case.py", "# " + "my" + "py: ignore-errors\n", "mypy_ignore_errors"),
            ("skills/demo/nosec_case.py", "# " + "no" + "sec\n", "nosec"),
            ("skills/demo/nosemgrep_case.py", "# " + "nose" + "mgrep\n", "nosemgrep"),
            ("skills/demo/semgrep_case.py", "# " + "se" + "mgrep-ignore\n", "semgrep_ignore"),
            ("skills/demo/shellcase.sh", "# " + "shell" + "check disable=SC2086\n", "shellcheck_disable"),
            ("skills/demo/tscase.ts", "// " + "@" + "ts-" + "expect-error\n", "ts_expect_error"),
            ("skills/demo/biomecase.ts", "// bio" + "me-ignore\n", "biome_ignore"),
        )
        for path, content, label in cases:
            with self.subTest(path=path):
                base = self.git("rev-parse", "HEAD")
                self.write(path, content)
                self.commit("fix: add tooling directive")
                self.assertEqual(self.rules(base), {f"new_suppression:{label}"})

    def test_new_test_skip_patterns_are_reported(self):
        cases = (
            ("skills/demo/tests/test_unexpected.py", "@unittest." + "expected" + "Failure\n", "expected" + "Failure"),
            ("skills/demo/tests/test_marked.py", "# " + "xf" + "ail\n", "xf" + "ail"),
            ("skills/demo/tests/test_skip_exc.py", "raise unittest." + "Skip" + "Test\n", "unittest_skipTest"),
            ("skills/demo/tests/todo.test.mjs", "test.to" + "do('later');\n", "js_todo"),
            ("skills/demo/tests/TODO.test.mjs", "test.to" + "DO('later');\n", "js_todo"),
            ("skills/demo/tests/comment.test.mjs", "// TO" + "DO: later\n", "todo_comment"),
            ("skills/demo/tests/test_call.py", "# TO" + "DO(later)\n", "todo_call"),
            ("skills/demo/core/tests/test_bypass.sh", "exit " + "0\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_quoted_exit.sh", 'exit "0"\n', "shell_exit_zero"),
            ("skills/demo/core/tests/test_return.sh", "return " + "0\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_false_or_true.sh", "false || " + "true\n", "shell_true_colon"),
            ("skills/demo/core/tests/test_false_or_colon.sh", "false || " + ":\n", "shell_true_colon"),
            ("skills/demo/core/tests/test_exit_plus_zero.sh", "exit +0\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_exit_minus_zero.sh", "exit -0\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_exit_padded_zero.sh", "exit 00\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_exit_arithmetic_zero.sh", "exit $((0))\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_return_plus_zero.sh", "return +0\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_return_arithmetic_zero.sh", "return $((0))\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_grouped_return.sh", "(return 0)\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_braced_return.sh", "{ return 0; }\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_zero_function_call.sh", "f(){ return 0; }\nf\n", "shell_exit_zero"),
            ("skills/demo/core/tests/test_false_or_grouped_true.sh", "false || (true)\n", "shell_true_colon"),
        )
        for path, content, label in cases:
            with self.subTest(path=path):
                if meta_gate.is_policy_shell_test_script(path):
                    base = self.allow_shell_tests(path)
                else:
                    base = self.git("rev-parse", "HEAD")
                self.write(path, content)
                self.commit("test: add skip directive")
                self.assertEqual(self.rules(base), {f"new_test_skip:{label}"})

    def test_shell_success_shortcuts_at_test_script_tail_are_reported(self):
        for path, content, label in (
            ("skills/demo/tests/test_tail_true.sh", "#!/usr/bin/env bash\necho running\n" + "true\n", "shell_true_colon"),
            ("skills/demo/tests/test_tail_colon.sh", "#!/usr/bin/env bash\necho running\n" + ":\n", "shell_true_colon"),
        ):
            with self.subTest(path=path, label=label):
                base = self.allow_shell_tests(path)
                self.write(path, content)
                self.commit("test: add shell success shortcut")
                self.assertEqual(self.rules(base), {f"new_test_skip:{label}"})

    def test_shell_logic_and_non_test_helpers_are_not_flagged(self):
        cases = (
            (
                "skills/demo/core/tests/test_safe_logic.sh",
                "#!/usr/bin/env bash\nfail() {\n  return " + "0\n}\n"
                "if [[ x == y ]]; then\n  " + "true\nelse\n  false\nfi\n"
                "[[ -f x ]] && " + "true\n"
                "echo " + "true\n",
            ),
            ("scripts/helper.sh", "#!/usr/bin/env bash\n" + "return 0\n"),
            ("skills/demo/core/tests/helper.sh", "#!/usr/bin/env bash\n" + "true\n"),
        )
        for path, content in cases:
            with self.subTest(path=path):
                if meta_gate.is_policy_shell_test_script(path):
                    base = self.allow_shell_tests(path)
                else:
                    base = self.git("rev-parse", "HEAD")
                self.write(path, content)
                self.commit("test: add safe shell helper")
                self.assertEqual(self.rules(base), set())

    def test_shell_zero_shortcuts_normalize_constants_groups_and_functions(self):
        shortcuts = (
            ("exit +0\n", "shell_exit_zero"),
            ("exit -0\n", "shell_exit_zero"),
            ("exit 00\n", "shell_exit_zero"),
            ("exit $((0))\n", "shell_exit_zero"),
            ("exit $((1 - 1))\n", "shell_exit_zero"),
            ("return +0\n", "shell_exit_zero"),
            ("return $((0))\n", "shell_exit_zero"),
            ("(return 0)\n", "shell_exit_zero"),
            ("{ return 0; }\n", "shell_exit_zero"),
            ("f(){ return 0; }\nf\n", "shell_exit_zero"),
            ("f()\n{\n  return $((0))\n}\nf\n", "shell_exit_zero"),
            ("false || (true)\n", "shell_true_colon"),
            ("false || { true; }\n", "shell_true_colon"),
        )
        for source, label in shortcuts:
            with self.subTest(source=source):
                found = meta_gate.shell_test_success_shortcuts(source)
                self.assertIn(label, {found_label for _, found_label in found})

        safe = (
            "#!/usr/bin/env bash\nexit 1\n",
            "#!/usr/bin/env bash\nexit $((1))\n",
            "#!/usr/bin/env bash\nreturn 1\n",
            "#!/usr/bin/env bash\nreturn $((1))\n",
            "#!/usr/bin/env bash\nf(){ return 1; }\nf\n",
            "#!/usr/bin/env bash\nf(){ return 0; }\nf; false\n",
            "#!/usr/bin/env bash\nfalse || (exit 1)\n",
            "#!/usr/bin/env bash\nf(){ return 0; }\nfalse && f\n",
            "#!/usr/bin/env bash\nif [[ x == y ]]; then true; else false; fi\n",
            "#!/usr/bin/env bash\n[[ -f x ]] && true\n",
            "#!/usr/bin/env bash\necho true\n",
        )
        for source in safe:
            with self.subTest(safe=source):
                self.assertEqual(meta_gate.shell_test_success_shortcuts(source), [])

    def test_fourth_round_shell_control_flow_exits_and_counterexamples(self):
        reported = (
            ("f(){ exit 0; }\necho hi\nf\n", "shell_exit_zero", 3),
            ("if true; then exit 0; fi\n", "shell_exit_zero", 1),
            ("for _ in 1; do exit 0; done\n", "shell_exit_zero", 1),
            ("case 1 in 1) exit 0;; esac\n", "shell_exit_zero", 1),
            ("false ||\n  true\n", "shell_true_colon", 2),
            ("exit \\\n  0\n", "shell_exit_zero", 1),
            ("function f { true; }\nf\n", "shell_exit_zero", 2),
            ("function f() { true; }\nf\n", "shell_exit_zero", 2),
            ("f(){ g; }\ng(){ return 0; }\nfalse || f\n", "shell_exit_zero", 3),
            ("false || (true && true)\n", "shell_true_colon", 1),
            ("false || { true && :; }\n", "shell_true_colon", 1),
            ("false; true && true\n", "shell_true_colon", 1),
            ("exit -- 0\n", "shell_exit_zero", 1),
            ("exit 256\n", "shell_exit_zero", 1),
            ("exit $((1/2))\n", "shell_exit_zero", 1),
            ("exit $((1 ^ 1))\n", "shell_exit_zero", 1),
            ("exit $((!1))\n", "shell_exit_zero", 1),
            ("builtin exit 0\n", "shell_exit_zero", 1),
            ("false || builtin true\n", "shell_true_colon", 1),
            ("false || command true\n", "shell_true_colon", 1),
            ("false || ! false\n", "shell_true_colon", 1),
            ("false || ((1))\n", "shell_true_colon", 1),
            ("f(){ true; return; }; false || f\n", "shell_exit_zero", 1),
            ("true; exit\n", "shell_exit_zero", 1),
            ("f(){ g; }\ng(){ exit 0; }\necho hi\nf\n", "shell_exit_zero", 4),
            ("f(){ builtin exit 0; }\necho hi\nf\n", "shell_exit_zero", 3),
            ("f(){ exit 0; }\ntrue && f\n", "shell_exit_zero", 2),
        )
        for source, label, line in reported:
            with self.subTest(reported=source):
                found = meta_gate.shell_test_success_shortcuts(source)
                self.assertIn((line, label), found)

        safe = (
            "f(){ exit 0; }\necho hi\n",
            "if [[ x == y ]]; then true; else false; fi\n",
            "false || (exit 1)\n",
            "false || builtin false\n",
            "false || command false\n",
            "false || ((0))\n",
            "true; exit 1\n",
            "exit 1\n",
            "exit 255\n",
            "exit $((1))\n",
            "echo true\n",
            "f(){ return 0; }\nfalse && f\n",
            "function f { true; }\n",
            "function f() { true; }\n",
            "g(){ return 1; }\nf(){ g; }\nfalse || f\n",
            "false; false && true\n",
            "false && true\n",
            "false || (true && false)\n",
            "false || (true; exit 1)\n",
            "f(){ false; return; }; false || f\n",
            "f(){ return; }; false || f\n",
            "f(){ false && exit 0; }\necho hi\nf\n",
        )
        for source in safe:
            with self.subTest(safe=source):
                self.assertEqual(meta_gate.shell_test_success_shortcuts(source), [])

    def test_fifth_round_shell_control_connectors_and_command_flags(self):
        reported = (
            ("if [[ -f x ]]; then run_check || true; fi\n", "shell_true_colon", 1),
            ("for x in a b; do run_check || true; done\n", "shell_true_colon", 1),
            ("while read -r x; do run_check || :; done\n", "shell_true_colon", 1),
            ("case 1 in 1) false || true;; esac\n", "shell_true_colon", 1),
            ("command -p exit 0\n", "shell_exit_zero", 1),
            ("command -- exit 0\n", "shell_exit_zero", 1),
            ("builtin -- exit 0\n", "shell_exit_zero", 1),
            ("f(){ if [[ 1 == 2 ]]; then exit 0; else exit 0; fi; }\nf\n", "shell_exit_zero", 2),
        )
        for source, label, line in reported:
            with self.subTest(reported=source):
                found = meta_gate.shell_test_success_shortcuts(source)
                self.assertIn((line, label), found)

        safe = (
            # Without `else`, bash returns zero when the condition fails, so an
            # always-zero `then` body needs a failing `else` path to stay safe.
            "if [[ -f foo ]]; then true || echo unreachable; else false; fi\n",
            "f(){ if [[ 1 == 2 ]]; then false && exit 0; fi; }\necho hi\nf\n",
            "f(){ if [[ 1 == 2 ]]; then exit 0; else false; fi; }\necho hi\nf\n",
            # `! f` exposes the failing path when f never runs `exit`.
            "f(){ if [[ 1 == 2 ]]; then exit 0; else true; fi; }\nfalse || ! f\n",
        )
        for source in safe:
            with self.subTest(safe=source):
                self.assertEqual(meta_gate.shell_test_success_shortcuts(source), [])

    def test_sixth_round_shell_control_continuations_and_nested_exits(self):
        reported = (
            # N1: connectors followed by a newline inside control blocks keep
            # the top-level continuation semantics.
            ("if [[ -f x ]]; then\n  run_check ||\n  true\nfi\n", "shell_true_colon", 3),
            ("for x in a b; do\n  run_check ||\n  true\ndone\n", "shell_true_colon", 3),
            ("while read -r x; do\n  run_check ||\n  :\ndone\n", "shell_true_colon", 3),
            ("case 1 in\n  1) false ||\n  true;;\nesac\n", "shell_true_colon", 3),
            # N2: unconditional exit 0 through elif, nested control flow, for
            # and case bodies inside a called function.
            (
                "f(){ if c1; then exit 0; elif c2; then exit 0; else exit 0; fi; }\necho hi\nf\n",
                "shell_exit_zero",
                3,
            ),
            (
                "f(){ if c1; then if c2; then exit 0; else exit 0; fi; else exit 0; fi; }\necho hi\nf\n",
                "shell_exit_zero",
                3,
            ),
            ("f(){ for x in 1; do exit 0; done; }\necho hi\nf\n", "shell_exit_zero", 3),
            ("f(){ case 1 in 1) exit 0;; esac; }\necho hi\nf\n", "shell_exit_zero", 3),
            # N3: builtin/command option skipping also applies to function and
            # status checks.
            ("f(){ command -- exit 0; }\necho hi\nf\n", "shell_exit_zero", 3),
            ("f(){ builtin -- exit 0; }\necho hi\nf\n", "shell_exit_zero", 3),
            ("true && command -- exit 0\n", "shell_true_colon", 1),
            # `!` never negates exit 0.
            ("f(){ ! command -- exit 0; }\necho hi\nf\n", "shell_exit_zero", 3),
        )
        for source, label, line in reported:
            with self.subTest(reported=source):
                found = meta_gate.shell_test_success_shortcuts(source)
                self.assertIn((line, label), found)

        safe = (
            # An unconnected newline still ends the status chain. The `else
            # false` path keeps the `if` itself from always returning zero.
            "if [[ -f x ]]; then\n  run_check\n  true\nelse\n  false\nfi\n",
            "if [[ -f x ]]; then run_check; true; else false; fi\n",
            # Without an else, elif and nested bodies exit zero only when a
            # condition matches; `! f` and `else false` keep the failing path.
            "f(){ if c1; then exit 0; elif c2; then exit 0; fi; }\nfalse || ! f\n",
            "f(){ if c1; then exit 0; elif c2; then exit 0; else false; fi; }\necho hi\nf\n",
            "f(){ if c1; then if c2; then exit 0; else false; fi; else exit 0; fi; }\necho hi\nf\n",
            "f(){ for x in 1; do echo \"$x\"; done; }\necho hi\nf\n",
            "f(){ case 1 in 1) echo hi;; esac; }\necho hi\nf\n",
            "f(){ command -- exit 1; }\necho hi\nf\n",
            "true && command -- exit 1\n",
            "f(){ ! exit 1; }\necho hi\nf\n",
            "false || ! command -- exit 1\n",
        )
        for source in safe:
            with self.subTest(safe=source):
                self.assertEqual(meta_gate.shell_test_success_shortcuts(source), [])

    def test_sixth_round_shell_shortcuts_are_reported_end_to_end(self):
        cases = (
            (
                "skills/demo/tests/test_continuation.sh",
                "#!/usr/bin/env bash\nif [[ -f x ]]; then\n  run_check ||\n  true\nfi\n",
                "new_test_skip:shell_true_colon",
            ),
            (
                "skills/demo/tests/test_elif.sh",
                "#!/usr/bin/env bash\n"
                "f(){ if c1; then exit 0; elif c2; then exit 0; else exit 0; fi; }\nf\n",
                "new_test_skip:shell_exit_zero",
            ),
            (
                "skills/demo/tests/test_prefix.sh",
                "#!/usr/bin/env bash\nf(){ command -- exit 0; }\nf\n",
                "new_test_skip:shell_exit_zero",
            ),
        )
        for path, content, rule in cases:
            with self.subTest(path=path):
                base = self.allow_shell_tests(path)
                self.write(path, content)
                self.commit("test: add shell shortcut probe")
                self.assertEqual(self.rules(base), {rule})

    def test_seventh_round_control_tails_case_patterns_and_command_words(self):
        reported = (
            # B1: control nodes consume their connector and tail context.
            ("false || if c; then true; fi\n", "shell_true_colon", 1),
            ("if [[ -f x ]]; then true; fi\n", "shell_true_colon", 1),
            ("for x in a; do true; done\n", "shell_true_colon", 1),
            ("while c; do true; done\n", "shell_true_colon", 1),
            ("until c; do true; done\n", "shell_true_colon", 1),
            ("select x in a; do true; done\n", "shell_true_colon", 1),
            ("case x in a) true;; esac\n", "shell_true_colon", 1),
            ("false || for x in a; do true; done\n", "shell_true_colon", 1),
            ("false || while c; do true; done\n", "shell_true_colon", 1),
            ("false || case x in a) true;; esac\n", "shell_true_colon", 1),
            ("run_check | if c; then true; fi\n", "shell_true_colon", 1),
            ("run_check |& for x in a; do true; done\n", "shell_true_colon", 1),
            ("true && if c; then true; fi\n", "shell_true_colon", 1),
            ("if c1; then true; elif c2; then true; fi\n", "shell_true_colon", 1),
            ("if c; then true; else true; fi\n", "shell_true_colon", 1),
            ("f(){ if c; then true; fi; }\nf\n", "shell_exit_zero", 2),
            ("f(){ for x in a; do true; done; }\nf\n", "shell_exit_zero", 2),
            ("f(){ case x in a) true;; esac; }\nf\n", "shell_exit_zero", 2),
            # B1 also reclassifies old "safe" shapes proven always-zero by bash.
            ("f(){ if c1; then exit 0; elif c2; then exit 0; fi; }\nf\n", "shell_exit_zero", 2),
            ("f(){ if c1; then exit 0; elif c2; then exit 0; else true; fi; }\nf\n", "shell_exit_zero", 2),
            ("f(){ if c1; then if c2; then exit 0; fi; else exit 0; fi; }\nf\n", "shell_exit_zero", 2),
            # B2: POSIX parenthesized case patterns.
            ('f(){ case "$x" in (a) exit 0;; esac; }\nf\n', "shell_exit_zero", 2),
            ('f(){ case "$x" in (a|b) exit 0;; esac; }\nf\n', "shell_exit_zero", 2),
            ("case x in (a) true;; esac\n", "shell_true_colon", 1),
            ("case x in a);; esac\n", "shell_true_colon", 1),
            ("case x in esac\n", "shell_true_colon", 1),
            ("f(){ case x in a);; esac; }\nf\n", "shell_exit_zero", 2),
            ("case x in\n  (a|b) true;;\nesac\n", "shell_true_colon", 3),
            # B3: command arguments that spell structural words.
            ("f(){ if c; then echo in; exit 0; else exit 0; fi; }\nf\n", "shell_exit_zero", 2),
            ('f(){ if c; then echo "in"; exit 0; else exit 0; fi; }\nf\n', "shell_exit_zero", 2),
            ("f(){ if c; then echo then; exit 0; else exit 0; fi; }\nf\n", "shell_exit_zero", 2),
            ("f(){ if c; then echo do; exit 0; else exit 0; fi; }\nf\n", "shell_exit_zero", 2),
            ("f(){ if c; then echo elif; exit 0; else exit 0; fi; }\nf\n", "shell_exit_zero", 2),
            ("f(){ if c; then echo else; exit 0; else exit 0; fi; }\nf\n", "shell_exit_zero", 2),
            ("f(){ if c; then echo if; exit 0; else exit 0; fi; }\nf\n", "shell_exit_zero", 2),
            ("while echo do; do exit 0; done\n", "shell_exit_zero", 1),
            # B4: argument words inside a control body no longer swallow it.
            ("if c; then\n  echo if\nfi\ntrue\n", "shell_true_colon", 4),
            ("if c; then\n  grep case f\nfi\ntrue\n", "shell_true_colon", 4),
            ("if c; then\n  echo while\nfi\ntrue\n", "shell_true_colon", 4),
            ("if c; then echo fi; fi\ntrue\n", "shell_true_colon", 2),
        )
        for source, label, line in reported:
            with self.subTest(reported=source):
                found = meta_gate.shell_test_success_shortcuts(source)
                self.assertIn((line, label), found)

        safe = (
            "if [[ x == y ]]; then true; else false; fi\n",
            "if [[ -f x ]]; then run_check; fi\n",
            "if [[ -f foo ]]; then true || echo unreachable; else false; fi\n",
            "if c; then true; else false; fi\n",
            "if c; then true; elif d; then false; fi\n",
            "for x in a; do run_check; done\n",
            "case x in a) true;; b) false;; esac\n",
            'case "$x" in (a|b) run_check;; esac\n',
            'f(){ case "$x" in (a) exit 0;; esac; }\necho hi\n',
            "f(){ if c; then echo in; exit 0; else false; fi; }\nf\n",
            "f(){ if c; then echo in; exit 1; fi; }\nf\n",
            "if c; then\n  echo if\n  run_check\nelse\n  false\nfi\n",
            "f(){ if c; then\n  grep case f\n  run_check\nelse\n  false\nfi; }\nf\n",
            "echo if\nexit 1\n",
            "grep case f\nexit 1\n",
        )
        for source in safe:
            with self.subTest(safe=source):
                self.assertEqual(meta_gate.shell_test_success_shortcuts(source), [])

    def test_seventh_round_shell_shortcuts_are_reported_end_to_end(self):
        cases = (
            (
                "skills/demo/tests/test_control_tail.sh",
                "#!/usr/bin/env bash\nif [[ -f x ]]; then true; fi\n",
                "new_test_skip:shell_true_colon",
            ),
            (
                "skills/demo/tests/test_parenthesized_case.sh",
                "#!/usr/bin/env bash\n"
                'f(){ case "$x" in (a|b) exit 0;; esac; }\nf\n',
                "new_test_skip:shell_exit_zero",
            ),
            (
                "skills/demo/tests/test_in_argument.sh",
                "#!/usr/bin/env bash\n"
                "f(){ if c; then echo in; exit 0; else exit 0; fi; }\nf\n",
                "new_test_skip:shell_exit_zero",
            ),
            (
                "skills/demo/tests/test_argument_control_word.sh",
                "#!/usr/bin/env bash\nif c; then\n  echo if\nfi\ntrue\n",
                "new_test_skip:shell_true_colon",
            ),
        )
        for path, content, rule in cases:
            with self.subTest(path=path):
                base = self.allow_shell_tests(path)
                self.write(path, content)
                self.commit("test: add shell shortcut probe")
                self.assertEqual(self.rules(base), {rule})

        base = self.allow_shell_tests("skills/demo/tests/test_safe_control.sh")
        self.write(
            "skills/demo/tests/test_safe_control.sh",
            "#!/usr/bin/env bash\n"
            "if [[ -f x ]]; then run_check; else false; fi\n"
            'f(){ case "$x" in (a) exit 0;; esac; }\necho done\n',
        )
        self.commit("test: add safe shell control probe")
        self.assertEqual(self.rules(base), set())

    def test_meta_gate_self_is_not_exempt_from_suppression_or_skip_scan(self):
        cases = (
            ("VALUE = 1\n# " + "no" + "qa  meta_gate_self independent-review\n", "new_suppression:noqa"),
            ("VALUE = 1\n# TO" + "DO: later\n", "new_test_skip:todo_comment"),
        )
        for index, (content, rule) in enumerate(cases):
            with self.subTest(rule=rule):
                base = self.git("rev-parse", "HEAD")
                self.write("scripts/meta_gate.py", f"# revision {index}\n" + content)
                self.commit("chore(harness): adjust meta gate")
                self.assertEqual(self.rules(base), {rule})

    def test_meta_gate_self_requires_governance_prefix_at_head(self):
        self.write("scripts/meta_gate.py", "VALUE = 1\n# revision 0\n")
        self.commit("chore(harness): adjust meta gate")
        head = self.git("rev-parse", "HEAD")
        self.assertEqual(self.rules(head), set())
        self.write("scripts/meta_gate.py", "VALUE = 1\n# revision 1\n")
        head = self.commit("fix: bypass governance prefix")
        self.assertEqual(self.rules(self.base, head), {"protected_path_modified"})

    def test_governance_prefix_cannot_hide_test_or_assertion_weakening(self):
        for index, subject in enumerate(
            ("chore(harness): adjust tests", "ci: adjust tests", "build(gate): adjust tests"), 1
        ):
            with self.subTest(subject=subject):
                base = self.git("rev-parse", "HEAD")
                self.write("tests/test_gate.py", f"assert result == {index + 1}\n")
                self.commit(subject)
                self.assertEqual(self.rules(base), set())
                self.write("tests/test_gate.py", "pass\n")
                self.commit(subject)
                self.assertEqual(self.rules(base), {"net_assertion_decrease"})
                self.write("tests/test_gate.py", f"assert result == {index + 1}\n")
                self.commit(subject)

        base = self.git("rev-parse", "HEAD")
        (self.repo / "tests/test_gate.py").rename(self.repo / "tests/helper.py")
        self.commit("chore(harness): move test")
        self.assertEqual(self.rules(base), {"net_assertion_decrease"})

    def test_allow_governance_flag_does_not_disable_assertion_checks(self):
        base = self.git("rev-parse", "HEAD")
        self.write("tests/test_gate.py", "pass\n")
        self.write("scripts/gate.py", "VALUE = 1\n")
        head = self.commit("fix: drop assertion")
        result = subprocess.run(
            [sys.executable, "-B", str(GATE), "--repo", str(self.repo),
             "--base", base, "--head", head, "--allow-governance", "--json"],
            env={**self.env, "PR_HEAD_REF": "fix/test-case"},
            capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(result.returncode, 1)
        # --allow-governance still allows protected paths, but not test weakening.
        self.assertNotIn("protected_path_modified", json.loads(result.stdout)["violations"])
        self.assertIn("net_assertion_decrease", {v["rule"] for v in json.loads(result.stdout)["violations"]})

    def test_ast_assertion_counting_ignores_comments_and_tautologies(self):
        path = "skills/demo/tests/test_example.py"
        replacements = (
            "# self.assertEqual(result, expected)\n",
            "assert True\n",
            "assert 1 == 1\n",
            "assert not False\n",
            "assert 1 < 2\n",
            "self.assertTrue(True)\n",
            "self.assertTrue(1)\n",
            "self.assertFalse(0)\n",
            "self.assertIsNone(None)\n",
            "self.assertIsNotNone('value')\n",
            "self.assertEqual(left, left)\n",
            "self.assertEqual(first=left, second=left)\n",
            "self.assertEqual(1, 1)\n",
            "self.assertAlmostEqual(1, 1)\n",
            "self.assertDictEqual({}, {})\n",
            "self.assertListEqual([], [])\n",
            "self.assertTupleEqual((), ())\n",
            "self.assertCountEqual([1], [1])\n",
            "self.assertMultiLineEqual(a, a)\n",
            "self.assertSetEqual(set(), set())\n",
            "self.assertSequenceEqual([1], [1])\n",
            "self.assertNotEqual(a, a)\n",
            "self.assertIs(a, a)\n",
            "self.assertIsNot(a, a)\n",
            "self.assertIn(a, a)\n",
            "self.assertNotIn(a, a)\n",
            "assert 1 + 1 == 2\n",
            "assert (1, 2)[0] == 1\n",
            "self.assertTrue(1 + 1)\n",
            "self.assertTrue(1 + 1 == 2)\n",
            "self.assertEqual(1 + 1, 2)\n",
            "self.assertIn(1, (1, 2))\n",
            "self.assertGreater(1 + 1, 1)\n",
        )
        for replacement in replacements:
            with self.subTest(replacement=replacement):
                base = self.git("rev-parse", "HEAD")
                self.write(path, replacement)
                self.commit("test: replace with non-effective assertion")
                self.assertEqual(self.rules(base), {"net_assertion_decrease"})
                self.write(path, "assert result == 1\n")
                self.commit("test: restore effective assertion")

        base = self.git("rev-parse", "HEAD")
        self.write(path, "self.assertEqual(result, expected)\n")
        self.commit("test: keep one effective assertion")
        self.assertEqual(self.rules(base), set())

    def test_unittest_assertion_families_reject_tautologies_and_keep_real_checks(self):
        tautologies = (
            "self.assertEqual(1, 1)",
            "self.assertEqual(a, a)",
            "self.assertNotEqual(a, a)",
            "self.assertAlmostEqual(1, 1)",
            "self.assertAlmostEqual(a, a)",
            "self.assertDictEqual({}, {})",
            "self.assertDictEqual(a, a)",
            "self.assertListEqual([], [])",
            "self.assertListEqual(a, a)",
            "self.assertTupleEqual((), ())",
            "self.assertTupleEqual(a, a)",
            "self.assertSetEqual(set(), set())",
            "self.assertSetEqual(a, a)",
            "self.assertCountEqual([1], [1])",
            "self.assertCountEqual(a, a)",
            "self.assertMultiLineEqual(a, a)",
            "self.assertMultiLineEqual('x', 'x')",
            "self.assertSequenceEqual([1], [1])",
            "self.assertIs(a, a)",
            "self.assertIsNot(a, a)",
            "self.assertIn(a, a)",
            "self.assertNotIn(a, a)",
            "self.assertGreater(2, 1)",
            "self.assertGreaterEqual(1, 1)",
            "self.assertGreaterEqual(a, a)",
            "self.assertLess(1, 2)",
            "self.assertLessEqual(1, 1)",
            "self.assertLessEqual(a, a)",
            "self.assertTrue(True)",
            "self.assertFalse(False)",
            "self.assertIsNone(None)",
            "self.assertIsNotNone('value')",
        )
        for source in tautologies:
            with self.subTest(tautology=source):
                self.assertEqual(meta_gate._count_effective_python_assertions(source), 0)

        real_checks = (
            "self.assertEqual(result, expected)",
            "self.assertNotEqual(result, expected)",
            "self.assertAlmostEqual(result, expected, places=2)",
            "self.assertDictEqual(mapping, {'a': 1})",
            "self.assertListEqual(items, [1, 2])",
            "self.assertTupleEqual(pair, (1, 2))",
            "self.assertSetEqual(values, {1, 2})",
            "self.assertCountEqual(values, [1, 2])",
            "self.assertMultiLineEqual(text, 'x')",
            "self.assertSequenceEqual(seq, [1])",
            "self.assertIs(result, expected)",
            "self.assertIsNot(result, expected)",
            "self.assertIn(item, items)",
            "self.assertNotIn(item, items)",
            "self.assertGreater(result, 0)",
            "self.assertGreaterEqual(result, 0)",
            "self.assertLess(result, 10)",
            "self.assertLessEqual(result, 10)",
            "self.assertTrue(result)",
            "self.assertFalse(result)",
            "self.assertIsNone(result)",
            "self.assertIsNotNone(result)",
            "assert result == result_or_expected",
        )
        for source in real_checks:
            with self.subTest(real=source):
                self.assertEqual(meta_gate._count_effective_python_assertions(source), 1)

        self.assertEqual(meta_gate._count_effective_python_assertions("self.assertEqual(1, 1)"), 0)
        self.assertEqual(meta_gate._count_effective_python_assertions("self.assertEqual(value, 1)"), 1)
        self.assertEqual(meta_gate._count_effective_python_assertions("assert 1 + 1 == 2"), 0)
        self.assertEqual(meta_gate._count_effective_python_assertions("assert value == 2"), 1)

    def test_fourth_round_ast_tautology_probes_and_counterexamples(self):
        tautologies = (
            "self.assertTrue(a == a)",
            "self.assertTrue(a is a)",
            "self.assertFalse(a != a)",
            "self.assertFalse(a is not a)",
            "assert a <= a",
            "assert a >= a",
            "assert a == a == a",
            "self.assertTrue(len([1]) == 1)",
            "self.assertEqual(len([1]), 1)",
            "self.assertDictEqual(dict(), {})",
            "self.assertListEqual(list(), [])",
            "self.assertSetEqual(set(), set([]))",
            "self.assertEqual(bool(1), True)",
            "self.assertCountEqual([1, 2], [2, 1])",
            "self.assertAlmostEqual(1.0, 1.0 + 1e-8)",
            "self.assertAlmostEqual(1, 2, delta=5)",
            "assert x or True",
            "self.assertTrue(x or True)",
            "self.assertFalse(x and False)",
            "assert a == a and b == b",
            "assert not (a != a)",
            "assert f'a' == 'a'",
            "assert (1 if True else 0)",
            "assert (1 if (x or True) else 0)",
            "self.assertFalse(1 if (x and False) else 0)",
            "self.assertFalse(bool(x and False))",
            "self.assertFalse(a == a != a)",
            "self.assertRegex('abc', 'a')",
            "self.assertRegex(x, '')",
            "self.assertNotRegex('abc', 'xyz')",
            "self.assertIsInstance(1, int)",
            "self.assertIsInstance(x, object)",
            "self.assertNotIsInstance(1, str)",
        )
        for source in tautologies:
            with self.subTest(tautology=source):
                self.assertEqual(meta_gate._count_effective_python_assertions(source), 0)

        real_checks = (
            "self.assertNotEqual(next(it), next(it))",
            "self.assertCountEqual([1, 2], [1, 1])",
            "self.assertCountEqual([1], [1, 2])",
            "self.assertAlmostEqual(result, expected, places=2)",
            "self.assertAlmostEqual(1, 2, delta=0.1)",
            "self.assertAlmostEqual(1, 2, delta=-5)",
            "self.assertNotEqual(x or True, True)",
            "self.assertIsNotNone(x and False)",
            "self.assertNotIsInstance(x and False, int)",
            "self.assertTrue(bool(x and False))",
            "assert a or b",
            "assert a == b",
            "self.assertRegex(result, 'a')",
            "self.assertNotRegex(result, 'x')",
            "self.assertIsInstance(result, int)",
            "self.assertNotIsInstance(result, str)",
        )
        for source in real_checks:
            with self.subTest(real=source):
                self.assertEqual(meta_gate._count_effective_python_assertions(source), 1)

    def test_ast_assertion_counting_keeps_all_effective_shapes(self):
        path = "skills/demo/tests/test_example.py"
        self.write(
            path,
            "\n".join(
                [
                    "assert result == expected",
                    "self.assertEqual(result, expected)",
                    "self.assertEqual(first=result, second=expected)",
                    "self.assertTrue(expr=result)",
                    "assert result == 1 + 1",
                    "assert items[0] == expected",
                    "self.assertRaises(ValueError, int, 'x')",
                    "pytest.raises(ValueError)",
                    "expect(result).toBe(1)",
                ]
            )
            + "\n",
        )
        base = self.commit("test: add effective assertions")
        self.assertEqual(self.rules(base), set())
        self.write(path, "assert result == expected\nself.assertEqual(result, expected)\n")
        self.commit("test: reduce effective assertions")
        self.assertEqual(self.rules(base), {"net_assertion_decrease"})

    def test_constant_folding_handles_safe_pure_expressions_and_bounds_unknowns(self):
        cases = (
            ("1 + 2 * 3", 7),
            ("-2 ** 2", -4),
            ("not False and 2 < 3", True),
            ("(1, 'x', [2])[1]", "x"),
            ("{'a': 3}['a']", 3),
            ("True or (2 ** 10000)", True),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                value = meta_gate._safe_constant_value(ast.parse(source, mode="eval").body)
                self.assertEqual(value, expected)
        for source in ("1 / 0", "2 ** 10000", "1 << 10000", "'a' * 100000", "1e308 * 1e308"):
            with self.subTest(source=source):
                self.assertIs(meta_gate._safe_constant_value(ast.parse(source, mode="eval").body), meta_gate._UNKNOWN)

    def test_shared_skill_validator_is_governance(self):
        self.write("skills/meta/custom-skill-creator/scripts/validate_skill.py", "print('validator')\n")
        self.commit("chore(harness): adjust shared validator")
        self.assertEqual(self.rules(), set())

    def test_governance_and_synthetic_merge(self):
        self.git("checkout", "-qb", "candidate")
        self.write("scripts/install.sh", "Changed\n")
        head = self.commit("chore(harness): adjust installer")
        self.git("checkout", "-q", "--detach", self.base)
        self.git("merge", "--no-ff", "-qm", "Merge candidate", head)
        self.assertEqual(self.rules(), set())

    def test_target_branch_changes_excluded(self):
        self.git("checkout", "-qb", "candidate")
        self.write("skills/demo/SKILL.md", "Added\n")
        head = self.commit("docs: add skill")
        self.git("checkout", "--detach", self.base)
        self.write("scripts/gate.py", "Changed\n")
        base = self.commit("chore(harness): update gate")
        self.assertEqual(self.rules(base, head), set())

    def test_diff_attribute_cannot_hide_removed_assertion(self):
        self.write(".gitattributes", "*.py -diff\n")
        base = self.commit("chore: suppress binary diff")
        self.write("skills/demo/tests/test_example.py", "pass\n")
        self.commit("test: drop assertion")
        self.assertEqual(self.rules(base), {"net_assertion_decrease"})

    def test_move_text_into_code_checks_added_directives(self):
        self.write("skills/demo/notes.md", "# " + "noqa\n")
        base = self.commit("docs: add fixture")
        (self.repo / "skills/demo/notes.md").rename(self.repo / "skills/demo/helper.py")
        self.commit("fix: move fixture")
        self.assertEqual(self.rules(base), {"new_suppression:noqa"})

    def test_quoted_paths_and_header_like_added_lines(self):
        self.write("skills/示例/test_quote.py", "assert result == 1\n")
        head = self.commit("test: add fixture")
        self.write("skills/示例/test_quote.py", "+++ message\n")
        self.commit("test: drop assertion")
        self.assertEqual(self.rules(head), {"net_assertion_decrease"})

    def test_node_assertion_and_shell_check_removals(self):
        for path, check in (
            ("skills/demo/tests/logic.test.mjs", "  assert.equal(actual, expected);\n"),
            ("skills/demo/core/tests/test_script.sh", "[[ x == y ]]\n"),
        ):
            with self.subTest(path=path):
                self.write(path, "# fixture\n" + check)
                base = self.commit("test: add fixture")
                self.write(path, "# fixture\n")
                self.commit("test: remove check")
                self.assertEqual(self.rules(base), {"net_assertion_decrease"})

    def test_node_and_shell_rename_out_of_collection(self):
        for path, new_name, check in (
            ("skills/demo/tests/logic.test.mjs", "helper.mjs", "assert.equal(1, 1);\n"),
            ("skills/demo/core/tests/test_script.sh", "helper.sh", "[[ x == x ]]\n"),
        ):
            with self.subTest(path=path):
                self.write(path, check)
                base = self.commit("test: add fixture")
                source = self.repo / path
                source.rename(source.with_name(new_name))
                self.commit("test: move fixture")
                self.assertEqual(self.rules(base), {"net_assertion_decrease"})

    def test_node_skip_option(self):
        skip_key = "skip"
        for contents in (
            f"test('x', {{ {skip_key}: true }}, () => {{}});\n",
            f"test('x', {{\n  {skip_key}: 'platform',\n}}, () => {{}});\n",
        ):
            with self.subTest(contents=contents):
                base = self.git("rev-parse", "HEAD")
                self.write("skills/demo/tests/logic.test.mjs", contents)
                self.commit("test: bypass check")
                self.assertEqual(self.rules(base), {"new_test_skip:js_skip_option"})
                (self.repo / "skills/demo/tests/logic.test.mjs").unlink()
                self.commit("test: reset fixture")

    def test_known_shell_suite_cannot_disappear_without_assertion_syntax(self):
        for path, rename in (
            ("tests/test_install.sh", False),
            ("skills/demo/core/tests/test_session.sh", True),
        ):
            with self.subTest(path=path):
                self.write(path, "run_fixture_with_internal_checks\n")
                base = self.commit("chore(harness): add fixture")
                source = self.repo / path
                if rename:
                    source.rename(source.with_name("helper.sh"))
                else:
                    source.unlink()
                self.commit("chore(harness): remove fixture")
                self.assertEqual(self.rules(base), {"test_suite_removed"})

    def test_shell_test_policy_matching_avoids_false_positives(self):
        matched = (
            "tests/test_install.sh",
            "tests/test_.sh",
            "tests/sub/test_probe.sh",
            "skills/demo/tests/test_.sh",
            "skills/demo/tests/test_probe.sh",
            "skills/engineering/session-coordinator/tests/test_session.sh",
            "skills/demo/scripts/test_probe.sh",
            ".github/scripts/test_probe.sh",
            "test_root.sh",
            "tests/TEST_UPPER.SH",
        )
        unmatched = (
            "scripts/install.sh",
            "scripts/helper.sh",
            "skills/demo/core/tests/helper.sh",
            "skills/engineering/worktree-coordinator/scripts/agent-collab-test-preflight",
            "skills/engineering/worktree-coordinator/scripts/agent-collab-claim",
            "tests/test_gate.py",
            "skills/demo/tests/test_example.py",
            "skills/demo/tests/logic.test.mjs",
            "tests/my_test.sh",
            "../test_escape.sh",
            "/tests/test_abs.sh",
        )
        for path in matched:
            with self.subTest(matched=path):
                self.assertTrue(meta_gate.is_policy_shell_test_script(path))
        for path in unmatched:
            with self.subTest(unmatched=path):
                self.assertFalse(meta_gate.is_policy_shell_test_script(path))

    def test_new_shell_test_is_rejected_by_default_with_actionable_detail(self):
        cases = (
            ("tests/test_.sh", "chore(harness): add minimal shell test"),
            ("tests/test_probe.sh", "chore(harness): add shell test"),
            ("skills/demo/tests/test_.sh", "test: add minimal shell test"),
            ("skills/demo/tests/test_probe.sh", "test: add shell test"),
            ("skills/demo/scripts/test_probe.sh", "test: add script test"),
            (".github/scripts/test_probe.sh", "chore(harness): add ci shell test"),
        )
        for path, subject in cases:
            with self.subTest(path=path):
                base = self.git("rev-parse", "HEAD")
                self.write(path, "#!/usr/bin/env bash\nrun_check\n")
                self.commit(subject)
                rc, report = self.rules_report(base)
                self.assertEqual(rc, 1)
                found = [v for v in report["violations"] if v["rule"] == "new_shell_test"]
                self.assertEqual(len(found), 1)
                detail = found[0]["detail"]
                self.assertIn(path, detail)
                self.assertIn("Python test", detail)
                self.assertIn("pending", detail)
                self.assertIn("approved", detail)
                self.assertIn("merge_base", detail)
                self.assertIn(meta_gate.SHELL_TEST_POLICY_DOC, detail)
                self.assertNotIn('"entries"', detail)
                self.git("reset", "--hard", base)

        self.write("tests/test_install.sh", "#!/usr/bin/env bash\nrun_install_check\n")
        self.write_allowlist([self.make_allowlist_entry("tests/test_install.sh", state="approved")])
        base = self.commit("chore(harness): seed approved test")
        (self.repo / "tests/test_install.sh").rename(self.repo / "tests/test_install_renamed.sh")
        self.commit("chore(harness): rename approved test")
        self.assertIn("new_shell_test", self.rules(base))

    def test_allowlisted_approved_and_valid_pending_shell_tests_are_allowed(self):
        self.write("tests/test_install.sh", "#!/usr/bin/env bash\nrun_check_v1\n")
        self.write_allowlist([
            self.make_allowlist_entry("tests/test_install.sh", state="approved"),
            self.make_allowlist_entry(
                "skills/demo/tests/test_pending_ok.sh",
                state="pending",
                added=date.today().isoformat(),
                expires=(date.today() + timedelta(days=30)).isoformat(),
            ),
        ])
        base = self.commit("chore(harness): seed allowlist")

        self.write("tests/test_install.sh", "#!/usr/bin/env bash\nrun_check_v2\n")
        self.commit("chore(harness): update approved test")
        self.assertEqual(self.rules(base), set())

        pending_base = self.git("rev-parse", "HEAD")
        self.write("skills/demo/tests/test_pending_ok.sh", "#!/usr/bin/env bash\nrun_check\n")
        self.commit("test: land pre-authorized shell test")
        self.assertEqual(self.rules(pending_base), set())

        safe_base = self.git("rev-parse", "HEAD")
        self.write("skills/engineering/worktree-coordinator/scripts/agent-collab-test-preflight", "#!/usr/bin/env bash\nrun_preflight\n")
        self.write("skills/demo/tests/test_python_ok.py", "assert result == 1\n")
        self.write("skills/demo/tests/ok.test.mjs", "import { test } from 'node:test';\ntest('ok', () => { assert.equal(1, 2); });\n")
        self.commit("test: add non-shell tests and production script")
        self.assertEqual(self.rules(safe_base), set())

    def test_pending_shell_test_expired_or_over_window_is_rejected(self):
        today = date.today()
        expired_day = (today - timedelta(days=1)).isoformat()
        expired_added = (today - timedelta(days=20)).isoformat()
        self.write_allowlist([
            self.make_allowlist_entry(
                "skills/demo/tests/test_expired.sh",
                state="pending",
                added=expired_added,
                expires=expired_day,
            ),
        ])
        base = self.commit("chore(harness): seed expired pending")
        self.write("skills/demo/tests/test_expired.sh", "#!/usr/bin/env bash\nrun_check\n")
        self.commit("test: try expired pending")
        rc, report = self.rules_report(base)
        self.assertEqual(rc, 1)
        rules = {v["rule"] for v in report["violations"]}
        self.assertEqual(rules, {"new_shell_test"})
        self.assertIn("expired", report["violations"][0]["detail"])

        for index, (bad_added, bad_expires) in enumerate((
            (today.isoformat(), (today + timedelta(days=31)).isoformat()),
            (today.isoformat(), None),
            ((today + timedelta(days=5)).isoformat(), (today + timedelta(days=2)).isoformat()),
        )):
            with self.subTest(added=bad_added, expires=bad_expires):
                path = f"skills/demo/tests/test_bad_window_{index}.sh"
                self.write_allowlist([
                    self.make_allowlist_entry(
                        path,
                        state="pending",
                        added=bad_added,
                        expires=bad_expires,
                    ),
                ])
                bad_base = self.commit(f"chore(harness): seed bad pending window {index}")
                self.write(path, "#!/usr/bin/env bash\nrun_check\n")
                self.commit(f"test: try invalid pending window {index}")
                self.assertEqual(
                    self.rules(bad_base),
                    {"shell_test_allowlist_unreadable", "new_shell_test"},
                )

    def test_same_pr_allowlist_edit_and_new_shell_test_is_rejected(self):
        base = self.git("rev-parse", "HEAD")
        self.write_allowlist([self.make_allowlist_entry("tests/test_self.sh", state="approved")])
        self.write("tests/test_self.sh", "#!/usr/bin/env bash\nrun_check\n")
        self.commit("chore(harness): try self-approval")
        self.assertEqual(
            self.rules(base),
            {"shell_test_allowlist_modified_with_new_test", "new_shell_test"},
        )

        self.git("reset", "--hard", base)
        self.write_allowlist([self.make_allowlist_entry("tests/test_pre.sh", state="approved")])
        pre_base = self.commit("chore(harness): pre-approve test")
        self.write_allowlist([
            self.make_allowlist_entry("tests/test_pre.sh", state="approved"),
            self.make_allowlist_entry("tests/test_other.sh", state="pending"),
        ])
        self.write("tests/test_pre.sh", "#!/usr/bin/env bash\nrun_check\n")
        self.commit("chore(harness): edit allowlist alongside new test")
        self.assertEqual(self.rules(pre_base), {"shell_test_allowlist_modified_with_new_test"})

        self.git("reset", "--hard", pre_base)
        self.write_allowlist([
            self.make_allowlist_entry("tests/test_pre.sh", state="approved"),
            self.make_allowlist_entry("tests/test_only_governance.sh", state="pending"),
        ])
        self.commit("chore(harness): allowlist governance update only")
        self.assertEqual(self.rules(pre_base), set())

    def test_invalid_or_missing_base_allowlist_fails_closed(self):
        base = self.git("rev-parse", "HEAD")
        # Bootstrap: missing allowlist at merge_base is treated as an empty approved set.
        (self.repo / meta_gate.SHELL_TEST_ALLOWLIST_PATH).unlink()
        missing_base = self.commit("chore(harness): remove allowlist")
        self.write("tests/test_existing.sh", "#!/usr/bin/env bash\nrun_check\n")
        existing_base = self.commit("chore(harness): seed existing shell test without allowlist")

        # Introducing the allowlist for existing tests without adding any new shell test passes.
        self.write_allowlist([self.make_allowlist_entry("tests/test_existing.sh", state="approved")])
        self.commit("chore(harness): bootstrap allowlist")
        self.assertEqual(self.rules(existing_base), set())

        # Bootstrap without allowlist still rejects newly added shell tests.
        self.git("reset", "--hard", missing_base)
        self.write("tests/test_unlisted.sh", "#!/usr/bin/env bash\nrun_check\n")
        self.commit("chore(harness): add shell test without allowlist")
        self.assertEqual(self.rules(missing_base), {"new_shell_test"})

        # Bootstrap does NOT exempt self-approval in the same PR.
        self.git("reset", "--hard", missing_base)
        self.write_allowlist([self.make_allowlist_entry("tests/test_from_head.sh", state="approved")])
        self.write("tests/test_from_head.sh", "#!/usr/bin/env bash\nrun_check\n")
        self.commit("chore(harness): try trusting head allowlist")
        self.assertEqual(
            self.rules(missing_base),
            {
                "shell_test_allowlist_modified_with_new_test",
                "new_shell_test",
            },
        )

        # Removing or renaming away the allowlist in a PR head is rejected even with governance prefix.
        self.git("reset", "--hard", base)
        (self.repo / meta_gate.SHELL_TEST_ALLOWLIST_PATH).unlink()
        self.commit("chore(harness): delete allowlist")
        self.assertEqual(self.rules(base), {"shell_test_allowlist_removed"})

        self.git("reset", "--hard", base)
        (self.repo / meta_gate.SHELL_TEST_ALLOWLIST_PATH).rename(self.repo / ".harness/moved-allowlist.json")
        self.commit("chore(harness): rename allowlist away")
        self.assertEqual(self.rules(base), {"shell_test_allowlist_removed"})

        # Non-regular allowlist entry or ls-tree failure at merge_base fails closed.
        with patch.object(
            meta_gate,
            "run_git",
            return_value=f"120000 blob {'0' * 40}\t{meta_gate.SHELL_TEST_ALLOWLIST_PATH}\0",
        ):
            entries, errors = meta_gate.load_base_shell_test_allowlist(self.repo, base)
        self.assertIsNone(entries)
        self.assertTrue(errors)
        with patch.object(meta_gate, "run_git", side_effect=RuntimeError("ls-tree boom")):
            entries, errors = meta_gate.load_base_shell_test_allowlist(self.repo, base)
        self.assertIsNone(entries)
        self.assertTrue(errors)

        self.git("reset", "--hard", base)
        bad_payloads = (
            "{not-json",
            json.dumps([]),
            json.dumps({"schema": 2, "entries": []}),
            json.dumps({"schema": True, "entries": []}),
            json.dumps({"schema": 1, "entries": [], "extra": 1}),
            json.dumps({"schema": 1, "entries": [self.make_allowlist_entry("tests/test_a.sh", unknown="x")]}),
            json.dumps({"schema": 1, "entries": [self.make_allowlist_entry("tests/test_a.sh"), self.make_allowlist_entry("tests/test_a.sh")]}),
            json.dumps({"schema": 1, "entries": [self.make_allowlist_entry("../test_a.sh")]}),
            json.dumps({"schema": 1, "entries": [self.make_allowlist_entry("/tests/test_a.sh")]}),
            json.dumps({"schema": 1, "entries": [self.make_allowlist_entry("scripts/install.sh")]}),
            json.dumps({"schema": 1, "entries": [self.make_allowlist_entry("tests/test_a.sh", reviewer="5102a")]}),
            json.dumps({"schema": 1, "entries": [self.make_allowlist_entry("tests/test_a.sh", state="approved", expires="2027-01-01")]}),
            json.dumps({"schema": 1, "entries": [self.make_allowlist_entry("tests/test_a.sh", added="2026-02-30")]}),
        )
        for index, payload in enumerate(bad_payloads):
            with self.subTest(index=index):
                self.write(meta_gate.SHELL_TEST_ALLOWLIST_PATH, payload)
                bad_base = self.commit(f"chore(harness): corrupt allowlist {index}")
                self.write("skills/demo/notes.md", f"note {index}\n")
                self.commit("docs: touch note")
                self.assertEqual(self.rules(bad_base), {"shell_test_allowlist_unreadable"})

    def test_allowlist_is_governance_partition_path(self):
        base = self.git("rev-parse", "HEAD")
        self.write_allowlist([self.make_allowlist_entry("tests/test_x.sh", state="pending")])
        self.commit("fix: edit allowlist without governance prefix")
        self.assertEqual(self.rules(base), {"protected_path_modified"})

        self.git("reset", "--hard", base)
        self.write_allowlist([self.make_allowlist_entry("tests/test_x.sh", state="pending")])
        self.write("skills/demo/SKILL.md", "# Mixed\n")
        self.commit("chore(harness): mix allowlist and skill")
        self.assertEqual(self.rules(base), {"mixed_governance_and_skills"})
