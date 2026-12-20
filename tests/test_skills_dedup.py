import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "skills_dedup.py"
FIXTURES = ROOT / "tests" / "fixtures" / "skills_dedup"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *[str(arg) for arg in args]],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            creationflags=NO_WINDOW,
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


if __name__ == "__main__":
    unittest.main()
