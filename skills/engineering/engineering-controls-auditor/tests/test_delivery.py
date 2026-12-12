import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check_delivery.py"
EXAMPLES = ROOT / "assets/examples"


class DeliveryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.contract = json.loads((EXAMPLES / "requirements.json").read_bytes())
        self.delivery = json.loads((EXAMPLES / "delivery.json").read_bytes())

    def check(self, expected, *, scope=None, pin=None, delivery=None, plan=False, binding=None):
        contract = self.folder / "requirements.json"
        candidate = self.folder / "delivery.json"
        contract.write_bytes(json.dumps(self.contract).encode())
        candidate.write_bytes(delivery if delivery is not None else json.dumps(self.delivery).encode())
        digest = pin or hashlib.sha256(contract.read_bytes()).hexdigest()
        before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        args = ["--project", scope] if scope else []
        if binding is not None:
            args.extend(["--assignment-sha256", binding])
        proc = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "--contract", contract,
                               "--sha256", digest, "--assignments" if plan else "--delivery", candidate, *args],
                              cwd=self.folder, capture_output=True, text=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(proc.returncode, expected, proc.stderr or proc.stdout)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.folder.iterdir()})
        report = json.loads(proc.stdout)
        if plan:
            self.assertIs(report["passed"], False)
            if expected != 2:
                self.assertIs(report["assignments_valid"], expected == 0)
        else:
            self.assertIs(report["passed"], expected == 0)
        return report

    def test_scoped_delivery_and_replaced_decision(self):
        report = self.check(0)
        self.assertEqual(len(report["projects"]), 7)
        self.assertEqual(sum(p["requirements"]["guide"] == "pass" for p in report["projects"].values()), 4)
        self.assertEqual(report["projects"]["local-a"]["requirements"]["guide"], "not_applicable")
        self.assertEqual(report["projects"]["pub-c"]["stage"], "pr")
        self.assertEqual(report["projects"]["local-a"]["stage"], "local")
        del self.delivery["projects"]["pub-a"]
        self.assertIn("pub-a", self.check(1)["recheck"])
        self.assertEqual(self.check(0, scope="local-a")["scope"], "local-a")
        self.check(2, scope="nonexistent")

    def test_candidate_cannot_erase_criteria_or_assignments(self):
        original = copy.deepcopy(self.delivery)
        for region in ("tasks", "receipts"):
            for field, value in (("revision", 1), ("revision", True), ("outputs", [])):
                self.delivery = copy.deepcopy(original)
                self.delivery["projects"]["pub-a"][region]["guide"][field] = value
                self.assertIn("guide", self.check(1)["recheck"]["pub-a"])
            self.delivery = copy.deepcopy(original)
            del self.delivery["projects"]["pub-a"][region]["guide"]
            self.check(1)
        self.delivery = copy.deepcopy(original)
        self.delivery["projects"]["pub-a"]["tasks"]["guide"]["owner"] = " "
        self.check(1)
        self.delivery = original
        self.delivery["version"] = "r1"
        self.check(1)

    def test_exact_commit_sources_and_required_checks(self):
        doc = self.delivery["projects"]["pub-a"]["receipts"]["guide"]
        good = copy.deepcopy(doc)
        for key, value in (("commit", "f" * 40), ("checks", {}), ("outputs", {"readme-en": "one"}),
                           ("outputs", {"readme-en": "", "readme-zh": "two"})):
            doc[key] = value
            self.check(1)
            doc.update(copy.deepcopy(good))
        for name in ("remote:gate", "enforced:gate"):
            for key, value in (("source", ""), ("source", None), ("commit", "b" * 40),
                               ("status", "unknown"), ("status", "not_run"), ("status", "fail"),
                               ("status", "not_applicable"), ("status", "configured")):
                doc["checks"][name][key] = value
                self.check(1)
                doc.update(copy.deepcopy(good))
        del doc["checks"]["remote:gate"]
        self.check(1)
        self.assertIn("pub-a", self.check(1, scope="pub-a",
                                          delivery=(EXAMPLES / "incomplete.json").read_bytes())["recheck"])

    def test_merge_order_uses_evidence_instead_of_pr_number(self):
        merges = self.delivery["projects"]["pub-a"]["merges"]
        self.assertGreater(merges[0]["pr"], merges[-1]["pr"])
        self.check(0)
        merges.reverse()
        self.check(1)
        merges.reverse()
        method = merges[-1]["method"]
        merges[-1]["method"] = "squash"
        self.check(1)
        merges[-1]["method"] = method
        self.check(0)
        del merges[-1]["source"]
        self.check(1)
        self.delivery["projects"]["pub-a"]["merges"] = []
        self.check(1)

    def test_independent_pin_and_invalid_inputs_fail_closed(self):
        pin = hashlib.sha256(json.dumps(self.contract).encode()).hexdigest()
        original = copy.deepcopy(self.contract)
        self.contract["decisions"].pop()
        self.check(2, pin=pin)
        for field, value in (("checks", []), ("projects", []), ("source", ""), ("revision", 4)):
            self.contract = copy.deepcopy(original)
            self.contract["decisions"][-1][field] = value
            self.check(2)
        self.contract = original
        self.check(2, delivery=b'{"projects":{},"projects":{}}')
        self.check(2, delivery=b"{} broken")
        self.check(1, delivery=b"{}")

    def test_pr_identity_and_enforcement_are_separate_from_execution(self):
        project = self.delivery["projects"]["pub-c"]
        checks = project["receipts"]["guide"]["checks"]
        project["pr"] += 1
        self.assertIn("@target", self.check(1)["recheck"]["pub-c"])
        project["pr"] -= 1
        checks["enforced:gate"]["status"] = "pass"
        self.assertIn("guide", self.check(1)["recheck"]["pub-c"])
        checks["enforced:gate"]["status"] = "required"
        checks["remote:gate"]["status"] = "required"
        self.check(1)
        checks["remote:gate"]["status"] = "pass"
        checks["enforced:gate"]["source"] = checks["remote:gate"]["source"]
        self.check(1)

    def test_reused_artifacts_scope_and_local_limits(self):
        outputs = self.delivery["projects"]["pub-b"]["receipts"]["guide"]["outputs"]
        outputs["readme-zh"] = outputs["readme-en"]
        self.check(1)
        self.contract["projects"]["all"] = self.contract["projects"].pop("local-c")
        self.contract["decisions"][0]["projects"][-1] = "all"
        self.check(2, scope="all")

    def test_same_commit_different_event_or_untrusted_source(self):
        for project, wrong_event in (("pub-a", "pull_request"), ("pub-c", "push")):
            proof = self.delivery["projects"][project]["receipts"]["guide"]["checks"]["remote:gate"]
            before = dict(proof)
            proof["event"] = wrong_event
            self.assertIn("guide", self.check(1)["recheck"][project])
            proof.update(before)
            proof["source"] = "run-of-the-other-event"
            self.check(1)
            proof.update(before)
            del proof["event"]
            self.check(1)
            proof.update(before)
        for runs in ({}, {"remote:gate": ""}, {"remote:other": "run-1"}):
            self.contract["projects"]["pub-a"]["runs"] = runs
            self.check(2)

    def test_known_hosted_sources_cannot_attest_local_or_policy_checks(self):
        receipts = self.delivery["projects"]["pub-a"]["receipts"]
        for rule, key, run in (("verify", "local:test", "run-100"),
                               ("verify", "local:test", "run-101"),
                               ("guide", "enforced:gate", "run-102")):
            with self.subTest(key=key, source=run):
                proof = receipts[rule]["checks"][key]
                before = proof["source"]
                proof["source"] = run
                self.assertIn(rule, self.check(1, scope="pub-a")["recheck"]["pub-a"])
                proof["source"] = before

    def test_pr_number_is_independent_of_required_execution_location(self):
        self.contract["projects"]["local-a"].update(stage="pr", pr=17)
        entry = self.delivery["projects"]["local-a"]
        entry["pr"] = 17
        self.check(0)
        entry["pr"] = 18
        self.assertIn("@target", self.check(1)["recheck"]["local-a"])
        entry["pr"] = 17
        del self.delivery["projects"]["pub-c"]["receipts"]["guide"]["checks"]["remote:gate"]
        self.assertIn("guide", self.check(1)["recheck"]["pub-c"])

    def plan(self):
        for project in self.contract["projects"].values():
            source = project["source"]
            project.clear()
            project["source"] = source
        for project in self.delivery["projects"].values():
            tasks = project["tasks"]
            project.clear()
            project["tasks"] = tasks

    def test_preflight_is_never_a_delivery(self):
        targets = copy.deepcopy(self.contract)
        self.plan()
        report = self.check(0, plan=True)
        self.assertEqual(report["scope"], "all")
        projects = report["projects"]
        self.assertEqual(sum(p["requirements"]["guide"] == "assigned" for p in projects.values()), 4)
        self.assertEqual(projects["local-a"]["requirements"]["guide"], "not_applicable")
        self.check(2)
        self.contract = targets
        self.check(1)
        self.check(2, plan=True)

    def test_preflight_requires_explicit_coverage_and_owner(self):
        self.plan()
        tasks = self.delivery["projects"]["pub-a"]["tasks"]
        guide = tasks.pop("guide")
        self.assertIn("guide", self.check(1, plan=True)["recheck"]["pub-a"])
        for key, value in (("outputs", ["readme-en"]), ("revision", 1), ("owner", "")):
            tasks["guide"] = {**guide, key: value}
            self.assertIn("guide", self.check(1, plan=True)["recheck"]["pub-a"])
        tasks["guide"] = guide
        self.delivery["projects"]["local-a"]["tasks"]["guide"] = guide
        self.assertIn("@tasks", self.check(1, plan=True)["recheck"]["local-a"])

    def test_preflight_independent_pin_and_scope(self):
        self.plan()
        self.delivery["projects"] = {"pub-b": self.delivery["projects"]["pub-b"]}
        self.assertIn("pub-a", self.check(1, plan=True)["recheck"])
        self.assertEqual(self.check(0, plan=True, scope="pub-b")["scope"], "pub-b")
        self.delivery["version"] = "r1"
        self.check(1, plan=True, scope="pub-b")
        self.delivery["version"] = "r2"
        self.check(2, plan=True, scope="pub-b", pin="0" * 64)
        self.contract["projects"]["pub-b"]["source"] = ""
        self.check(2, plan=True, scope="pub-b")

    def preflight_pin(self, scope=None):
        contract, delivery = copy.deepcopy((self.contract, self.delivery))
        self.plan()
        pin = self.check(0, plan=True, scope=scope)["assignment_sha256"]
        self.assertRegex(pin, r"^[0-9a-f]{64}$")
        self.contract, self.delivery = contract, delivery
        return pin

    def test_bind_owner_and_decision_sources(self):
        pin = self.preflight_pin()
        self.assertEqual(self.check(0)["assignment_binding"], "unbound")
        self.assertEqual(self.check(0, binding=pin)["assignment_binding"], "matched")
        task = self.delivery["projects"]["pub-a"]["tasks"]["guide"]
        for entry, key in ((task, "owner"), (self.contract["projects"]["pub-a"], "source"),
                           (self.contract["decisions"][1], "source"), (self.contract["decisions"][2], "source")):
            original = entry[key]
            entry[key] = "changed"
            self.assertEqual(self.check(1, binding=pin)["assignment_binding"], "mismatch")
            entry[key] = original
        self.check(2, binding="")
        self.delivery["assignment_sha256"] = pin
        self.check(1)

    def test_binding_scope_and_failed_plan(self):
        local = self.preflight_pin("pub-a")
        whole = self.preflight_pin()
        self.check(0, scope="pub-a", binding=local)
        self.check(1, binding=local)
        self.check(1, scope="pub-a", binding=whole)
        self.check(1, scope="pub-b", binding=local)
        self.plan()
        self.check(2, plan=True, binding=whole)
        del self.delivery["projects"]["pub-a"]
        self.assertNotIn("assignment_sha256", self.check(1, plan=True))

    def test_binding_ignores_nonsemantic_order(self):
        pin = self.preflight_pin()
        self.contract["decisions"].append(self.contract["decisions"].pop(0))
        for rule in self.contract["decisions"]:
            for key in ("checks", "projects", "outputs"):
                rule[key].reverse()
        self.delivery["projects"]["pub-a"]["tasks"]["guide"]["outputs"].reverse()
        self.delivery = json.loads(json.dumps(self.delivery, sort_keys=True))
        self.assertEqual(self.preflight_pin(), pin)
        self.check(0, binding=pin)
