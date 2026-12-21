import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "skills_learn.py"
FIXTURES = ROOT / "tests" / "fixtures" / "skills_learn"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def child_env(**overrides):
    env = os.environ.copy()
    env.pop("PYTHONUTF8", None)
    env.pop("PYTHONIOENCODING", None)
    env.update(overrides)
    return env


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def folded(text):
    return "".join(char for char in text if not char.isspace()).casefold()


class SkillsLearnTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)

    def cli(self, *args, env=None):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *[str(arg) for arg in args]],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            creationflags=NO_WINDOW,
            env=env if env is not None else None,
        )

    def run_json(self, args, code):
        result = self.cli(*args, "--json")
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        return json.loads(result.stdout)

    def read_store(self, store):
        return read_json(Path(store) / "state.json")

    def pipeline(self, store, manifest, project_write=(), ingest_code=0, route_code=0, admit_code=0):
        ingest = self.run_json(["ingest", "--store", store, "--input", manifest], ingest_code)
        route_args = ["route", "--store", store]
        for project in project_write:
            route_args.extend(["--project-write", project])
        route = self.run_json(route_args, route_code)
        admit = self.run_json(["admit", "--store", store], admit_code)
        return ingest, route, admit

    def complete_record(self, problem, **overrides):
        record = {
            "problem": problem,
            "use_when": ["合成适用条件"],
            "avoid_when": ["合成不适用条件"],
            "steps": ["合成步骤一", "合成步骤二"],
            "expected_result": "合成可观察结果",
            "verification": {
                "method": "合成核对方法",
                "sample": "synthetic-example-common-1",
                "authorized": True,
            },
        }
        record.update(overrides)
        return record

    def write_case(self, record, name):
        folder = self.tmp / name
        folder.mkdir()
        records_file = folder / "records.json"
        records_file.write_text(
            json.dumps({"excerpt_id": f"{name}-excerpt", "records": [record]}, ensure_ascii=False),
            encoding="utf-8",
        )
        manifest = folder / "manifest.json"
        manifest.write_text(
            json.dumps(
                {
                    "schema": 1,
                    "sources": [
                        {
                            "id": "source-1",
                            "kind": "retrospective",
                            "authorized": True,
                            "file": "records.json",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return manifest

    def test_src01_multi_source_dedupe_and_unauthorized_not_read(self):
        store = self.tmp / "store"
        manifest = FIXTURES / "sources_manifest.json"
        ingest = self.run_json(["ingest", "--store", store, "--input", manifest], 0)
        self.assertEqual(ingest["outcome"], "success")
        self.assertEqual(ingest["counts"]["sources_processed"], 4)
        self.assertEqual(ingest["counts"]["sources_skipped_unauthorized"], 1)
        self.assertEqual(ingest["counts"]["ingested_new"], 3)
        self.assertEqual(ingest["counts"]["merged_duplicates"], 1)

        state = self.read_store(store)
        self.assertEqual(len(state["candidates"]), 3)
        by_problem = {candidate["problem"]: candidate for candidate in state["candidates"].values()}

        session = by_problem["请求超时后直接重试导致重复提交"]
        self.assertTrue(session["id"].startswith("exp-"))
        self.assertEqual(len(session["sources"]), 2)
        self.assertEqual(sorted(source["agent"] for source in session["sources"]), ["agent-alpha", "agent-beta"])
        self.assertEqual(session["occurrence_count"], 5)
        self.assertTrue(session["problem"])
        self.assertTrue(session["conditions"]["use_when"])
        self.assertTrue(session["conditions"]["avoid_when"])
        self.assertTrue(session["steps"])
        self.assertTrue(session["expected_result"])
        self.assertTrue(session["verification"]["authorized"])

        skill_candidates = [
            candidate for candidate in state["candidates"].values()
            if any(source["kind"] == "existing_skill" for source in candidate["sources"])
        ]
        self.assertEqual(len(skill_candidates), 1)
        skill = skill_candidates[0]
        skill_source = next(source for source in skill["sources"] if source["kind"] == "existing_skill")
        self.assertEqual(skill_source["skill_name"], "synthetic-skill")
        self.assertRegex(skill_source["skill_version"], r"^[0-9a-f]{64}$")
        self.assertEqual(skill["problem"], "复杂改动前先用最小失败样例锁定行为")

        retro = by_problem["发布前只核对本地测试，忽略跨平台换行差异"]
        self.assertIn("failure_counterexample", retro)
        self.assertIn("success_condition", retro)

        state_path = store / "state.json"
        state_text = state_path.read_text(encoding="utf-8")
        self.assertNotIn("UNAUTHORIZED-CANARY", state_text)
        self.assertNotIn("unauthorized-session", state_text)
        before = state_path.read_bytes()

        again = self.run_json(["ingest", "--store", store, "--input", manifest], 0)
        self.assertEqual(again["counts"]["ingested_new"], 0)
        self.assertEqual(again["counts"]["merged_duplicates"], 4)
        self.assertEqual(state_path.read_bytes(), before)

        self.run_json(["route", "--store", store], 0)
        self.run_json(["admit", "--store", store], 0)
        exported = self.run_json(
            ["export", "--store", store, "--out", self.tmp / "out", "--markers-file", manifest], 0
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        self.assertEqual(len(list((self.tmp / "out" / "shared").glob("*.json"))), 3)

    def test_src02_general_project_mixed_routing_and_handoff(self):
        manifest = FIXTURES / "routing_manifest.json"
        store = self.tmp / "store"
        _ingest, route, admit = self.pipeline(
            store, manifest, ["project-alpha"], ingest_code=0, route_code=1, admit_code=1
        )
        state = self.read_store(store)
        candidates = list(state["candidates"].values())
        general = next(c for c in candidates if c["problem"] == "定时任务重跑前先读取已完成标记")
        project = next(c for c in candidates if c["problem"] == "设备节点断连后需要重建本地帧缓冲配置")
        mixed_general = next(c for c in candidates if c["problem"] == "批处理重跑前先核对已完成清单，避免重复写入")
        parts = [c for c in candidates if c.get("derived_from") == mixed_general["id"]]
        self.assertEqual(len(parts), 1)
        part = parts[0]

        self.assertEqual(general["status"], "admitted")
        self.assertEqual(general["route"]["destination"], "shared")
        self.assertEqual(general["route"]["classification"], "general")
        self.assertEqual(project["status"], "admitted")
        self.assertEqual(project["route"]["destination"], "project:project-alpha")
        self.assertEqual(project["route"]["classification"], "project_specific")
        self.assertEqual(mixed_general["status"], "admitted")
        self.assertEqual(mixed_general["route"]["destination"], "shared")
        self.assertEqual(mixed_general["route"]["classification"], "mixed")
        self.assertEqual(mixed_general["route"]["derived_parts"], [part["id"]])
        self.assertEqual(part["status"], "pending_handoff")
        self.assertEqual(part["route"]["destination"], "handoff")
        self.assertIn("missing_project_write_permission", part["route"]["reasons"])
        self.assertEqual(part["references"], [mixed_general["id"]])
        self.assertEqual(part["origin_project"], "project-beta")

        routes = {entry["id"]: entry for entry in route["routes"]}
        self.assertEqual(routes[part["id"]]["status"], "pending_handoff")
        results = {entry["id"]: entry for entry in admit["results"]}
        self.assertEqual(results[part["id"]]["status"], "pending_handoff")
        self.assertEqual(results[part["id"]]["blocked_step"], "route")

        out = self.tmp / "out-handoff"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 1
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        shared_texts = [path.read_text(encoding="utf-8") for path in sorted((out / "shared").glob("*.json"))]
        self.assertEqual(len(shared_texts), 2)
        for text in shared_texts:
            self.assertNotIn("project-alpha", text)
            self.assertNotIn("project-beta", text)
            self.assertNotIn("node-buffer-profile=stable", text)
            self.assertNotIn("batch-cursor=checkpoint-v2", text)
        self.assertTrue((out / "projects" / "project-alpha" / f"{project['id']}.json").is_file())
        handoff = read_json(out / "handoff" / f"{part['id']}.json")
        self.assertEqual(handoff["status"], "pending_handoff")
        self.assertEqual(handoff["project"], "project-beta")
        self.assertEqual(handoff["references"], [mixed_general["id"]])
        self.assertEqual(handoff["project_data"]["config"], "batch-cursor=checkpoint-v2")

        store2 = self.tmp / "store2"
        self.pipeline(store2, manifest, ["project-alpha", "project-beta"], ingest_code=0, route_code=0, admit_code=0)
        state2 = self.read_store(store2)
        candidates2 = list(state2["candidates"].values())
        mixed2 = next(c for c in candidates2 if c["problem"].startswith("批处理重跑前先核对"))
        part2 = next(c for c in candidates2 if c.get("derived_from") == mixed2["id"])
        self.assertEqual(part2["status"], "admitted")
        self.assertEqual(part2["route"]["destination"], "project:project-beta")
        self.assertEqual(part2["references"], [mixed2["id"]])

        out2 = self.tmp / "out-project"
        exported2 = self.run_json(
            ["export", "--store", store2, "--out", out2, "--markers-file", manifest], 0
        )
        self.assertTrue(exported2["marker_scan"]["clean"])
        general_export = read_json(out2 / "shared" / f"{mixed2['id']}.json")
        self.assertEqual(general_export["referenced_by"], [part2["id"]])
        self.assertNotIn("project_data", general_export)
        part_export = read_json(out2 / "projects" / "project-beta" / f"{part2['id']}.json")
        self.assertEqual(part_export["references"], [mixed2["id"]])
        self.assertEqual(part_export["project_data"]["config"], "batch-cursor=checkpoint-v2")
        for path in sorted((out2 / "shared").glob("*.json")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("batch-cursor=checkpoint-v2", text)
            self.assertNotIn("project-beta", text)

    def test_src02_migrating_experience_between_projects_reuses_shared_method(self):
        folder = self.tmp / "migration"
        folder.mkdir()
        general = {
            "problem": "断线重连后先核对已提交偏移再继续同步",
            "use_when": ["同步连接中断后恢复"],
            "avoid_when": ["只读查询"],
            "steps": ["读取已提交偏移", "只补缺失区间"],
            "expected_result": "恢复后不重复写入",
            "verification": {
                "method": "合成偏移核对",
                "sample": "synthetic-example-migrate-1",
                "authorized": True,
            },
        }
        mixed = {
            "scope": "mixed",
            "project": "project-beta",
            "problem": general["problem"],
            "use_when": general["use_when"],
            "avoid_when": general["avoid_when"],
            "steps": general["steps"],
            "expected_result": general["expected_result"],
            "verification": general["verification"],
            "project_specific": {
                "config": "beta-offset-store=checkpoint-v4",
                "steps": ["加载 beta 专用偏移检查点", "从检查点继续同步"],
            },
        }
        (folder / "alpha.json").write_text(
            json.dumps({"excerpt_id": "excerpt-alpha", "records": [general]}, ensure_ascii=False),
            encoding="utf-8",
        )
        (folder / "beta.json").write_text(
            json.dumps({"excerpt_id": "excerpt-beta", "records": [mixed]}, ensure_ascii=False),
            encoding="utf-8",
        )
        manifest = folder / "manifest.json"
        manifest.write_text(
            json.dumps(
                {
                    "schema": 1,
                    "sources": [
                        {
                            "id": "source-alpha",
                            "kind": "agent_session",
                            "agent": "agent-alpha",
                            "project": "project-alpha",
                            "authorized": True,
                            "file": "alpha.json",
                        },
                        {
                            "id": "source-beta",
                            "kind": "agent_session",
                            "agent": "agent-beta",
                            "authorized": True,
                            "file": "beta.json",
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        store = self.tmp / "store-migrate"
        ingest = self.run_json(["ingest", "--store", store, "--input", manifest], 0)
        self.assertEqual(ingest["counts"]["ingested_new"], 1)
        self.assertEqual(ingest["counts"]["merged_duplicates"], 1)
        state = self.read_store(store)
        self.assertEqual(len(state["candidates"]), 1)
        general_candidate = next(iter(state["candidates"].values()))
        self.assertEqual(len(general_candidate["sources"]), 2)
        self.assertEqual(general_candidate["occurrence_count"], 2)

        self.run_json(["route", "--store", store, "--project-write", "project-beta"], 0)
        self.run_json(["admit", "--store", store], 0)
        state = self.read_store(store)
        self.assertEqual(len(state["candidates"]), 2)
        general_candidate = next(c for c in state["candidates"].values() if not c.get("derived_from"))
        part = next(c for c in state["candidates"].values() if c.get("derived_from") == general_candidate["id"])
        self.assertEqual(general_candidate["route"]["destination"], "shared")
        self.assertEqual(part["route"]["destination"], "project:project-beta")
        self.assertEqual(part["references"], [general_candidate["id"]])

        out = self.tmp / "out-migrate"
        exported = self.run_json(["export", "--store", store, "--out", out, "--markers-file", manifest], 0)
        self.assertTrue(exported["marker_scan"]["clean"])
        shared_text = (out / "shared" / f"{general_candidate['id']}.json").read_text(encoding="utf-8")
        self.assertNotIn("project-alpha", shared_text)
        self.assertNotIn("project-beta", shared_text)
        self.assertNotIn("beta-offset-store=checkpoint-v4", shared_text)
        general_export = read_json(out / "shared" / f"{general_candidate['id']}.json")
        self.assertEqual(general_export["referenced_by"], [part["id"]])
        part_export = read_json(out / "projects" / "project-beta" / f"{part['id']}.json")
        self.assertEqual(part_export["references"], [general_candidate["id"]])
        self.assertEqual(part_export["project_data"]["config"], "beta-offset-store=checkpoint-v4")

    def test_src03_rejects_invalid_and_keeps_corrected_flow(self):
        manifest = FIXTURES / "invalid_manifest.json"
        store = self.tmp / "store"
        ingest = self.run_json(["ingest", "--store", store, "--input", manifest], 1)
        self.assertEqual(ingest["outcome"], "partial")
        self.assertEqual(ingest["counts"]["rejected"], 1)
        rejected = ingest["rejected"][0]
        self.assertTrue(rejected["candidate_id"].startswith("exp-"))
        self.assertIn("one_time_instruction", rejected["reasons"])

        state = self.read_store(store)
        self.assertEqual(len(state["candidates"]), 3)
        state_text = (store / "state.json").read_text(encoding="utf-8")
        self.assertNotIn("临时把演示端口切到 8080", state_text)

        route = self.run_json(["route", "--store", store], 1)
        self.assertEqual(route["outcome"], "partial")
        self.assertTrue(all(entry["status"] == "routed" for entry in route["routes"]))
        admit = self.run_json(["admit", "--store", store], 1)
        self.assertEqual(admit["outcome"], "partial")

        state_after = self.read_store(store)
        by_problem = {candidate["problem"]: candidate for candidate in state_after["candidates"].values()}
        unverified = by_problem["推断只要增加重试次数就能消除超时"]
        conflicting = by_problem["发布前必须跳过全部回归测试以节省时间"]
        corrected = by_problem["迁移脚本失败后直接重跑导致重复写入目标表"]

        self.assertGreaterEqual(unverified["occurrence_count"], 30)
        self.assertEqual(unverified["status"], "pending_evidence")
        self.assertEqual(unverified["admission"]["blocked_step"], "admit")
        self.assertEqual(unverified["admission"]["missing"], ["verification"])
        self.assertIn("missing:verification", unverified["admission"]["reasons"])
        self.assertEqual(len(unverified["admission"]["criteria"]), 5)
        verification_item = next(
            item for item in unverified["admission"]["criteria"] if item["criterion"] == "verification"
        )
        self.assertFalse(verification_item["satisfied"])
        self.assertTrue(verification_item["basis"])

        self.assertEqual(conflicting["status"], "pending_evidence")
        self.assertEqual(conflicting["admission"]["blocked_step"], "admit")
        self.assertIn("contradictory_evidence", conflicting["admission"]["reasons"])
        self.assertTrue(all(item["satisfied"] for item in conflicting["admission"]["criteria"]))

        self.assertEqual(corrected["status"], "admitted")
        self.assertEqual(corrected["failure_counterexample"], "失败后未核对目标表直接重跑，产生重复主键")
        self.assertEqual(corrected["success_condition"], "先核对已写入主键，仅补写缺失记录后才判定成功")

        out = self.tmp / "out"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 1
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        shared_files = sorted((out / "shared").glob("*.json"))
        self.assertEqual(len(shared_files), 1)
        corrected_export = read_json(shared_files[0])
        self.assertEqual(corrected_export["id"], corrected["id"])
        self.assertEqual(corrected_export["failure_counterexample"], corrected["failure_counterexample"])
        self.assertEqual(corrected_export["success_condition"], corrected["success_condition"])
        self.assertTrue((out / "pending" / f"{unverified['id']}.json").is_file())
        self.assertTrue((out / "pending" / f"{conflicting['id']}.json").is_file())
        out_text = "\n".join(
            path.read_text(encoding="utf-8") for path in sorted(out.rglob("*")) if path.is_file()
        )
        self.assertNotIn("临时把演示端口切到 8080", out_text)

    def test_src04_privacy_redaction_temp_auth_and_marker_scan(self):
        manifest = FIXTURES / "privacy_manifest.json"
        markers = read_json(manifest)["sensitive_markers"]
        store = self.tmp / "store"
        ingest = self.run_json(["ingest", "--store", store, "--input", manifest], 1)
        self.assertEqual(ingest["counts"]["sources_skipped_unauthorized"], 1)
        self.assertEqual(len(ingest["rejected"]), 1)
        self.assertIn("temporary_authorization", ingest["rejected"][0]["reasons"])

        state_text = (store / "state.json").read_text(encoding="utf-8")
        for marker in markers:
            self.assertNotIn(marker, state_text)
        self.assertNotIn("临时授权仅本次演练有效", state_text)
        self.assertNotIn("UNAUTHORIZED-CANARY", state_text)
        self.assertNotIn("unauthorized-privacy", state_text)

        self.run_json(["route", "--store", store, "--project-write", "project-alpha"], 1)
        self.run_json(["admit", "--store", store], 1)
        state = self.read_store(store)
        self.assertEqual(len(state["candidates"]), 2)
        self.assertEqual({candidate["status"] for candidate in state["candidates"].values()}, {"admitted"})

        out = self.tmp / "out"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 1
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        self.assertEqual(exported["marker_scan"]["markers_checked"], len(markers))
        self.assertGreater(exported["marker_scan"]["scanned_files"], 0)

        files = [path for path in sorted(out.rglob("*")) if path.is_file()]
        self.assertTrue(files)
        for path in files:
            text = path.read_text(encoding="utf-8")
            for marker in markers:
                self.assertNotIn(marker, text, f"{marker} leaked in {path.relative_to(out)}")
            self.assertNotIn("临时授权仅本次演练有效", text)
            self.assertNotIn("UNAUTHORIZED-CANARY", text)

        general = next(
            candidate for candidate in state["candidates"].values()
            if candidate["base_classification"] == "general"
        )
        shared = read_json(out / "shared" / f"{general['id']}.json")
        shared_text = json.dumps(shared, ensure_ascii=False, sort_keys=True)
        self.assertNotIn("project-alpha", shared_text)
        self.assertIn("[REDACTED]", shared_text)
        self.assertNotIn("project_data", shared)

        project = next(
            candidate for candidate in state["candidates"].values()
            if candidate["base_classification"] == "project_specific"
        )
        project_file = read_json(out / "projects" / "project-alpha" / f"{project['id']}.json")
        self.assertEqual(project_file["project"], "project-alpha")
        self.assertNotIn("SYNTH-MARK-ALPHA-7f3a", json.dumps(project_file, ensure_ascii=False))

        scan = self.run_json(["scan", "--dir", out, "--markers-file", manifest], 0)
        self.assertTrue(scan["clean"])
        self.assertGreaterEqual(scan["scanned_files"], len(files))

        dirty = self.tmp / "dirty"
        dirty.mkdir()
        (dirty / "leak.txt").write_text("prefix SYNTH-MARK-ALPHA-7f3a suffix\n", encoding="utf-8")
        bad = self.run_json(["scan", "--dir", dirty, "--markers-file", manifest], 1)
        self.assertFalse(bad["clean"])
        self.assertEqual(len(bad["matches"]), 1)
        self.assertEqual(bad["matches"][0]["path"], "leak.txt")
        self.assertNotIn("SYNTH-MARK-ALPHA-7f3a", json.dumps(bad, ensure_ascii=False))

        extra_markers = self.tmp / "markers_extra.json"
        extra_markers.write_text(json.dumps([*markers, "skill-candidate"]), encoding="utf-8")
        refused_out = self.tmp / "refused"
        refused = self.run_json(
            ["export", "--store", store, "--out", refused_out, "--markers-file", extra_markers], 1
        )
        self.assertEqual(refused["outcome"], "failed")
        self.assertFalse(refused["marker_scan"]["clean"])
        self.assertTrue(refused["marker_scan"]["matches"])
        self.assertNotIn("skill-candidate", json.dumps(refused, ensure_ascii=False))
        self.assertFalse(refused_out.exists() and any(refused_out.rglob("*")))

    def test_admit01_five_criteria_positive_projects_and_similar_negative(self):
        manifest = FIXTURES / "admission_manifest.json"
        store = self.tmp / "store"
        _ingest, _route, admit = self.pipeline(
            store, manifest, ["project-alpha", "project-beta"], ingest_code=0, route_code=0, admit_code=1
        )
        state = self.read_store(store)
        by_problem = {candidate["problem"]: candidate for candidate in state["candidates"].values()}
        alpha = by_problem["断线后重试前先核对已执行结果"]
        beta = by_problem["项目 beta 数据节点断线后先核对写入偏移再恢复同步"]
        negative = by_problem["断线后重试前先核对已执行结果（相似反例）"]

        self.assertEqual(alpha["status"], "admitted")
        self.assertEqual(alpha["route"]["destination"], "shared")
        self.assertEqual(beta["status"], "admitted")
        self.assertEqual(beta["route"]["destination"], "project:project-beta")
        for candidate in (alpha, beta):
            criteria = candidate["admission"]["criteria"]
            self.assertEqual(
                [item["criterion"] for item in criteria],
                ["problem", "conditions", "steps", "expected_result", "verification"],
            )
            for item in criteria:
                self.assertTrue(item["satisfied"])
                self.assertTrue(item["basis"])
                self.assertIsNone(item["blocks_step"])
            self.assertIsNone(candidate["admission"]["blocked_step"])
            self.assertEqual(candidate["admission"]["missing"], [])

        self.assertEqual(negative["status"], "pending_evidence")
        negative_admission = negative["admission"]
        self.assertEqual(negative_admission["missing"], ["conditions"])
        self.assertEqual(negative_admission["blocked_step"], "admit")
        self.assertIn("missing:conditions", negative_admission["reasons"])
        conditions_item = next(
            item for item in negative_admission["criteria"] if item["criterion"] == "conditions"
        )
        self.assertFalse(conditions_item["satisfied"])
        self.assertIn("avoid_when", conditions_item["basis"])
        self.assertEqual(conditions_item["blocks_step"], "admit")
        self.assertEqual(len(admit["results"]), 3)

        out = self.tmp / "out"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 1
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        shared_ids = {read_json(path)["id"] for path in (out / "shared").glob("*.json")}
        self.assertEqual(shared_ids, {alpha["id"]})
        self.assertTrue((out / "projects" / "project-beta" / f"{beta['id']}.json").is_file())
        self.assertTrue((out / "pending" / f"{negative['id']}.json").is_file())

        base = {
            "problem": "合成准入条件用例",
            "use_when": ["合成正例场景"],
            "avoid_when": ["合成不适用场景"],
            "steps": ["步骤一", "步骤二"],
            "expected_result": "合成可观察结果",
            "verification": {
                "method": "合成验证方法",
                "sample": "synthetic-example-variant-1",
                "authorized": True,
            },
        }

        def drop(key):
            return lambda record: record.pop(key)

        def drop_list_item(key, item):
            return lambda record: record[key].remove(item)

        def drop_verification(key):
            return lambda record: record["verification"].pop(key)

        def unauthorize(record):
            record["verification"]["authorized"] = False

        def huge_count(record):
            record["occurrences"] = 999

        variants = [
            ("no-problem", drop("problem"), "problem", None),
            ("no-use-when", drop_list_item("use_when", "合成正例场景"), "conditions", "use_when"),
            ("no-avoid-when", drop_list_item("avoid_when", "合成不适用场景"), "conditions", "avoid_when"),
            ("no-steps", drop("steps"), "steps", None),
            ("no-expected", drop("expected_result"), "expected_result", None),
            ("no-method", drop_verification("method"), "verification", "method"),
            ("no-sample", drop_verification("sample"), "verification", "sample"),
            ("not-authorized", unauthorize, "verification", "authorized"),
        ]
        for name, mutate, missing_criterion, basis_fragment in variants:
            with self.subTest(variant=name):
                record = copy.deepcopy(base)
                mutate(record)
                variant_manifest = self.write_case(record, name)
                variant_store = self.tmp / f"store-{name}"
                self.run_json(["ingest", "--store", variant_store, "--input", variant_manifest], 0)
                self.run_json(["route", "--store", variant_store], 0)
                result = self.run_json(["admit", "--store", variant_store], 1)
                entry = result["results"][0]
                self.assertEqual(entry["status"], "pending_evidence")
                self.assertEqual(entry["missing"], [missing_criterion])
                self.assertEqual(entry["blocked_step"], "admit")
                self.assertEqual(len(entry["criteria"]), 5)
                failed = next(item for item in entry["criteria"] if item["criterion"] == missing_criterion)
                self.assertFalse(failed["satisfied"])
                self.assertEqual(failed["blocks_step"], "admit")
                self.assertTrue(failed["basis"])
                if basis_fragment:
                    self.assertIn(basis_fragment, failed["basis"])
                if name == "not-authorized":
                    self.assertIn("verification_not_authorized", entry["reasons"])

        positive_manifest = self.write_case(dict(copy.deepcopy(base), occurrences=999), "positive-many")
        positive_store = self.tmp / "store-positive-many"
        self.run_json(["ingest", "--store", positive_store, "--input", positive_manifest], 0)
        self.run_json(["route", "--store", positive_store], 0)
        positive = self.run_json(["admit", "--store", positive_store], 0)
        self.assertEqual(positive["results"][0]["status"], "admitted")
        self.assertEqual(positive["results"][0]["blocked_step"], None)

        failure_record = copy.deepcopy(base)
        failure_record["failure_counterexample"] = "失败后未记录可判定的成功条件"
        failure_manifest = self.write_case(failure_record, "failure-without-success")
        failure_store = self.tmp / "store-failure"
        self.run_json(["ingest", "--store", failure_store, "--input", failure_manifest], 0)
        self.run_json(["route", "--store", failure_store], 0)
        failure_result = self.run_json(["admit", "--store", failure_store], 1)
        failure_entry = failure_result["results"][0]
        self.assertEqual(failure_entry["status"], "pending_evidence")
        self.assertIn("missing_success_condition", failure_entry["reasons"])
        self.assertEqual(failure_entry["blocked_step"], "admit")
        self.assertEqual(failure_entry["missing"], [])

    def test_cli_validation_exit_codes_and_structured_errors(self):
        store = self.tmp / "store"
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        result = self.cli("ingest", "--store", store, "--input", bad, "--json")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.startswith("error:"), result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["error"]["code"], 2)
        self.assertTrue(payload["error"]["message"])
        self.assertFalse((store / "state.json").exists())

        wrong_schema = self.tmp / "schema.json"
        wrong_schema.write_text(json.dumps({"schema": 2, "sources": []}), encoding="utf-8")
        r2 = self.cli("ingest", "--store", store, "--input", wrong_schema, "--json")
        self.assertEqual(r2.returncode, 2)
        self.assertTrue(r2.stderr.startswith("error:"))
        self.assertEqual(json.loads(r2.stdout)["error"]["code"], 2)

        unknown_manifest = self.write_case({"problem": "合成输入", "unexpected_field": "值"}, "unknown-field")
        r3 = self.cli("ingest", "--store", store, "--input", unknown_manifest)
        self.assertEqual(r3.returncode, 2)
        self.assertTrue(r3.stderr.startswith("error:"), r3.stderr)

        escaping = self.tmp / "escaping.json"
        escaping.write_text(
            json.dumps(
                {
                    "schema": 1,
                    "sources": [
                        {
                            "id": "s1",
                            "kind": "agent_session",
                            "authorized": True,
                            "file": "../outside.json",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        r4 = self.cli("ingest", "--store", store, "--input", escaping)
        self.assertEqual(r4.returncode, 2)
        self.assertTrue(r4.stderr.startswith("error:"), r4.stderr)

        bad_project = self.write_case(
            {"problem": "合成输入", "scope": "project_specific", "project": "../escape", "steps": ["步骤"]},
            "bad-project",
        )
        r5 = self.cli("ingest", "--store", store, "--input", bad_project)
        self.assertEqual(r5.returncode, 2)
        self.assertTrue(r5.stderr.startswith("error:"), r5.stderr)

        missing_store = self.tmp / "no-store"
        for command in (
            ["route", "--store", missing_store],
            ["admit", "--store", missing_store],
            ["status", "--store", missing_store],
            ["export", "--store", missing_store, "--out", self.tmp / "out", "--markers-file", FIXTURES / "sources_manifest.json"],
        ):
            missing = self.cli(*command, "--json")
            self.assertEqual(missing.returncode, 2, command)
            self.assertTrue(missing.stderr.startswith("error:"), missing.stderr)
            self.assertEqual(json.loads(missing.stdout)["error"]["code"], 2)

        missing_arg = self.cli("ingest", "--store", store)
        self.assertEqual(missing_arg.returncode, 2)
        self.assertTrue(missing_arg.stderr.startswith("error:"), missing_arg.stderr)

        missing_arg_json = self.cli("ingest", "--store", store, "--json")
        self.assertEqual(missing_arg_json.returncode, 2)
        self.assertTrue(missing_arg_json.stderr.startswith("error:"), missing_arg_json.stderr)
        usage_payload = json.loads(missing_arg_json.stdout)
        self.assertEqual(usage_payload["schema"], 1)
        self.assertFalse(usage_payload["ok"])
        self.assertEqual(usage_payload["error"]["code"], 2)
        self.assertTrue(usage_payload["error"]["message"])

        partial_store = self.tmp / "partial-status"
        self.run_json(
            ["ingest", "--store", partial_store, "--input", FIXTURES / "invalid_manifest.json"], 1
        )
        partial_status = self.run_json(["status", "--store", partial_store], 0)
        self.assertEqual(partial_status["command"], "status")
        self.assertGreaterEqual(partial_status["counts"]["rejected"], 1)
        partial_human = self.cli("status", "--store", partial_store)
        self.assertEqual(partial_human.returncode, 0, partial_human.stderr)
        self.assertIn("candidates:", partial_human.stdout)

        valid_manifest = self.write_case(
            {
                "problem": "合成可读状态用例",
                "use_when": ["合成正例"],
                "avoid_when": ["合成反例"],
                "steps": ["步骤一"],
                "expected_result": "合成结果",
                "verification": {
                    "method": "合成方法",
                    "sample": "synthetic-example-human-1",
                    "authorized": True,
                },
            },
            "valid-human",
        )
        human_store = self.tmp / "human-store"
        self.run_json(["ingest", "--store", human_store, "--input", valid_manifest], 0)
        before_route = self.cli("status", "--store", human_store)
        self.assertEqual(before_route.returncode, 0, before_route.stderr)
        self.assertIn("candidates:", before_route.stdout)
        self.run_json(["route", "--store", human_store], 0)
        self.run_json(["admit", "--store", human_store], 0)
        human_status = self.cli("status", "--store", human_store)
        self.assertEqual(human_status.returncode, 0, human_status.stderr)
        self.assertIn("admitted", human_status.stdout)

    def test_b1_cross_project_merge_scrubs_source_specific_fields_in_both_orders(self):
        orders = [
            ("alpha-first", "project-alpha", "project-beta", "beta-secret-param=42", "beta-attach-99"),
            ("beta-first", "project-beta", "project-alpha", "alpha-secret-param=77", "alpha-attach-55"),
        ]
        for label, first_project, second_project, secret_param, secret_attach in orders:
            with self.subTest(order=label):
                folder = self.tmp / f"b1-{label}"
                folder.mkdir()
                first = self.complete_record(
                    "合成跨项目合并通用问题",
                    use_when=["通用条件一"],
                    avoid_when=["通用不适用条件"],
                    attachments=["通用附件说明"],
                )
                second = self.complete_record(
                    "合成跨项目合并通用问题",
                    use_when=[f"{second_project} 专用条件 {secret_param}"],
                    avoid_when=["通用不适用条件"],
                    attachments=[f"{second_project} 专用附件 {secret_attach}"],
                )
                write_json(folder / "first.json", {"excerpt_id": "first-excerpt", "records": [first]})
                write_json(folder / "second.json", {"excerpt_id": "second-excerpt", "records": [second]})
                manifest = write_json(
                    folder / "manifest.json",
                    {
                        "schema": 1,
                        "sources": [
                            {
                                "id": "source-first",
                                "kind": "agent_session",
                                "agent": "agent-first",
                                "project": first_project,
                                "authorized": True,
                                "file": "first.json",
                            },
                            {
                                "id": "source-second",
                                "kind": "agent_session",
                                "agent": "agent-second",
                                "project": second_project,
                                "authorized": True,
                                "file": "second.json",
                            },
                        ],
                    },
                )
                store = self.tmp / f"store-b1-{label}"
                ingest = self.run_json(["ingest", "--store", store, "--input", manifest], 0)
                self.assertEqual(ingest["counts"]["ingested_new"], 1)
                self.assertEqual(ingest["counts"]["merged_duplicates"], 1)
                state = self.read_store(store)
                self.assertEqual(len(state["candidates"]), 1)
                candidate = next(iter(state["candidates"].values()))
                self.assertEqual(
                    candidate["source_projects"], sorted([first_project, second_project])
                )
                self.assertEqual(
                    sorted(source["project"] for source in candidate["sources"]),
                    sorted([first_project, second_project]),
                )
                state_text = (store / "state.json").read_text(encoding="utf-8")
                self.assertNotIn(secret_param, state_text)
                self.assertNotIn(secret_attach, state_text)
                self.assertEqual(candidate["conditions"]["use_when"], ["通用条件一"])
                self.assertEqual(candidate["attachments"], ["通用附件说明"])

                self.run_json(["route", "--store", store], 0)
                self.run_json(["admit", "--store", store], 0)
                out = self.tmp / f"out-b1-{label}"
                exported = self.run_json(
                    ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
                )
                self.assertTrue(exported["marker_scan"]["clean"])
                shared_text = (out / "shared" / f"{candidate['id']}.json").read_text(encoding="utf-8")
                for needle in (
                    first_project,
                    second_project,
                    secret_param,
                    secret_attach,
                    "专用条件",
                    "专用附件",
                ):
                    self.assertNotIn(needle, shared_text)

    def test_b1_export_secondary_scan_catches_project_context_leaks(self):
        manifest = FIXTURES / "routing_manifest.json"
        store = self.tmp / "store-b1-scan"
        self.pipeline(
            store,
            manifest,
            ["project-alpha", "project-beta"],
            ingest_code=0,
            route_code=0,
            admit_code=0,
        )
        state_path = store / "state.json"
        state = self.read_store(store)
        general = next(
            candidate for candidate in state["candidates"].values()
            if candidate["problem"].startswith("批处理重跑前先核对")
        )
        for label, leaked_value in (
            ("project-name", "project-beta"),
            ("project-param", "batch-cursor=checkpoint-v2"),
        ):
            with self.subTest(leak=label):
                tampered = copy.deepcopy(state)
                tampered["candidates"][general["id"]]["attachments"] = [f"残留 {leaked_value}"]
                state_path.write_text(
                    json.dumps(tampered, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8",
                )
                out = self.tmp / f"out-b1-scan-{label}"
                refused = self.run_json(
                    ["export", "--store", store, "--out", out, "--markers-file", manifest], 1
                )
                self.assertEqual(refused["outcome"], "failed")
                self.assertFalse(refused["marker_scan"]["clean"])
                match_paths = {match["path"] for match in refused["marker_scan"]["matches"]}
                self.assertIn(f"shared/{general['id']}.json", match_paths)
                self.assertNotIn(leaked_value, json.dumps(refused, ensure_ascii=False))
                self.assertFalse(out.exists() and any(out.rglob("*")))

    def test_m1_metadata_dict_keys_redaction_and_marker_consistency(self):
        folder = self.tmp / "m1"
        folder.mkdir()
        markers = ["EXCERPT-MARK-EDGE-81", "KEY-MARK-LEAK-66", "leakagent-77"]
        record = self.complete_record(
            "合成脱敏元数据用例",
            scope="mixed",
            project="project-alpha",
            project_specific={
                "KEY-MARK-LEAK-66": "value-1",
                "config": "alpha-runtime=stable",
            },
        )
        write_json(
            folder / "records.json",
            {"excerpt_id": "ref-EXCERPT-MARK-EDGE-81", "records": [record]},
        )
        manifest = write_json(
            folder / "manifest.json",
            {
                "schema": 1,
                "sensitive_markers": markers,
                "sources": [
                    {
                        "id": "source-m1",
                        "kind": "agent_session",
                        "agent": "leakagent-77",
                        "project": "project-alpha",
                        "authorized": True,
                        "file": "records.json",
                    }
                ],
            },
        )
        store = self.tmp / "store-m1"
        self.run_json(["ingest", "--store", store, "--input", manifest], 0)
        state_path = store / "state.json"
        state_text = state_path.read_text(encoding="utf-8")
        for marker in markers:
            self.assertNotIn(marker, state_text)
        state = self.read_store(store)
        candidate = next(iter(state["candidates"].values()))
        source = candidate["sources"][0]
        self.assertEqual(source["ref"], "ref-[REDACTED]")
        self.assertEqual(source["agent"], "[REDACTED]")
        self.assertEqual(source["project"], "project-alpha")
        self.assertEqual(
            candidate["parts_input"][0]["data"],
            {"[REDACTED]": "value-1", "config": "alpha-runtime=stable"},
        )

        status = self.cli("status", "--store", store, "--json")
        self.assertEqual(status.returncode, 0, status.stderr)
        for marker in markers:
            self.assertNotIn(marker, status.stdout)

        self.run_json(["route", "--store", store, "--project-write", "project-alpha"], 0)
        self.run_json(["admit", "--store", store], 0)
        out = self.tmp / "out-m1"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        files = [path for path in sorted(out.rglob("*")) if path.is_file()]
        self.assertTrue(files)
        for path in files:
            text = path.read_text(encoding="utf-8")
            for marker in markers:
                self.assertNotIn(marker, text, f"{marker} leaked in {path.relative_to(out)}")

        empty_markers = write_json(folder / "empty_markers.json", [])
        empty_out = self.tmp / "out-m1-empty"
        refused = self.run_json(
            ["export", "--store", store, "--out", empty_out, "--markers-file", empty_markers], 1
        )
        self.assertEqual(refused["outcome"], "failed")
        self.assertFalse(refused["marker_scan"]["clean"])
        self.assertEqual(refused["marker_scan"]["markers_checked"], 0)
        self.assertEqual(refused["marker_scan"]["missing_marker_digests"], len(set(markers)))
        self.assertFalse(empty_out.exists() and any(empty_out.rglob("*")))
        for marker in markers:
            self.assertNotIn(marker, json.dumps(refused, ensure_ascii=False))

    def test_m2_rejected_and_candidate_identity_converges(self):
        identity_problem = "合成重入收敛流程"
        once_record = self.complete_record(identity_problem, one_time=True)
        valid_record = self.complete_record(identity_problem)
        once_manifest = self.write_case(once_record, "m2-once")
        valid_manifest = self.write_case(valid_record, "m2-valid")

        store_a = self.tmp / "store-m2-a"
        self.run_json(["ingest", "--store", store_a, "--input", once_manifest], 1)
        state = self.read_store(store_a)
        rejected_ids = set(state["rejected"])
        self.assertEqual(len(rejected_ids), 1)
        self.assertEqual(state["candidates"], {})
        candidate_id = next(iter(rejected_ids))

        self.run_json(["ingest", "--store", store_a, "--input", valid_manifest], 0)
        state = self.read_store(store_a)
        self.assertIn(candidate_id, state["candidates"])
        self.assertNotIn(candidate_id, state["rejected"])
        self.run_json(["route", "--store", store_a], 0)
        self.run_json(["admit", "--store", store_a], 0)
        out_a = self.tmp / "out-m2-a"
        self.run_json(
            ["export", "--store", store_a, "--out", out_a, "--markers-file", valid_manifest], 0
        )
        trace_a = read_json(out_a / "trace.json")["events"]
        self.assertFalse(
            any(event["event"] == "rejected" and event["candidate_id"] == candidate_id for event in trace_a)
        )
        log_a = read_json(out_a / "public_log.json")["entries"]
        self.assertEqual(
            [entry["outcome"] for entry in log_a if entry["candidate_id"] == candidate_id],
            ["admitted"],
        )

        store_b = self.tmp / "store-m2-b"
        self.run_json(["ingest", "--store", store_b, "--input", valid_manifest], 0)
        self.run_json(["route", "--store", store_b], 0)
        self.run_json(["admit", "--store", store_b], 0)
        self.run_json(["ingest", "--store", store_b, "--input", once_manifest], 1)
        state_b = self.read_store(store_b)
        self.assertIn(candidate_id, state_b["candidates"])
        self.assertNotIn(candidate_id, state_b["rejected"])
        self.run_json(["route", "--store", store_b], 0)
        self.run_json(["admit", "--store", store_b], 0)
        out_b = self.tmp / "out-m2-b"
        self.run_json(
            ["export", "--store", store_b, "--out", out_b, "--markers-file", valid_manifest], 0
        )
        trace_b = read_json(out_b / "trace.json")["events"]
        self.assertFalse(
            any(event["event"] == "rejected" and event["candidate_id"] == candidate_id for event in trace_b)
        )

    def test_m3_authorization_missing_source_and_one_time_source(self):
        folder = self.tmp / "m3-auth"
        folder.mkdir()
        write_json(
            folder / "default.json",
            {"excerpt_id": "default-excerpt", "records": [self.complete_record("合成缺省授权来源")]},
        )
        manifest = write_json(
            folder / "manifest.json",
            {
                "schema": 1,
                "sources": [
                    {
                        "id": "source-missing",
                        "kind": "retrospective",
                        "file": "default.json",
                    },
                    {
                        "id": "source-false",
                        "kind": "agent_session",
                        "authorized": False,
                        "file": "unauthorized_canary.json",
                    },
                ],
            },
        )
        store_default = self.tmp / "store-auth-default"
        skipped = self.run_json(["ingest", "--store", store_default, "--input", manifest], 0)
        self.assertEqual(skipped["counts"]["sources_processed"], 0)
        self.assertEqual(skipped["counts"]["sources_skipped_unauthorized"], 2)
        self.assertEqual(self.read_store(store_default)["candidates"], {})

        store_false = self.tmp / "store-auth-false"
        false_attempt = self.run_json(
            ["ingest", "--store", store_false, "--input", manifest, "--authorize", "source-false"], 0
        )
        self.assertEqual(false_attempt["counts"]["sources_processed"], 0)
        self.assertEqual(false_attempt["counts"]["sources_skipped_unauthorized"], 2)
        self.assertEqual(self.read_store(store_false)["candidates"], {})

        store_ok = self.tmp / "store-auth-ok"
        authorized = self.run_json(
            [
                "ingest",
                "--store",
                store_ok,
                "--input",
                manifest,
                "--authorize",
                "source-missing",
                "--authorize",
                "source-false",
            ],
            0,
        )
        self.assertEqual(authorized["counts"]["sources_processed"], 1)
        self.assertEqual(authorized["counts"]["sources_skipped_unauthorized"], 1)
        state_ok = self.read_store(store_ok)
        self.assertEqual(len(state_ok["candidates"]), 1)
        candidate = next(iter(state_ok["candidates"].values()))
        self.assertEqual(candidate["problem"], "合成缺省授权来源")
        self.assertEqual([source["source_id"] for source in candidate["sources"]], ["source-missing"])

        once_folder = self.tmp / "m3-once"
        once_manifest = write_json(
            once_folder / "manifest.json",
            {
                "schema": 1,
                "sources": [
                    {
                        "id": "source-once",
                        "kind": "one_time_instruction",
                        "authorized": True,
                        "experience": self.complete_record("合成一次性指令来源原文"),
                    }
                ],
            },
        )
        once_store = self.tmp / "store-once"
        once = self.run_json(["ingest", "--store", once_store, "--input", once_manifest], 1)
        self.assertEqual(once["outcome"], "partial")
        self.assertEqual(once["counts"]["rejected"], 1)
        self.assertIn("one_time_instruction", once["rejected"][0]["reasons"])
        once_state = self.read_store(once_store)
        self.assertEqual(once_state["candidates"], {})
        self.assertNotIn(
            "合成一次性指令来源原文", (once_store / "state.json").read_text(encoding="utf-8")
        )

    def test_m3_project_specific_handoff_gate_and_route_residual_leak(self):
        folder = self.tmp / "m3-project"
        folder.mkdir()
        write_json(
            folder / "records.json",
            {
                "excerpt_id": "project-gate-excerpt",
                "records": [
                    self.complete_record(
                        "合成项目专属配置重建",
                        scope="project_specific",
                        project="project-beta",
                        project_specific={"config": "beta-node-config=stable"},
                    )
                ],
            },
        )
        manifest = write_json(
            folder / "manifest.json",
            {
                "schema": 1,
                "sources": [
                    {
                        "id": "source-project",
                        "kind": "retrospective",
                        "authorized": True,
                        "file": "records.json",
                    }
                ],
            },
        )
        store = self.tmp / "store-m3-project"
        self.run_json(["ingest", "--store", store, "--input", manifest], 0)
        route = self.run_json(["route", "--store", store], 1)
        state = self.read_store(store)
        candidate = next(iter(state["candidates"].values()))
        self.assertEqual(candidate["route"]["classification"], "project_specific")
        self.assertEqual(candidate["status"], "pending_handoff")
        self.assertEqual(candidate["route"]["destination"], "handoff")
        self.assertIn("missing_project_write_permission", candidate["route"]["reasons"])
        self.assertEqual(route["routes"][0]["status"], "pending_handoff")
        admit = self.run_json(["admit", "--store", store], 1)
        self.assertEqual(admit["results"][0]["blocked_step"], "route")
        handoff_out = self.tmp / "out-m3-handoff"
        self.run_json(
            ["export", "--store", store, "--out", handoff_out, "--markers-file", manifest], 1
        )
        handoff = read_json(handoff_out / "handoff" / f"{candidate['id']}.json")
        self.assertEqual(handoff["project"], "project-beta")
        self.assertEqual(handoff["project_data"]["config"], "beta-node-config=stable")

        self.run_json(["route", "--store", store, "--project-write", "project-beta"], 0)
        self.run_json(["admit", "--store", store], 0)
        project_out = self.tmp / "out-m3-project"
        self.run_json(
            ["export", "--store", store, "--out", project_out, "--markers-file", manifest], 0
        )
        exported_project = read_json(
            project_out / "projects" / "project-beta" / f"{candidate['id']}.json"
        )
        self.assertEqual(exported_project["project_data"]["config"], "beta-node-config=stable")

        leak_folder = self.tmp / "m3-leak"
        leak_folder.mkdir()
        write_json(
            leak_folder / "records.json",
            {
                "excerpt_id": "ref-alpha-secret-param=77",
                "records": [
                    self.complete_record(
                        "合成路由残余泄漏用例",
                        scope="mixed",
                        project="project-alpha",
                        project_specific={
                            "config": "alpha-secret-param=77",
                            "node": "alpha-node",
                        },
                    )
                ],
            },
        )
        leak_manifest = write_json(
            leak_folder / "manifest.json",
            {
                "schema": 1,
                "sources": [
                    {
                        "id": "source-leak",
                        "kind": "agent_session",
                        "agent": "agent-leak",
                        "project": "project-alpha",
                        "authorized": True,
                        "file": "records.json",
                    }
                ],
            },
        )
        leak_store = self.tmp / "store-m3-leak"
        self.run_json(["ingest", "--store", leak_store, "--input", leak_manifest], 0)
        rejected_ingest = self.read_store(leak_store)
        leaked_id = next(iter(rejected_ingest["candidates"]))
        leak_route = self.run_json(["route", "--store", leak_store], 1)
        self.assertEqual(leak_route["outcome"], "partial")
        self.assertEqual(leak_route["routes"], [])
        self.assertEqual(leak_route["rejected"][0]["candidate_id"], leaked_id)
        self.assertEqual(leak_route["rejected"][0]["stage"], "route")
        self.assertIn("privacy_scan_failed", leak_route["rejected"][0]["reasons"])
        leak_state = self.read_store(leak_store)
        self.assertEqual(leak_state["candidates"], {})
        self.assertIn(leaked_id, leak_state["rejected"])
        leak_state_text = (leak_store / "state.json").read_text(encoding="utf-8")
        self.assertNotIn("alpha-secret-param=77", leak_state_text)

    def test_major1_short_values_and_aliases_do_not_false_reject(self):
        for short_value in ("true", "1", "x", "on"):
            with self.subTest(short_value=short_value):
                record = self.complete_record(
                    f"合成短值混合用例-{short_value}",
                    scope="mixed",
                    project="project-alpha",
                    project_specific={"config": short_value},
                    steps=["调用项目端点 project-alpha 的合成流程", "记录合成结果"],
                )
                manifest = self.write_case(record, f"major1-short-{short_value}")
                store = self.tmp / f"store-major1-short-{short_value}"
                self.pipeline(store, manifest, ["project-alpha"], 0, 0, 0)
                state = self.read_store(store)
                candidate = next(
                    item for item in state["candidates"].values()
                    if item["problem"] == f"合成短值混合用例-{short_value}"
                    and (item.get("route") or {}).get("part") == "general"
                )
                self.assertEqual(candidate["status"], "admitted")
                self.assertEqual(candidate["route"]["destination"], "shared")
                self.assertIn("[REDACTED]", candidate["steps"][0])
                self.assertNotIn("project-alpha", candidate["steps"][0])

                out = self.tmp / f"out-major1-short-{short_value}"
                exported = self.run_json(
                    ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
                )
                self.assertTrue(exported["marker_scan"]["clean"])
                shared_text = (out / "shared" / f"{candidate['id']}.json").read_text(encoding="utf-8")
                self.assertNotIn("project-alpha", shared_text)

        for alias in ("id", "problem", "result", "source", "method"):
            with self.subTest(alias=alias):
                record = self.complete_record(
                    f"合成通用别名用例-{alias}",
                    project=alias,
                    verification={
                        "method": "合成核对方法",
                        "sample": "synthetic-alias-sample-1",
                        "authorized": True,
                    },
                )
                manifest = self.write_case(record, f"major1-alias-{alias}")
                store = self.tmp / f"store-major1-alias-{alias}"
                self.pipeline(store, manifest, [], 0, 0, 0)
                state = self.read_store(store)
                candidate = next(
                    item for item in state["candidates"].values()
                    if item["problem"] == f"合成通用别名用例-{alias}"
                )
                self.assertEqual(candidate["status"], "admitted")
                self.assertEqual(candidate["route"]["destination"], "shared")
                self.assertEqual(candidate["admission"]["missing"], [])
                self.assertEqual(
                    candidate["verification"]["method"], "合成核对方法"
                )
                out = self.tmp / f"out-major1-alias-{alias}"
                exported = self.run_json(
                    ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
                )
                self.assertTrue(exported["marker_scan"]["clean"])
                shared = read_json(out / "shared" / f"{candidate['id']}.json")
                self.assertEqual(
                    sorted(shared["verification"].keys()),
                    ["authorized", "method", "sample"],
                )
                self.assertEqual(shared["verification"]["method"], "合成核对方法")

    def test_major1_export_not_blocked_by_unrelated_short_values_and_real_leaks_rejected(self):
        general_manifest = self.write_case(
            self.complete_record("合成无关短值导出通用用例", project="project-alpha"),
            "major1-export-general",
        )
        project_manifest = self.write_case(
            self.complete_record(
                "合成无关短值导出项目用例",
                scope="project_specific",
                project="project-beta",
                project_specific={
                    "config": "true",
                    "flag": "1",
                    "mode": "x",
                    "switch": "on",
                },
            ),
            "major1-export-project",
        )
        store = self.tmp / "store-major1-export"
        self.run_json(["ingest", "--store", store, "--input", general_manifest], 0)
        self.run_json(["ingest", "--store", store, "--input", project_manifest], 0)
        self.run_json(
            ["route", "--store", store, "--project-write", "project-alpha", "--project-write", "project-beta"],
            0,
        )
        self.run_json(["admit", "--store", store], 0)
        out = self.tmp / "out-major1-export"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", general_manifest], 0
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        state = self.read_store(store)
        general = next(
            item for item in state["candidates"].values()
            if item["problem"] == "合成无关短值导出通用用例"
        )
        self.assertTrue((out / "shared" / f"{general['id']}.json").is_file())
        self.assertTrue(
            any((out / "projects" / "project-beta").glob("*.json"))
        )

        leak_folder = self.tmp / "major1-real-leak"
        leak_folder.mkdir()
        write_json(
            leak_folder / "records.json",
            {
                "excerpt_id": "ref-project-alpha",
                "records": [self.complete_record("合成真实项目名泄漏用例", project="project-alpha")],
            },
        )
        leak_manifest = write_json(
            leak_folder / "manifest.json",
            {
                "schema": 1,
                "sources": [
                    {
                        "id": "source-real-leak",
                        "kind": "agent_session",
                        "project": "project-alpha",
                        "authorized": True,
                        "file": "records.json",
                    }
                ],
            },
        )
        leak_store = self.tmp / "store-major1-real-leak"
        self.run_json(["ingest", "--store", leak_store, "--input", leak_manifest], 0)
        leak_route = self.run_json(["route", "--store", leak_store], 1)
        self.assertEqual(leak_route["rejected"][0]["stage"], "route")
        self.assertIn("privacy_scan_failed", leak_route["rejected"][0]["reasons"])

    def test_minor1_sanitize_dict_key_collision_preserves_fields(self):
        folder = self.tmp / "minor1-collision"
        folder.mkdir()
        write_json(
            folder / "records.json",
            {
                "excerpt_id": "collision-excerpt",
                "records": [
                    self.complete_record(
                        "合成字典键碰撞用例",
                        scope="mixed",
                        project="project-alpha",
                        project_specific={
                            "KEY-MARK-44": "value-1",
                            "[REDACTED]": "value-2",
                            "config": "alpha-keep=1",
                        },
                    )
                ],
            },
        )
        manifest = write_json(
            folder / "manifest.json",
            {
                "schema": 1,
                "sensitive_markers": ["KEY-MARK-44"],
                "sources": [
                    {
                        "id": "source-collision",
                        "kind": "agent_session",
                        "project": "project-alpha",
                        "authorized": True,
                        "file": "records.json",
                    }
                ],
            },
        )
        store = self.tmp / "store-minor1"
        self.run_json(["ingest", "--store", store, "--input", manifest], 0)
        state_text = (store / "state.json").read_text(encoding="utf-8")
        self.assertNotIn("KEY-MARK-44", state_text)
        state = self.read_store(store)
        candidate = next(iter(state["candidates"].values()))
        data = candidate["parts_input"][0]["data"]
        self.assertEqual(
            sorted(data.keys()), ["[REDACTED]", "[REDACTED]_2", "config"]
        )
        self.assertEqual(
            set(data.values()), {"value-1", "value-2", "alpha-keep=1"}
        )
        self.run_json(["route", "--store", store, "--project-write", "project-alpha"], 0)
        self.run_json(["admit", "--store", store], 0)
        out = self.tmp / "out-minor1"
        self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
        )
        part_files = list((out / "projects" / "project-alpha").glob("*.json"))
        self.assertEqual(len(part_files), 1)
        part = read_json(part_files[0])
        self.assertEqual(
            set(part["project_data"].values()), {"value-1", "value-2", "alpha-keep=1"}
        )

    def test_minor2_scrub_structure_dict_keys_and_protected_fixed_keys(self):
        spec = importlib.util.spec_from_file_location("skills_learn_minor2", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cleaned, count = module.scrub_structure(
            {
                "project-alpha-key": {
                    "project-alpha-child": "project-alpha value",
                },
                "method": "project-alpha sample",
            },
            ["project-alpha"],
            protected_keys={"method"},
        )
        self.assertEqual(
            cleaned,
            {
                "[REDACTED]-key": {"[REDACTED]-child": "[REDACTED] value"},
                "method": "[REDACTED] sample",
            },
        )
        self.assertEqual(count, 4)
        collision, _ = module.scrub_structure(
            {
                "project-alpha-key": "first",
                "[REDACTED]-key": "second",
            },
            ["project-alpha"],
        )
        self.assertEqual(
            collision,
            {"[REDACTED]-key": "first", "[REDACTED]-key_2": "second"},
        )
        protected, protected_count = module.scrub_structure(
            {"project-alpha": "project-alpha value"},
            ["project-alpha"],
            protected_keys={"project-alpha"},
        )
        self.assertEqual(protected, {"project-alpha": "[REDACTED] value"})
        self.assertEqual(protected_count, 1)

    def test_nb1_casefold_variants_are_scrubbed_and_export_fails_closed(self):
        for index, variant in enumerate(("Project-Alpha", "PROJECT-ALPHA", "PrOjEcT-aLpHa")):
            with self.subTest(variant=variant):
                manifest = self.write_case(
                    self.complete_record(
                        f"使用 {variant} 合成流程",
                        project="project-alpha",
                    ),
                    f"nb1-case-{index}",
                )
                store = self.tmp / f"store-nb1-case-{index}"
                self.pipeline(store, manifest, [], 0, 0, 0)
                state = self.read_store(store)
                candidate = next(iter(state["candidates"].values()))
                self.assertEqual(candidate["status"], "admitted")
                self.assertEqual(candidate["route"]["destination"], "shared")
                self.assertIn("[REDACTED]", candidate["problem"])
                self.assertNotIn("project-alpha", folded(candidate["problem"]))
                out = self.tmp / f"out-nb1-case-{index}"
                exported = self.run_json(
                    ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
                )
                self.assertTrue(exported["marker_scan"]["clean"])
                shared_text = (out / "shared" / f"{candidate['id']}.json").read_text(
                    encoding="utf-8"
                )
                self.assertNotIn("project-alpha", folded(shared_text))

        for index, variant in enumerate(("ALPHA-SECRET-PARAM=77", "Alpha-Secret-Param=77")):
            with self.subTest(variant=variant):
                manifest = self.write_case(
                    self.complete_record(
                        f"使用 {variant} 合成流程",
                        scope="mixed",
                        project="project-alpha",
                        project_specific={"config": "alpha-secret-param=77"},
                    ),
                    f"nb1-param-{index}",
                )
                store = self.tmp / f"store-nb1-param-{index}"
                self.pipeline(store, manifest, ["project-alpha"], 0, 0, 0)
                state = self.read_store(store)
                general = next(
                    item for item in state["candidates"].values()
                    if (item.get("route") or {}).get("part") == "general"
                )
                self.assertEqual(general["status"], "admitted")
                self.assertIn("[REDACTED]", general["problem"])
                self.assertNotIn("alpha-secret-param=77", folded(general["problem"]))
                out = self.tmp / f"out-nb1-param-{index}"
                exported = self.run_json(
                    ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
                )
                self.assertTrue(exported["marker_scan"]["clean"])
                shared_text = (out / "shared" / f"{general['id']}.json").read_text(
                    encoding="utf-8"
                )
                self.assertNotIn("alpha-secret-param=77", folded(shared_text))

        tamper_manifest = self.write_case(
            self.complete_record("合成大小写注入导出用例", project="project-alpha"),
            "nb1-tamper-base",
        )
        tamper_store = self.tmp / "store-nb1-tamper"
        self.pipeline(tamper_store, tamper_manifest, [], 0, 0, 0)
        state_path = tamper_store / "state.json"
        state = self.read_store(tamper_store)
        candidate = next(iter(state["candidates"].values()))
        for index, leaked in enumerate(("Project-Alpha", "PROJECT-ALPHA", "project - alpha")):
            with self.subTest(tamper=leaked):
                tampered = copy.deepcopy(state)
                tampered["candidates"][candidate["id"]]["problem"] = f"注入 {leaked} 泄漏"
                state_path.write_text(
                    json.dumps(tampered, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8",
                )
                out = self.tmp / f"out-nb1-tamper-{index}"
                refused = self.run_json(
                    [
                        "export",
                        "--store",
                        tamper_store,
                        "--out",
                        out,
                        "--markers-file",
                        tamper_manifest,
                    ],
                    1,
                )
                self.assertEqual(refused["outcome"], "failed")
                self.assertFalse(refused["marker_scan"]["clean"])
                self.assertIn(
                    f"shared/{candidate['id']}.json",
                    {match["path"] for match in refused["marker_scan"]["matches"]},
                )
                self.assertNotIn(leaked, json.dumps(refused, ensure_ascii=False))
                self.assertFalse(out.exists() and any(out.rglob("*")))

        folder = self.tmp / "nb1-residual"
        folder.mkdir()
        write_json(
            folder / "records.json",
            {
                "excerpt_id": "ref-Project-Alpha",
                "records": [self.complete_record("合成大小写元数据泄漏用例", project="project-alpha")],
            },
        )
        residual_manifest = write_json(
            folder / "manifest.json",
            {
                "schema": 1,
                "sources": [
                    {
                        "id": "source-nb1-residual",
                        "kind": "agent_session",
                        "project": "project-alpha",
                        "authorized": True,
                        "file": "records.json",
                    }
                ],
            },
        )
        residual_store = self.tmp / "store-nb1-residual"
        self.run_json(["ingest", "--store", residual_store, "--input", residual_manifest], 0)
        residual_route = self.run_json(["route", "--store", residual_store], 1)
        self.assertEqual(residual_route["rejected"][0]["stage"], "route")
        self.assertIn("privacy_scan_failed", residual_route["rejected"][0]["reasons"])

    def test_nb2_noseparator_embedded_and_whitespace_variants(self):
        manifest = self.write_case(
            self.complete_record("使用 prefixprojectalpha 合成流程", project="projectalpha"),
            "nb2-nosep-alias",
        )
        store = self.tmp / "store-nb2-nosep-alias"
        self.pipeline(store, manifest, [], 0, 0, 0)
        state = self.read_store(store)
        candidate = next(iter(state["candidates"].values()))
        self.assertEqual(candidate["status"], "admitted")
        self.assertEqual(candidate["route"]["destination"], "shared")
        self.assertIn("[REDACTED]", candidate["problem"])
        self.assertNotIn("projectalpha", folded(candidate["problem"]))
        out = self.tmp / "out-nb2-nosep-alias"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        shared_text = (out / "shared" / f"{candidate['id']}.json").read_text(encoding="utf-8")
        self.assertNotIn("projectalpha", folded(shared_text))

        manifest = self.write_case(
            self.complete_record(
                "使用 refalphasecretparam77 合成流程",
                scope="mixed",
                project="project-alpha",
                project_specific={"config": "alphasecretparam77"},
            ),
            "nb2-nosep-param",
        )
        store = self.tmp / "store-nb2-nosep-param"
        self.pipeline(store, manifest, ["project-alpha"], 0, 0, 0)
        state = self.read_store(store)
        general = next(
            item for item in state["candidates"].values()
            if (item.get("route") or {}).get("part") == "general"
        )
        self.assertEqual(general["status"], "admitted")
        self.assertIn("[REDACTED]", general["problem"])
        self.assertNotIn("alphasecretparam77", folded(general["problem"]))
        out = self.tmp / "out-nb2-nosep-param"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        shared_text = (out / "shared" / f"{general['id']}.json").read_text(encoding="utf-8")
        self.assertNotIn("alphasecretparam77", folded(shared_text))

        manifest = self.write_case(
            self.complete_record(
                "使用 project - alpha 合成流程",
                project="project-alpha",
                steps=["调用 project\t-\n alpha 接口", "继续合成步骤"],
            ),
            "nb2-whitespace",
        )
        store = self.tmp / "store-nb2-whitespace"
        self.pipeline(store, manifest, [], 0, 0, 0)
        state = self.read_store(store)
        candidate = next(iter(state["candidates"].values()))
        self.assertEqual(candidate["status"], "admitted")
        self.assertIn("[REDACTED]", candidate["problem"])
        self.assertIn("[REDACTED]", candidate["steps"][0])
        self.assertNotIn("project-alpha", folded(candidate["problem"]))
        self.assertNotIn("project-alpha", folded(candidate["steps"][0]))
        out = self.tmp / "out-nb2-whitespace"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        shared_text = (out / "shared" / f"{candidate['id']}.json").read_text(encoding="utf-8")
        self.assertNotIn("project-alpha", folded(shared_text))

        residual_cases = (
            (
                "project-name",
                "ref-prefixproject-alpha-suffix",
                self.complete_record("合成嵌入元数据项目泄漏用例", project="project-alpha"),
            ),
            (
                "project-param",
                "ref-xxalpha-secret-param=77",
                self.complete_record(
                    "合成嵌入元数据参数泄漏用例",
                    scope="mixed",
                    project="project-alpha",
                    project_specific={"config": "alpha-secret-param=77"},
                ),
            ),
        )
        for label, excerpt_id, record in residual_cases:
            with self.subTest(residual=label):
                folder = self.tmp / f"nb2-residual-{label}"
                folder.mkdir()
                write_json(
                    folder / "records.json",
                    {"excerpt_id": excerpt_id, "records": [record]},
                )
                residual_manifest = write_json(
                    folder / "manifest.json",
                    {
                        "schema": 1,
                        "sources": [
                            {
                                "id": f"source-nb2-{label}",
                                "kind": "agent_session",
                                "project": "project-alpha",
                                "authorized": True,
                                "file": "records.json",
                            }
                        ],
                    },
                )
                residual_store = self.tmp / f"store-nb2-{label}"
                self.run_json(
                    ["ingest", "--store", residual_store, "--input", residual_manifest], 0
                )
                residual_route = self.run_json(["route", "--store", residual_store], 1)
                self.assertEqual(residual_route["rejected"][0]["stage"], "route")
                self.assertIn("privacy_scan_failed", residual_route["rejected"][0]["reasons"])

    def test_nm1_delimited_identifiers_embedded_in_alphanumeric_tokens(self):
        manifest = self.write_case(
            self.complete_record("使用 prefixproject-alpha-suffix 合成流程", project="project-alpha"),
            "nm1-delimited-name",
        )
        store = self.tmp / "store-nm1-delimited-name"
        self.pipeline(store, manifest, [], 0, 0, 0)
        state = self.read_store(store)
        candidate = next(iter(state["candidates"].values()))
        self.assertEqual(candidate["status"], "admitted")
        self.assertIn("[REDACTED]", candidate["problem"])
        self.assertNotIn("project-alpha", folded(candidate["problem"]))
        out = self.tmp / "out-nm1-delimited-name"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        shared_text = (out / "shared" / f"{candidate['id']}.json").read_text(encoding="utf-8")
        self.assertNotIn("project-alpha", folded(shared_text))

        manifest = self.write_case(
            self.complete_record(
                "使用 xxalpha-secret-param=77 合成流程",
                scope="mixed",
                project="project-alpha",
                project_specific={"config": "alpha-secret-param=77"},
            ),
            "nm1-delimited-param",
        )
        store = self.tmp / "store-nm1-delimited-param"
        self.pipeline(store, manifest, ["project-alpha"], 0, 0, 0)
        state = self.read_store(store)
        general = next(
            item for item in state["candidates"].values()
            if (item.get("route") or {}).get("part") == "general"
        )
        self.assertEqual(general["status"], "admitted")
        self.assertIn("[REDACTED]", general["problem"])
        self.assertNotIn("alpha-secret-param=77", folded(general["problem"]))
        out = self.tmp / "out-nm1-delimited-param"
        exported = self.run_json(
            ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
        )
        self.assertTrue(exported["marker_scan"]["clean"])
        shared_text = (out / "shared" / f"{general['id']}.json").read_text(encoding="utf-8")
        self.assertNotIn("alpha-secret-param=77", folded(shared_text))

        spec = importlib.util.spec_from_file_location("skills_learn_nm1", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for text, value in (
            ("prefixproject-alpha-suffix", "project-alpha"),
            ("prefixprojectalpha", "projectalpha"),
            ("refalphasecretparam77", "alphasecretparam77"),
            ("xxalpha-secret-param=77", "alpha-secret-param=77"),
            ("使用 project - alpha 合成流程", "project-alpha"),
            ("使用 PrOjEcT-aLpHa 合成流程", "project-alpha"),
        ):
            self.assertTrue(module.contains_context_value(text, value), (text, value))
        self.assertFalse(module.contains_context_value("使用 true 配置", "true"))
        self.assertFalse(module.contains_context_value("使用 rapid 流程", "api"))

    def test_cli_output_is_utf8_without_utf8_environment(self):
        manifest = FIXTURES / "sources_manifest.json"
        environments = {
            "cleared": child_env(),
            "gbk": child_env(PYTHONIOENCODING="gbk"),
        }
        for label, env in environments.items():
            with self.subTest(env=label):
                store = self.tmp / f"store-{label}"
                self.run_json_with_env(
                    ["ingest", "--store", store, "--input", manifest], 0, env
                )
                self.run_json_with_env(["route", "--store", store], 0, env)
                result = self.cli("admit", "--store", store, "--json", env=env)
                self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
                self.assertIsNotNone(result.stdout)
                self.assertIsNotNone(result.stderr)
                payload = json.loads(result.stdout)
                self.assertEqual(payload["command"], "admit")
                self.assertIn("复杂改动前先用最小失败样例锁定行为", result.stdout)

                bad_manifest = self.tmp / f"bad-{label}.json"
                bad_manifest.write_text(
                    json.dumps(
                        {"schema": 1, "sources": [], "未知字段": "合成值"},
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                failure = self.cli(
                    "ingest",
                    "--store",
                    self.tmp / f"bad-store-{label}",
                    "--input",
                    bad_manifest,
                    "--json",
                    env=env,
                )
                self.assertEqual(failure.returncode, 2, failure.stderr or failure.stdout)
                self.assertIsNotNone(failure.stdout)
                self.assertIsNotNone(failure.stderr)
                self.assertTrue(failure.stderr.startswith("error:"), failure.stderr)
                self.assertNotIn("Traceback", failure.stderr)
                self.assertIn("未知字段", failure.stderr)
                error_payload = json.loads(failure.stdout)
                self.assertEqual(error_payload["error"]["code"], 2)
                self.assertIn("未知字段", error_payload["error"]["message"])

    def run_json_with_env(self, args, code, env):
        result = self.cli(*args, "--json", env=env)
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        self.assertIsNotNone(result.stdout)
        self.assertIsNotNone(result.stderr)
        return json.loads(result.stdout)

    def test_determinism_and_manifest_hashes(self):
        snapshots = []
        for name in ("a", "b"):
            base = self.tmp / name
            shutil.copytree(FIXTURES, base / "fixtures")
            manifest = base / "fixtures" / "routing_manifest.json"
            store = base / "store"
            self.run_json(["ingest", "--store", store, "--input", manifest], 0)
            self.run_json(
                ["route", "--store", store, "--project-write", "project-alpha", "--project-write", "project-beta"],
                0,
            )
            self.run_json(["admit", "--store", store], 0)
            state_before = (store / "state.json").read_bytes()
            self.run_json(["route", "--store", store, "--project-write", "project-alpha", "--project-write", "project-beta"], 0)
            self.run_json(["admit", "--store", store], 0)
            self.assertEqual((store / "state.json").read_bytes(), state_before)
            out = base / "out"
            exported = self.run_json(
                ["export", "--store", store, "--out", out, "--markers-file", manifest], 0
            )
            self.assertTrue(exported["marker_scan"]["clean"])
            snapshot = {"state.json": state_before}
            for path in sorted(out.rglob("*")):
                if path.is_file():
                    rel = path.relative_to(out).as_posix()
                    snapshot[rel] = path.read_bytes()
            manifest_payload = read_json(out / "manifest.json")
            artifacts = {entry["path"]: entry for entry in manifest_payload["artifacts"]}
            self.assertTrue(artifacts)
            for rel, entry in artifacts.items():
                self.assertEqual(hashlib.sha256(snapshot[rel]).hexdigest(), entry["sha256"])
            for blob in snapshot.values():
                self.assertNotIn(str(base).encode("utf-8"), blob)
            snapshots.append(snapshot)
        self.assertEqual(snapshots[0], snapshots[1])


if __name__ == "__main__":
    unittest.main()
