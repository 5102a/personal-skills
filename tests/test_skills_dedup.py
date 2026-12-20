import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "skills_dedup.py"
FIXTURES = ROOT / "tests" / "fixtures" / "skills_dedup"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def child_env(**overrides):
    env = os.environ.copy()
    env.pop("PYTHONUTF8", None)
    env.pop("PYTHONIOENCODING", None)
    env.update(overrides)
    return env


def load_dedup_module():
    spec = importlib.util.spec_from_file_location("skills_dedup_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def snapshot_tree(root):
    root = Path(root)
    if not root.exists():
        return None
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SkillsDedupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.store = self.tmp / "store"

    def cli(self, *args, env=None):
        completed = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *[str(arg) for arg in args]],
            cwd=ROOT,
            capture_output=True,
            timeout=30,
            creationflags=NO_WINDOW,
            env=env if env is not None else child_env(),
        )
        return subprocess.CompletedProcess(
            completed.args,
            completed.returncode,
            completed.stdout.decode("utf-8"),
            completed.stderr.decode("utf-8"),
        )

    def run_json(self, args, code):
        result = self.cli(*args, "--json")
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        return json.loads(result.stdout), result

    def seed(self):
        report, _ = self.run_json(["apply", "--store", self.store, "--input", FIXTURES / "seed_manifest.json"], 0)
        return report

    def entries(self):
        return {
            path.stem: read_json(path)
            for path in sorted((self.store / "entries").glob("*.json"))
        }

    def decisions_by_id(self, report):
        return {item["candidate_id"]: item for item in report["decisions"]}

    def test_admit02_synonym_homonym_extension_end_to_end(self):
        self.seed()
        before = snapshot_tree(self.store)
        report, _ = self.run_json(["apply", "--store", self.store, "--input", FIXTURES / "admit02_manifest.json"], 0)
        self.assertTrue(report["ok"])
        self.assertEqual(report["exit_code"], 0)
        decisions = self.decisions_by_id(report)

        synonym = decisions["cand-changelog-drafter"]
        self.assertEqual(synonym["decision"], "merged_synonym")
        self.assertEqual(synonym["target"], "release-notes-writer")
        self.assertEqual(synonym["aliases_added"], ["changelog-drafter"])
        self.assertEqual(synonym["sources_added"], 1)
        self.assertEqual(synonym["examples_added"], 1)
        self.assertEqual(synonym["dependencies_added"], ["markdown"])

        homonym = decisions["cand-live-log-analyzer"]
        self.assertEqual(homonym["decision"], "kept_separate")
        self.assertEqual(homonym["reasons"], ["same_name_disjoint_scope"])
        self.assertEqual(homonym["separated_by"], ["conditions"])
        self.assertTrue(homonym["target"].startswith("log-analyzer--"))

        extension = decisions["cand-browser-profile-extend"]
        self.assertEqual(extension["decision"], "updated_extension")
        self.assertEqual(extension["target"], "browser-profile-checker")
        self.assertEqual(extension["steps_added"], ["输出修复建议"])
        self.assertEqual(extension["triggers_added"], ["检查 Profile 权限"])
        self.assertEqual(extension["behavior_added"], ["生成修复建议"])
        self.assertEqual(extension["dependencies_added"], ["yaml"])

        entries = self.entries()
        self.assertEqual(sorted(entries), sorted(["release-notes-writer", "log-analyzer",
                                                  "browser-profile-checker", homonym["target"]]))
        release = entries["release-notes-writer"]
        self.assertEqual(release["aliases"], ["changelog-drafter"])
        self.assertEqual(len(release["sources"]), 2)
        self.assertEqual([ex["id"] for ex in release["examples"]], ["example-release-1", "example-changelog-2"])
        self.assertEqual(release["dependencies"], ["git", "markdown"])
        self.assertEqual((self.store / "entries" / "log-analyzer.json").read_bytes(),
                         before["entries/log-analyzer.json"])

        separated = entries[homonym["target"]]
        self.assertEqual(separated["name"], "log-analyzer")
        self.assertEqual(separated["behavior"], ["从实时日志流中识别异常模式"])
        self.assertEqual(separated["scope"]["conditions"], ["实时流日志排查"])

        browser = entries["browser-profile-checker"]
        self.assertEqual(browser["steps"], ["读取 Profile 配置", "对比期望字段", "输出差异清单", "输出修复建议"])
        self.assertEqual(browser["triggers"], ["核验浏览器 Profile 隔离", "检查 Profile 权限"])
        self.assertEqual(browser["behavior"], ["检查指定 Profile 目录的配置一致性", "生成修复建议"])
        self.assertEqual(browser["dependencies"], ["python", "browser-profile-config", "yaml"])
        self.assertEqual([ex["id"] for ex in browser["examples"]], ["example-browser-1", "example-browser-2"])

        diff = report["catalog_diff"]
        self.assertTrue(diff["capabilities_preserved"])
        diff_by_id = {item["id"]: item for item in diff["entries"]}
        self.assertEqual(diff_by_id["browser-profile-checker"]["change"], "updated")
        self.assertTrue(diff_by_id["browser-profile-checker"]["preserved"])
        self.assertEqual(diff_by_id["browser-profile-checker"]["lost"], [])
        self.assertEqual(diff_by_id["browser-profile-checker"]["diff"]["steps_added"], ["输出修复建议"])
        self.assertEqual(diff_by_id["release-notes-writer"]["diff"]["aliases_added"], ["changelog-drafter"])
        self.assertEqual(diff_by_id["log-analyzer"]["change"], "unchanged")
        self.assertEqual(diff_by_id[homonym["target"]]["change"], "created")
        self.assertIn("release-notes-writer", diff["before"])
        self.assertIn(homonym["target"], diff["after"])

        reuse = report["reuse"]
        self.assertEqual(reuse["candidates"], 3)
        self.assertEqual(reuse["created"], 0)
        self.assertEqual(reuse["merged"], 1)
        self.assertEqual(reuse["updated"], 1)
        self.assertEqual(reuse["kept_separate"], 1)
        self.assertEqual(reuse["conflicts"], 0)
        self.assertEqual(reuse["duplicate_candidates"], 2)
        self.assertAlmostEqual(reuse["duplicate_rate"], 2 / 3)
        for example_id in ("example-release-1", "example-browser-1", "example-log-offline-1", "example-changelog-2"):
            self.assertIn(example_id, reuse["old_example_refs"])
        estimate = reuse["offline_rework_estimate"]
        self.assertIn("offline", estimate["basis"])
        self.assertEqual(estimate["units"], 2)
        self.assertEqual(estimate["estimated_minutes_saved"], 2 * estimate["unit_minutes"])

        status, _ = self.run_json(["status", "--store", self.store], 0)
        self.assertEqual(status["state_sha256"], report["state_sha256"])
        self.assertEqual(len(status["entries"]), 4)

    def test_synonym_pair_merges_into_single_entry(self):
        report, _ = self.run_json(["apply", "--store", self.store,
                                   "--input", FIXTURES / "synonym_pair_manifest.json"], 0)
        decisions = self.decisions_by_id(report)
        self.assertEqual(decisions["cand-alpha-one"]["decision"], "created")
        self.assertEqual(decisions["cand-alpha-one"]["target"], "synthetic-alpha-one")
        self.assertEqual(decisions["cand-alpha-two"]["decision"], "merged_synonym")
        self.assertEqual(decisions["cand-alpha-two"]["target"], "synthetic-alpha-one")
        entries = self.entries()
        self.assertEqual(list(entries), ["synthetic-alpha-one"])
        entry = entries["synthetic-alpha-one"]
        self.assertEqual([source["candidate_id"] for source in entry["sources"]],
                         ["cand-alpha-one", "cand-alpha-two"])
        self.assertEqual(entry["aliases"], ["synthetic-alpha-two"])
        self.assertEqual(entry["dependencies"], ["dep-a", "dep-b"])
        self.assertEqual([ex["id"] for ex in entry["examples"]], ["example-alpha-1", "example-alpha-2"])
        self.assertEqual(report["reuse"]["created"], 1)
        self.assertEqual(report["reuse"]["merged"], 1)
        self.assertAlmostEqual(report["reuse"]["duplicate_rate"], 0.5)
        self.assertTrue(report["catalog_diff"]["capabilities_preserved"])

    def test_conflict_preserves_differences_and_existing_entry(self):
        self.seed()
        before = snapshot_tree(self.store)
        report, result = self.run_json(["apply", "--store", self.store,
                                        "--input", FIXTURES / "conflict_manifest.json"], 1)
        self.assertFalse(report["ok"])
        self.assertEqual(report["exit_code"], 1)
        decision = self.decisions_by_id(report)["cand-log-analyzer-conflict"]
        self.assertEqual(decision["decision"], "conflict_preserved")
        self.assertEqual(decision["target"], "log-analyzer")
        self.assertEqual(decision["reasons"], ["same_name_overlapping_scope"])
        self.assertEqual(len(report["conflicts"]), 1)
        conflict = report["conflicts"][0]
        self.assertEqual(conflict["reason"], "same_name_overlapping_scope")
        self.assertEqual(conflict["target"], "log-analyzer")
        self.assertEqual(conflict["candidate"]["behavior"], ["统计离线日志中的错误码分布"])
        self.assertIn("输出排查摘要", conflict["differences"]["steps_missing_from_candidate"])
        self.assertIn("统计错误码分布", conflict["differences"]["steps_added"])
        after = snapshot_tree(self.store)
        self.assertEqual(after["entries/log-analyzer.json"], before["entries/log-analyzer.json"])
        self.assertEqual(sorted(path for path in after if path.startswith("entries/")),
                         sorted(path for path in before if path.startswith("entries/")))

        status, _ = self.run_json(["status", "--store", self.store], 1)
        self.assertFalse(status["ok"])
        self.assertEqual(len(status["conflicts"]), 1)
        self.assertEqual(status["conflicts"][0]["batch_sha256"], report["batch_sha256"])

        replay_report, replay_result = self.run_json(
            ["apply", "--store", self.store, "--input", FIXTURES / "conflict_manifest.json"], 1)
        self.assertEqual(replay_report, report)
        self.assertEqual(replay_result.stdout, result.stdout)
        self.assertEqual(snapshot_tree(self.store), after)

    def test_idempotent_second_apply_replays_and_keeps_bytes(self):
        seed_report, seed_result = self.run_json(["apply", "--store", self.store,
                                                  "--input", FIXTURES / "seed_manifest.json"], 0)
        first, first_result = self.run_json(["apply", "--store", self.store,
                                             "--input", FIXTURES / "admit02_manifest.json"], 0)
        first_status, first_status_result = self.run_json(["status", "--store", self.store], 0)
        first_tree = snapshot_tree(self.store)

        second, second_result = self.run_json(["apply", "--store", self.store,
                                               "--input", FIXTURES / "admit02_manifest.json"], 0)
        self.assertEqual(second_result.stdout, first_result.stdout)
        self.assertEqual(second, first)
        self.assertEqual(snapshot_tree(self.store), first_tree)
        status, status_result = self.run_json(["status", "--store", self.store], 0)
        self.assertEqual(status_result.stdout, first_status_result.stdout)
        self.assertEqual(status, first_status)

        entries = self.entries()
        self.assertEqual(len(entries), 4)
        self.assertEqual(len(entries["browser-profile-checker"]["steps"]), 4)
        self.assertEqual(len(entries["release-notes-writer"]["sources"]), 2)
        self.assertEqual(len(entries["release-notes-writer"]["examples"]), 2)

        seed_replay, seed_replay_result = self.run_json(["apply", "--store", self.store,
                                                         "--input", FIXTURES / "seed_manifest.json"], 0)
        self.assertEqual(seed_replay_result.stdout, seed_result.stdout)
        self.assertEqual(seed_replay, seed_report)
        self.assertEqual(snapshot_tree(self.store), first_tree)

    def test_plan_is_read_only_and_predicts_conflicts(self):
        planned, _ = self.run_json(["plan", "--store", self.store,
                                    "--input", FIXTURES / "admit02_manifest.json"], 0)
        self.assertEqual(planned["mode"], "plan")
        self.assertEqual(len(planned["decisions"]), 3)
        self.assertFalse(self.store.exists())

        self.seed()
        before = snapshot_tree(self.store)
        conflict_plan, _ = self.run_json(["plan", "--store", self.store,
                                          "--input", FIXTURES / "conflict_manifest.json"], 1)
        self.assertFalse(conflict_plan["ok"])
        self.assertEqual(conflict_plan["conflicts"][0]["reason"], "same_name_overlapping_scope")
        self.assertEqual(snapshot_tree(self.store), before)

        ok_plan, _ = self.run_json(["plan", "--store", self.store,
                                    "--input", FIXTURES / "admit02_manifest.json"], 0)
        self.assertTrue(ok_plan["ok"])
        decisions = self.decisions_by_id(ok_plan)
        self.assertEqual(decisions["cand-changelog-drafter"]["decision"], "merged_synonym")
        self.assertEqual(decisions["cand-live-log-analyzer"]["decision"], "kept_separate")
        self.assertEqual(decisions["cand-browser-profile-extend"]["decision"], "updated_extension")
        self.assertEqual(snapshot_tree(self.store), before)

    def test_privacy_redaction_rejection_and_scan(self):
        marker = read_json(FIXTURES / "markers.json")[0]
        digest = sha256_text(marker)
        report, result = self.run_json(["apply", "--store", self.store,
                                        "--input", FIXTURES / "privacy_manifest.json"], 1)
        self.assertFalse(report["ok"])
        self.assertEqual(report["marker_digests"], [digest])
        self.assertEqual(len(report["rejections"]), 1)
        rejection = report["rejections"][0]
        self.assertEqual(rejection["reason"], "privacy_identifier")
        self.assertEqual(rejection["marker_digests"], [digest])
        decisions = self.decisions_by_id(report)
        self.assertEqual(decisions["cand-privacy-text"]["decision"], "created")
        self.assertEqual(decisions["cand-privacy-identifier"]["decision"], "rejected_privacy")

        entries = self.entries()
        self.assertEqual(list(entries), ["privacy-checker-demo"])
        entry = entries["privacy-checker-demo"]
        self.assertEqual(entry["behavior"], ["包含 [REDACTED] 的合成行为"])
        self.assertEqual(entry["steps"][0], "使用 [REDACTED] 做合成校验")
        self.assertEqual(entry["examples"][0]["ref"], "synthetic/new-example/[REDACTED]-1")
        self.assertEqual(entry["sources"][0]["source"]["agent"], "agent-[REDACTED]")

        haystacks = [result.stdout, result.stderr, json.dumps(report, ensure_ascii=False)]
        for path in self.store.rglob("*"):
            if path.is_file():
                haystacks.append(path.read_text(encoding="utf-8"))
        for text in haystacks:
            self.assertNotIn(marker, text.lower())

        clean, clean_result = self.run_json(["scan", "--dir", FIXTURES / "scan_clean",
                                             "--markers-file", FIXTURES / "markers.json"], 0)
        self.assertTrue(clean["clean"])
        self.assertEqual(clean["matches"], [])
        self.assertEqual(clean["markers_checked"], 1)

        dirty, dirty_result = self.run_json(["scan", "--dir", FIXTURES / "scan_dirty",
                                             "--markers-file", FIXTURES / "markers.json"], 1)
        self.assertFalse(dirty["clean"])
        self.assertEqual(dirty["matches"], [{"path": "dirty.txt", "marker_sha256": digest}])
        self.assertNotIn(marker, dirty_result.stdout.lower())
        self.assertNotIn(marker, dirty_result.stderr.lower())

    def test_privacy_residual_scan_fails_closed_without_writing(self):
        self.seed()
        before = snapshot_tree(self.store)
        manifest = write_json(self.tmp / "collision_manifest.json", {
            "schema": 1,
            "sensitive_markers": ["release-notes-writer"],
            "candidates": [{
                "id": "cand-clean-text",
                "name": "clean-synthetic-skill",
                "scope": {"conditions": ["合成条件"], "projects": [], "roles": []},
                "triggers": ["合成触发"],
                "behavior": ["合成行为"],
                "steps": ["合成步骤"],
                "dependencies": [],
                "examples": [],
            }],
        })
        result = self.cli("apply", "--store", self.store, "--input", manifest, "--json")
        self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
        payload = json.loads(result.stdout)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], 2)
        self.assertTrue(result.stderr.startswith("error:"))
        self.assertNotIn("release-notes-writer", result.stdout + result.stderr)
        self.assertEqual(snapshot_tree(self.store), before)

    def test_validation_errors_exit_two_and_zero_writes(self):
        invalid_inputs = [
            FIXTURES / "invalid_unknown_field.json",
            FIXTURES / "invalid_bad_name.json",
            FIXTURES / "invalid_duplicate_id.json",
            FIXTURES / "invalid_schema.json",
            FIXTURES / "invalid_json.json",
            FIXTURES / "missing_manifest.json",
        ]
        for manifest in invalid_inputs:
            with self.subTest(manifest=manifest.name):
                store = self.tmp / f"store-{manifest.stem}"
                result = self.cli("apply", "--store", store, "--input", manifest, "--json")
                self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
                payload = json.loads(result.stdout)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["schema"], 1)
                self.assertEqual(payload["error"]["code"], 2)
                self.assertTrue(payload["error"]["message"])
                self.assertTrue(result.stderr.startswith("error:"))
                self.assertFalse(store.exists())

        self.seed()
        before = snapshot_tree(self.store)
        bad_result = self.cli("apply", "--store", self.store,
                              "--input", FIXTURES / "invalid_unknown_field.json", "--json")
        self.assertEqual(bad_result.returncode, 2)
        self.assertEqual(snapshot_tree(self.store), before)

        missing_status = self.cli("status", "--store", self.tmp / "absent-store", "--json")
        self.assertEqual(missing_status.returncode, 2)
        self.assertEqual(json.loads(missing_status.stdout)["error"]["code"], 2)
        self.assertTrue(missing_status.stderr.startswith("error:"))

        usage = self.cli("apply", "--store", self.store, "--bogus", "--json")
        self.assertEqual(usage.returncode, 2)
        self.assertEqual(json.loads(usage.stdout)["error"]["code"], 2)
        self.assertTrue(usage.stderr.startswith("error:"))

    def test_deterministic_across_candidate_order_and_stores(self):
        manifest = read_json(FIXTURES / "admit02_manifest.json")
        reversed_manifest = dict(manifest)
        reversed_manifest["candidates"] = list(reversed(manifest["candidates"]))
        reordered_path = write_json(self.tmp / "reordered_manifest.json", reversed_manifest)
        store_a = self.tmp / "store-a"
        store_b = self.tmp / "store-b"
        self.run_json(["apply", "--store", store_a, "--input", FIXTURES / "seed_manifest.json"], 0)
        self.run_json(["apply", "--store", store_b, "--input", FIXTURES / "seed_manifest.json"], 0)
        report_a, result_a = self.run_json(["apply", "--store", store_a,
                                            "--input", FIXTURES / "admit02_manifest.json"], 0)
        report_b, result_b = self.run_json(["apply", "--store", store_b,
                                            "--input", reordered_path], 0)
        self.assertEqual(result_a.stdout, result_b.stdout)
        self.assertEqual(report_a, report_b)
        self.assertEqual(snapshot_tree(store_a), snapshot_tree(store_b))
        status_a = self.run_json(["status", "--store", store_a], 0)[1].stdout
        status_b = self.run_json(["status", "--store", store_b], 0)[1].stdout
        self.assertEqual(status_a, status_b)

    def test_status_reuse_aggregate_and_human_output(self):
        self.seed()
        self.run_json(["apply", "--store", self.store, "--input", FIXTURES / "admit02_manifest.json"], 0)
        status, _ = self.run_json(["status", "--store", self.store], 0)
        self.assertTrue(status["ok"])
        self.assertEqual(len(status["entries"]), 4)
        for entry in status["entries"]:
            self.assertRegex(entry["fingerprint"], r"^[0-9a-f]{64}$")
            self.assertGreaterEqual(entry["source_count"], 1)
        self.assertRegex(status["state_sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(status["ledger_sha256"], r"^[0-9a-f]{64}$")
        reuse = status["reuse"]
        self.assertEqual(reuse["batches"], 2)
        self.assertEqual(reuse["candidates"], 6)
        self.assertEqual(reuse["created"], 3)
        self.assertEqual(reuse["merged"], 1)
        self.assertEqual(reuse["updated"], 1)
        self.assertEqual(reuse["kept_separate"], 1)
        self.assertEqual(reuse["duplicate_candidates"], 2)
        self.assertAlmostEqual(reuse["duplicate_rate"], 2 / 6)
        self.assertEqual(reuse["offline_rework_estimate"]["units"], 2)

        human = self.cli("status", "--store", self.store)
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("entries: 4", human.stdout)
        self.assertIn("state:", human.stdout)

        human_plan = self.cli("plan", "--store", self.store,
                              "--input", FIXTURES / "conflict_manifest.json")
        self.assertEqual(human_plan.returncode, 1, human_plan.stderr)
        self.assertIn("conflict_preserved", human_plan.stdout)
        self.assertIn("conflicts: 1", human_plan.stdout)

    def test_apply_writes_optional_report_file(self):
        report_path = self.tmp / "reports" / "admit02.json"
        report, result = self.run_json(["apply", "--store", self.store,
                                        "--input", FIXTURES / "admit02_manifest.json",
                                        "--report", report_path], 0)
        self.assertEqual(read_json(report_path), report)
        self.assertEqual(report_path.read_text(encoding="utf-8"), result.stdout)
        before = report_path.read_bytes()
        self.run_json(["apply", "--store", self.store,
                       "--input", FIXTURES / "admit02_manifest.json",
                       "--report", report_path], 0)
        self.assertEqual(report_path.read_bytes(), before)

    def test_validation_error_messages_redact_unknown_field_markers(self):
        marker = read_json(FIXTURES / "markers.json")[0]
        base_candidate = {
            "id": "cand-probe",
            "name": "probe-skill",
            "scope": {"conditions": ["合成条件"], "projects": [], "roles": []},
            "triggers": ["合成触发"],
            "behavior": ["合成行为"],
            "steps": ["合成步骤"],
            "dependencies": [],
            "examples": [],
            "source": {"agent": "agent-probe"},
        }
        unknown_key = f"extra-{marker}"
        cases = {}
        manifest_unknown = {
            "schema": 1,
            "sensitive_markers": [marker],
            "candidates": [base_candidate],
        }
        manifest_unknown[unknown_key] = "x"
        cases["manifest"] = manifest_unknown

        candidate_unknown = copy.deepcopy(base_candidate)
        candidate_unknown[unknown_key] = "x"
        cases["candidate"] = {
            "schema": 1,
            "sensitive_markers": [marker],
            "candidates": [candidate_unknown],
        }

        scope_unknown = copy.deepcopy(base_candidate)
        scope_unknown["scope"][unknown_key] = ["x"]
        cases["scope"] = {
            "schema": 1,
            "sensitive_markers": [marker],
            "candidates": [scope_unknown],
        }

        source_unknown = copy.deepcopy(base_candidate)
        source_unknown["source"][unknown_key] = "x"
        cases["source"] = {
            "schema": 1,
            "sensitive_markers": [marker],
            "candidates": [source_unknown],
        }

        for label, payload in cases.items():
            with self.subTest(probe=label, store="fresh"):
                manifest = write_json(self.tmp / f"probe-{label}.json", payload)
                store = self.tmp / f"probe-store-{label}"
                result = self.cli("apply", "--store", store, "--input", manifest, "--json")
                self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
                error_payload = json.loads(result.stdout)
                self.assertEqual(error_payload["error"]["code"], 2)
                self.assertIn("[REDACTED]", error_payload["error"]["message"])
                self.assertTrue(result.stderr.startswith("error:"))
                self.assertNotIn(marker, (result.stdout + result.stderr).lower())
                self.assertFalse(store.exists())

        self.seed()
        before = snapshot_tree(self.store)
        for label, payload in cases.items():
            with self.subTest(probe=label, store="seeded"):
                manifest = write_json(self.tmp / f"probe-seeded-{label}.json", payload)
                result = self.cli("apply", "--store", self.store, "--input", manifest, "--json")
                self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
                self.assertNotIn(marker, (result.stdout + result.stderr).lower())
                self.assertEqual(snapshot_tree(self.store), before)

    def test_unicode_output_under_non_utf8_environments(self):
        manifest = write_json(self.tmp / "unicode_manifest.json", {
            "schema": 1,
            "sensitive_markers": [],
            "candidates": [{
                "id": "cand-unicode-output",
                "name": "unicode-output",
                "scope": {"conditions": ["合成条件 🚀"], "projects": [], "roles": []},
                "triggers": ["发布 🚀 通知"],
                "behavior": ["生成 📝 摘要"],
                "steps": ["读取 🚀 日志", "输出 📝 摘要"],
                "dependencies": ["dep-😀"],
                "examples": [{"id": "example-🚀", "ref": "synthetic/🚀/example"}],
            }],
        })
        environments = {
            "default": child_env(),
            "gbk": child_env(PYTHONIOENCODING="gbk"),
            "cp1252": child_env(PYTHONIOENCODING="cp1252"),
        }
        for label, env in environments.items():
            with self.subTest(env=label):
                store = self.tmp / f"store-{label}"
                first = self.cli("apply", "--store", store, "--input", manifest, "--json", env=env)
                self.assertEqual(first.returncode, 0, first.stderr or first.stdout)
                report = json.loads(first.stdout)
                self.assertTrue(report["ok"])
                entries = {
                    path.stem: read_json(path)
                    for path in sorted((store / "entries").glob("*.json"))
                }
                entry = entries["unicode-output"]
                self.assertIn("🚀", entry["triggers"][0])
                self.assertEqual(entry["steps"], ["读取 🚀 日志", "输出 📝 摘要"])
                tree = snapshot_tree(store)
                second = self.cli("apply", "--store", store, "--input", manifest, "--json", env=env)
                self.assertEqual(second.returncode, 0, second.stderr or second.stdout)
                self.assertEqual(second.stdout, first.stdout)
                self.assertEqual(snapshot_tree(store), tree)
                status = self.cli("status", "--store", store, "--json", env=env)
                self.assertEqual(status.returncode, 0, status.stderr or status.stdout)
                status_payload = json.loads(status.stdout)
                self.assertEqual(len(status_payload["entries"]), 1)
                human = self.cli("status", "--store", store, env=env)
                self.assertEqual(human.returncode, 0, human.stderr or human.stdout)
                self.assertIn("entries: 1", human.stdout)

    def test_capability_loss_negative_diff_detection(self):
        module = load_dedup_module()
        self.seed()
        base = self.entries()["browser-profile-checker"]
        entry_id = base["id"]
        before = copy.deepcopy(base)

        def mutated(**updates):
            after = copy.deepcopy(before)
            for key, value in updates.items():
                after[key] = value
            return after

        cases = {}
        cases["steps_missing"] = (mutated(steps=before["steps"][:-1]), f"step:{before['steps'][-1]}")
        reordered_steps = [before["steps"][1], before["steps"][0], *before["steps"][2:]]
        cases["steps_reordered"] = (mutated(steps=reordered_steps), "steps_order")
        cases["scope_missing"] = (
            mutated(scope={**before["scope"], "conditions": []}),
            f"scope.conditions:{before['scope']['conditions'][0]}",
        )
        cases["triggers_missing"] = (
            mutated(triggers=before["triggers"][1:]),
            f"trigger:{before['triggers'][0]}",
        )
        cases["behavior_missing"] = (
            mutated(behavior=before["behavior"][1:]),
            f"behavior:{before['behavior'][0]}",
        )
        cases["dependencies_missing"] = (
            mutated(dependencies=before["dependencies"][1:]),
            f"dependency:{before['dependencies'][0]}",
        )
        cases["examples_missing"] = (
            mutated(examples=before["examples"][1:]),
            f"example:{before['examples'][0]['id']}",
        )
        changed_examples = copy.deepcopy(before["examples"])
        changed_examples[0]["ref"] = "synthetic/old-example/browser-changed"
        cases["examples_changed"] = (
            mutated(examples=changed_examples),
            f"example:{before['examples'][0]['id']}",
        )
        cases["name_changed"] = (mutated(name="renamed-browser-checker"), f"name:{before['name']}")

        alias_before = copy.deepcopy(before)
        alias_before["aliases"] = ["legacy-browser-alias"]
        alias_after = copy.deepcopy(alias_before)
        alias_after["aliases"] = []
        alias_diff = module.diff_entry_pair(alias_before, alias_after)
        self.assertFalse(alias_diff["preserved"])
        self.assertEqual(alias_diff["lost"], ["alias:legacy-browser-alias"])
        self.assertEqual(alias_diff["change"], "updated")
        self.assertFalse(
            module.diff_catalogs({entry_id: alias_before}, {entry_id: alias_after})["capabilities_preserved"]
        )

        for label, (after, expected_lost) in cases.items():
            with self.subTest(case=label):
                diff = module.diff_entry_pair(before, after)
                self.assertFalse(diff["preserved"])
                self.assertIn(expected_lost, diff["lost"])
                self.assertEqual(diff["change"], "updated")
                catalogs = module.diff_catalogs({entry_id: before}, {entry_id: after})
                self.assertFalse(catalogs["capabilities_preserved"])
                self.assertEqual(catalogs["entries"][0]["id"], entry_id)
                self.assertFalse(catalogs["entries"][0]["preserved"])
                self.assertIn(expected_lost, catalogs["entries"][0]["lost"])

        identical = module.diff_entry_pair(before, copy.deepcopy(before))
        self.assertTrue(identical["preserved"])
        self.assertEqual(identical["lost"], [])
        self.assertEqual(identical["change"], "unchanged")
        self.assertTrue(
            module.diff_catalogs({entry_id: before}, {entry_id: copy.deepcopy(before)})["capabilities_preserved"]
        )

        removed = module.diff_catalogs({entry_id: before}, {})
        self.assertFalse(removed["capabilities_preserved"])
        self.assertEqual(removed["entries"][0]["change"], "removed")
        self.assertFalse(removed["entries"][0]["preserved"])
        self.assertEqual(removed["entries"][0]["lost"], ["entry"])

    def test_input_contract_limits_and_markers(self):
        manifest = read_json(FIXTURES / "seed_manifest.json")
        manifest["sensitive_markers"] = []
        empty_markers_manifest = write_json(self.tmp / "empty_markers_manifest.json", manifest)
        self.run_json(["apply", "--store", self.store, "--input", empty_markers_manifest], 0)

        empty_list = write_json(self.tmp / "markers_empty_list.json", [])
        empty_object = write_json(self.tmp / "markers_empty_object.json", {"sensitive_markers": []})
        for markers_file in (empty_list, empty_object):
            with self.subTest(markers=markers_file.name):
                result = self.cli("scan", "--dir", FIXTURES / "scan_clean",
                                  "--markers-file", markers_file, "--json")
                self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
                self.assertEqual(json.loads(result.stdout)["error"]["code"], 2)
                self.assertTrue(result.stderr.startswith("error:"))

        marker = read_json(FIXTURES / "markers.json")[0]
        extra_markers = write_json(self.tmp / "markers_extra.json", {
            "sensitive_markers": [marker],
            "ignored_extra": "x",
        })
        clean, _ = self.run_json(["scan", "--dir", FIXTURES / "scan_clean",
                                  "--markers-file", extra_markers], 0)
        self.assertTrue(clean["clean"])
        self.assertEqual(clean["markers_checked"], 1)

        oversized = read_json(FIXTURES / "seed_manifest.json")
        oversized["candidates"][0]["behavior"] = ["x" * (1024 * 1024 + 100)]
        oversized_path = self.tmp / "oversized_manifest.json"
        oversized_path.write_text(json.dumps(oversized, ensure_ascii=False), encoding="utf-8")
        oversized_store = self.tmp / "oversized-store"
        result = self.cli("apply", "--store", oversized_store,
                          "--input", oversized_path, "--json")
        self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["error"]["code"], 2)
        self.assertIn("exceeds 1 MiB", payload["error"]["message"])
        self.assertFalse(oversized_store.exists())

    def test_conflict_resolved_plan_but_same_manifest_replay_keeps_history(self):
        self.seed()
        conflict_report, conflict_result = self.run_json(
            ["apply", "--store", self.store, "--input", FIXTURES / "conflict_manifest.json"], 1)
        self.assertEqual(conflict_report["conflicts"][0]["reason"], "same_name_overlapping_scope")
        conflict_manifest = read_json(FIXTURES / "conflict_manifest.json")
        candidate = conflict_manifest["candidates"][0]
        entry_path = self.store / "entries" / "log-analyzer.json"
        entry = read_json(entry_path)
        entry["behavior"] = copy.deepcopy(candidate["behavior"])
        entry["steps"] = copy.deepcopy(candidate["steps"])
        entry_path.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        resolved_tree = snapshot_tree(self.store)
        plan, _ = self.run_json(["plan", "--store", self.store,
                                 "--input", FIXTURES / "conflict_manifest.json"], 0)
        decision = self.decisions_by_id(plan)["cand-log-analyzer-conflict"]
        self.assertEqual(decision["decision"], "merged_duplicate")
        self.assertEqual(decision["target"], "log-analyzer")
        replay, replay_result = self.run_json(
            ["apply", "--store", self.store, "--input", FIXTURES / "conflict_manifest.json"], 1)
        self.assertEqual(replay, conflict_report)
        self.assertEqual(replay_result.stdout, conflict_result.stdout)
        self.assertEqual(snapshot_tree(self.store), resolved_tree)

    def test_argparse_error_messages_redact_declared_markers(self):
        marker = read_json(FIXTURES / "markers.json")[0]
        manifest_payload = read_json(FIXTURES / "seed_manifest.json")
        manifest_payload["sensitive_markers"] = [marker]
        manifest = write_json(self.tmp / "argparse_markers_manifest.json", manifest_payload)
        unknown = f"--extra-{marker}"
        cases = {
            "separate": ["apply", "--store", self.store, "--input", manifest, unknown, "--json"],
            "equals": ["apply", "--store", self.store, f"--input={manifest}", unknown, "--json"],
            "unknown_before_input": ["apply", "--store", self.store, unknown, "--input", manifest, "--json"],
        }
        for label, args in cases.items():
            with self.subTest(case=label):
                result = self.cli(*args)
                self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
                payload = json.loads(result.stdout)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error"]["code"], 2)
                self.assertIn("usage error", payload["error"]["message"])
                self.assertIn("[REDACTED]", payload["error"]["message"])
                self.assertTrue(result.stderr.startswith("error:"))
                self.assertIn("[REDACTED]", result.stderr)
                self.assertNotIn(marker, (result.stdout + result.stderr).lower())
                self.assertFalse(self.store.exists())

        markers_case = self.cli(
            "scan", "--dir", FIXTURES / "scan_clean",
            "--markers-file", FIXTURES / "markers.json", unknown, "--json",
        )
        self.assertEqual(markers_case.returncode, 2, markers_case.stderr or markers_case.stdout)
        markers_payload = json.loads(markers_case.stdout)
        self.assertEqual(markers_payload["error"]["code"], 2)
        self.assertIn("[REDACTED]", markers_payload["error"]["message"])
        self.assertNotIn(marker, (markers_case.stdout + markers_case.stderr).lower())

        ordinary = self.cli("apply", "--store", self.store, "--input", manifest, "--bogus", "--json")
        self.assertEqual(ordinary.returncode, 2, ordinary.stderr or ordinary.stdout)
        ordinary_payload = json.loads(ordinary.stdout)
        self.assertIn("--bogus", ordinary_payload["error"]["message"])
        self.assertNotIn("[REDACTED]", ordinary_payload["error"]["message"])
        self.assertTrue(ordinary.stderr.startswith("error:"))
        self.assertFalse(self.store.exists())

    def test_corrupted_ledger_report_shape_returns_structured_error(self):
        self.seed()
        ledger_path = self.store / "ledger.json"
        valid_ledger = read_json(ledger_path)
        batch_key = next(iter(valid_ledger["batches"]))
        marker = read_json(FIXTURES / "markers.json")[0]

        def report_of(ledger):
            return ledger["batches"][batch_key]["report"]

        def conflicts_string(ledger):
            report_of(ledger)["conflicts"] = f"broken-{marker}"

        def conflicts_int_item(ledger):
            report_of(ledger)["conflicts"] = [123]

        def conflict_missing_candidate(ledger):
            report_of(ledger)["conflicts"] = [{"target": "log-analyzer"}]

        def reuse_candidates_string(ledger):
            report_of(ledger)["reuse"]["candidates"] = "x"

        def reuse_missing_key(ledger):
            del report_of(ledger)["reuse"]["merged"]

        def missing_batch_field(ledger):
            del ledger["batches"][batch_key]["marker_digests"]

        def batch_marker_digests_string(ledger):
            ledger["batches"][batch_key]["marker_digests"] = f"broken-{marker}"

        def batch_marker_digests_int_item(ledger):
            ledger["batches"][batch_key]["marker_digests"] = [123]

        def batch_marker_digests_none_item(ledger):
            ledger["batches"][batch_key]["marker_digests"] = [None]

        def report_marker_digests_string(ledger):
            report_of(ledger)["marker_digests"] = f"broken-{marker}"

        def report_marker_digests_int_item(ledger):
            report_of(ledger)["marker_digests"] = [123]

        def report_marker_digests_missing(ledger):
            del report_of(ledger)["marker_digests"]

        def report_decisions_missing(ledger):
            del report_of(ledger)["decisions"]

        def report_decisions_string(ledger):
            report_of(ledger)["decisions"] = f"broken-{marker}"

        def decision_missing_target_key(ledger):
            del report_of(ledger)["decisions"][0]["target"]

        def decision_target_type_int(ledger):
            report_of(ledger)["decisions"][0]["target"] = 123

        def decision_target_empty_string(ledger):
            report_of(ledger)["decisions"][0]["target"] = ""

        def decision_missing_candidate_id_key(ledger):
            del report_of(ledger)["decisions"][0]["candidate_id"]

        def decision_missing_decision_key(ledger):
            del report_of(ledger)["decisions"][0]["decision"]

        cases = {
            "conflicts_string": conflicts_string,
            "conflicts_int_item": conflicts_int_item,
            "conflict_missing_candidate": conflict_missing_candidate,
            "reuse_candidates_string": reuse_candidates_string,
            "reuse_missing_key": reuse_missing_key,
            "missing_batch_field": missing_batch_field,
            "batch_marker_digests_string": batch_marker_digests_string,
            "batch_marker_digests_int_item": batch_marker_digests_int_item,
            "batch_marker_digests_none_item": batch_marker_digests_none_item,
            "report_marker_digests_string": report_marker_digests_string,
            "report_marker_digests_int_item": report_marker_digests_int_item,
            "report_marker_digests_missing": report_marker_digests_missing,
            "report_decisions_missing": report_decisions_missing,
            "report_decisions_string": report_decisions_string,
            "decision_missing_target_key": decision_missing_target_key,
            "decision_target_type_int": decision_target_type_int,
            "decision_target_empty_string": decision_target_empty_string,
            "decision_missing_candidate_id_key": decision_missing_candidate_id_key,
            "decision_missing_decision_key": decision_missing_decision_key,
        }
        routes = {
            "status_json": ("status", "--store", self.store, "--json"),
            "apply_json": (
                "apply", "--store", self.store,
                "--input", FIXTURES / "seed_manifest.json", "--json",
            ),
            "apply_human": (
                "apply", "--store", self.store,
                "--input", FIXTURES / "seed_manifest.json",
            ),
        }
        for label, mutate in cases.items():
            ledger = copy.deepcopy(valid_ledger)
            mutate(ledger)
            write_json(ledger_path, ledger)
            before = snapshot_tree(self.store)
            for route_label, args in routes.items():
                with self.subTest(case=label, route=route_label):
                    result = self.cli(*args)
                    self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
                    if route_label.endswith("_json"):
                        payload = json.loads(result.stdout)
                        self.assertFalse(payload["ok"])
                        self.assertEqual(payload["error"]["code"], 2)
                        self.assertIn("invalid store ledger", payload["error"]["message"])
                    else:
                        self.assertEqual(result.stdout, "")
                    self.assertTrue(result.stderr.startswith("error:"))
                    self.assertIn("invalid store ledger", result.stderr)
                    self.assertNotIn("Traceback", result.stderr + result.stdout)
                    self.assertNotIn(marker, (result.stdout + result.stderr).lower())
                    self.assertEqual(snapshot_tree(self.store), before)

        write_json(ledger_path, valid_ledger)
        restored, _ = self.run_json(["status", "--store", self.store], 0)
        self.assertTrue(restored["ok"])


if __name__ == "__main__":
    unittest.main()
