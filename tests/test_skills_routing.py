import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from catalog_names import DISPATCH, DISPATCH_DIR, EXPECTED_SKILLS, WITH_DISPATCH

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skills_routing as routing

EXPECTED_CASES = 3 * EXPECTED_SKILLS
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def run_cli(*args, env=None):
    child_env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    if env:
        child_env.update(env)
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "scripts/skills_routing.py"), *args],
        capture_output=True,
        env=child_env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def decode_json(result):
    return json.loads(result.stdout.decode("utf-8", errors="strict"))


def write_fixture_repo(root, skills=("alpha", "beta"), descriptions=None, explicit=()):
    descriptions = descriptions or {}
    for name in skills:
        skill_dir = root / "skills/engineering" / name
        skill_dir.mkdir(parents=True)
        description = descriptions.get(name, f"Synthetic fixture skill {name} for routing tests.")
        frontmatter = [f"name: {name}", f"description: {description}"]
        if name in explicit:
            frontmatter.append("disable-model-invocation: true")
        (skill_dir / "SKILL.md").write_text(
            "---\n" + "\n".join(frontmatter) + "\n---\n\n# Fixture\n", encoding="utf-8"
        )
    rows = []
    for name in skills:
        rows.append(
            f"| `{name}` | {name} positive request → {name} positive criteria "
            f"| {name} neighbor request → {name} neighbor criteria "
            f"| {name} boundary request → {name} boundary criteria |"
        )
    cases = (
        "# Synthetic fixture cases\n\n"
        "| Skill | 正例 | 近邻反例 | 边界 |\n"
        "| --- | --- | --- | --- |\n"
        + "\n".join(rows)
        + "\n"
    )
    cases_path = root / "cases.md"
    cases_path.write_text(cases, encoding="utf-8")
    return cases_path, root


def real_deck():
    return routing.build_deck(ROOT, ROOT / "docs/skill-evals.md", min_cases=EXPECTED_CASES)


def make_correct_record(deck, **overrides):
    rules = {}
    records = []
    for question in deck["questions"]:
        if question["kind"] == "positive":
            choice = None if question["explicit_only"] else question["skill"]
        elif question["kind"] == "neighbor":
            choice = None
        else:
            decision = "none" if question["explicit_only"] else "target"
            rule_id = f"rule-{question['skill']}"
            rules[rule_id] = {
                "written": f"Synthetic written boundary rule for {question['skill']}.",
                "decision": decision,
            }
            records.append({
                "question_id": question["id"],
                "kind": "boundary",
                "target": question["skill"],
                "choice": None if decision == "none" else question["skill"],
                "rule": rule_id,
            })
            continue
        records.append({
            "question_id": question["id"],
            "kind": question["kind"],
            "target": question["skill"],
            "choice": choice,
        })
    record = {
        "schema": 1,
        "snapshot_fingerprint": deck["fingerprint"],
        "blind": True,
        "model": "synthetic-model-a",
        "client_version": "synthetic-client-1.0",
        "conclusion": "synthetic blind review recorded",
        "candidate_skills": list(deck["skills"]),
        "boundary_rules": rules,
        "records": records,
    }
    record.update(overrides)
    return record


def manual_deck(positive=20, neighbor=20, boundary=20, explicit_only=False):
    skills = [{
        "name": "alpha",
        "description": "Synthetic alpha skill.",
        "explicit_only": explicit_only,
    }]
    questions = []
    index = 0
    for kind, count in (("positive", positive), ("neighbor", neighbor), ("boundary", boundary)):
        for number in range(count):
            index += 1
            request = f"synthetic {kind} request {number}"
            questions.append({
                "id": index,
                "skill": "alpha",
                "kind": kind,
                "request": request,
                "criteria": f"synthetic {kind} criteria {number}",
                "request_sha256": hashlib.sha256(request.encode("utf-8")).hexdigest(),
                "explicit_only": explicit_only,
            })
    payload = json.dumps(
        {"skills": skills, "questions": [{k: q[k] for k in ("id", "skill", "kind", "request", "criteria")}
                                         for q in questions]},
        sort_keys=True, ensure_ascii=False,
    )
    return {
        "schema": 1,
        "source": "synthetic.md",
        "cases_sha256": hashlib.sha256(b"synthetic").hexdigest(),
        "catalog_sha256": hashlib.sha256(b"catalog").hexdigest(),
        "fingerprint": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        "total": len(questions),
        "skill_count": len(skills),
        "distribution": {"positive": positive, "neighbor": neighbor, "boundary": boundary},
        "skills": ["alpha"],
        "catalog": skills,
        "questions": questions,
    }


def manual_record(deck, miss_ids=(), false_trigger_ids=(), boundary_choice="alpha",
                  blind=True, rule_text="Synthetic written boundary rule.", rule_decision="target",
                  force_positive_choice=None):
    miss_ids = set(miss_ids)
    false_trigger_ids = set(false_trigger_ids)
    records = []
    for question in deck["questions"]:
        kind = question["kind"]
        explicit = question.get("explicit_only", False)
        if kind == "positive":
            if force_positive_choice is not None:
                choice = force_positive_choice
            else:
                choice = None if explicit else "alpha"
            if question["id"] in miss_ids:
                choice = "alpha" if explicit else None
        elif kind == "neighbor":
            choice = "alpha" if question["id"] in false_trigger_ids else None
        else:
            choice = boundary_choice
        entry = {
            "question_id": question["id"],
            "kind": kind,
            "target": "alpha",
            "choice": choice,
        }
        if kind == "boundary":
            entry["rule"] = "rule-a"
        records.append(entry)
    return {
        "schema": 1,
        "snapshot_fingerprint": deck["fingerprint"],
        "blind": blind,
        "model": "synthetic-model-a",
        "client_version": "synthetic-client-1.0",
        "conclusion": "synthetic blind review recorded",
        "candidate_skills": ["alpha"],
        "boundary_rules": {"rule-a": {"written": rule_text, "decision": rule_decision}},
        "records": records,
    }


def locate_sample(sample_id, observations, evidence=None, repro=None):
    sample = {
        "id": sample_id,
        "observations": observations,
        "evidence": ["synthetic observation capture"] if evidence is None else evidence,
    }
    if repro is not None:
        sample["repro"] = repro
    return sample


class SnapshotTests(unittest.TestCase):
    def test_real_deck_snapshot_has_three_cases_per_skill(self):
        result = run_cli("snapshot", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = decode_json(result)
        self.assertEqual(DISPATCH_DIR.exists(), WITH_DISPATCH)
        self.assertEqual(DISPATCH in manifest["skills"], WITH_DISPATCH)
        self.assertEqual(manifest["total"], EXPECTED_CASES)
        self.assertEqual(manifest["skill_count"], EXPECTED_SKILLS)
        kinds = ("positive", "neighbor", "boundary")
        self.assertEqual(manifest["distribution"], dict.fromkeys(kinds, EXPECTED_SKILLS))
        self.assertEqual(len(manifest["skills"]), EXPECTED_SKILLS)
        self.assertCountEqual(
            [(q["skill"], q["kind"]) for q in real_deck()["questions"]],
            [(name, kind) for name in manifest["skills"] for kind in kinds],
        )
        self.assertEqual(manifest["source"], "skill-evals.md")
        for key in ("cases_sha256", "catalog_sha256", "fingerprint"):
            self.assertRegex(manifest[key], SHA256_RE)
        repeat = decode_json(run_cli("snapshot", "--json"))
        self.assertEqual(manifest, repeat)

    def test_fixture_snapshot_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            cases, catalog = write_fixture_repo(Path(tmp))
            first = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                            "--min-cases", "6", "--json")
            second = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                             "--min-cases", "6", "--json")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(first.stdout, second.stdout)
            manifest = decode_json(first)
            self.assertEqual(manifest["total"], 6)
            self.assertEqual(manifest["distribution"], {"positive": 2, "neighbor": 2, "boundary": 2})
            self.assertEqual(manifest["skills"], ["alpha", "beta"])

    def test_pinned_snapshot_check_passes_then_detects_cases_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            pin = root / "pin.json"
            written = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                              "--min-cases", "6", "--out", str(pin), "--json")
            self.assertEqual(written.returncode, 0, written.stderr)
            self.assertEqual(pin.read_text(encoding="utf-8"), written.stdout.decode("utf-8"))
            checked = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                              "--min-cases", "6", "--check", str(pin), "--json")
            self.assertEqual(checked.returncode, 0, checked.stderr)
            self.assertEqual(decode_json(checked)["drift"], False)

            cases.write_text(cases.read_text(encoding="utf-8").replace(
                "alpha positive request", "alpha changed positive request"), encoding="utf-8")
            drifted = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                              "--min-cases", "6", "--check", str(pin), "--json")
            self.assertEqual(drifted.returncode, 1)
            report = decode_json(drifted)
            self.assertFalse(report["ok"])
            self.assertTrue(report["drift"])
            self.assertTrue(any("cases_sha256" in reason for reason in report["reasons"]))

    def test_cases_sha256_is_stable_across_lf_and_crlf(self):
        # Read the repo attribute file directly so local git config cannot mask
        # a missing LF pin for docs/skill-evals.md.
        rules = []
        for raw_line in (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            fields = line.split()
            if fields[0] == "docs/skill-evals.md":
                rules.append(fields[1:])
        attrs = {}
        for tokens in rules:
            for token in tokens:
                if token.startswith("!"):
                    attrs.pop(token[1:], None)
                elif token.startswith("-"):
                    attrs[token[1:]] = False
                elif "=" in token:
                    key, value = token.split("=", 1)
                    attrs[key] = value
                else:
                    attrs[token] = True
        self.assertEqual(attrs.get("eol"), "lf")
        self.assertIs(attrs.get("text"), True)
        deck_bytes = (ROOT / "docs/skill-evals.md").read_bytes()
        self.assertNotIn(b"\r\n", deck_bytes)
        deck_manifest = decode_json(run_cli("snapshot", "--json"))
        # scripts/skill_eval.py hashes checked-out bytes directly; on a normal LF
        # checkout that must agree with routing's LF-normalized cases_sha256.
        self.assertEqual(deck_manifest["cases_sha256"], hashlib.sha256(deck_bytes).hexdigest())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            pin = root / "pin.json"
            lf_bytes = cases.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            cases.write_bytes(lf_bytes)
            written = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                              "--min-cases", "6", "--out", str(pin), "--json")
            self.assertEqual(written.returncode, 0, written.stderr)
            lf_manifest = decode_json(written)
            cases.write_bytes(lf_bytes.replace(b"\n", b"\r\n"))
            self.assertIn(b"\r\n", cases.read_bytes())
            crlf = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                           "--min-cases", "6", "--json")
            self.assertEqual(crlf.returncode, 0, crlf.stderr)
            crlf_manifest = decode_json(crlf)
            self.assertEqual(crlf_manifest["cases_sha256"], lf_manifest["cases_sha256"])
            self.assertEqual(crlf_manifest["fingerprint"], lf_manifest["fingerprint"])
            checked = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                              "--min-cases", "6", "--check", str(pin), "--json")
            self.assertEqual(checked.returncode, 0, checked.stderr)
            self.assertFalse(decode_json(checked)["drift"])

    def test_description_drift_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            pin = root / "pin.json"
            self.assertEqual(run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                                     "--min-cases", "6", "--out", str(pin)).returncode, 0)
            skill_file = catalog / "skills/engineering/alpha/SKILL.md"
            skill_file.write_text(skill_file.read_text(encoding="utf-8").replace(
                "Synthetic fixture skill", "Changed synthetic fixture skill"), encoding="utf-8")
            checked = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                              "--min-cases", "6", "--check", str(pin), "--json")
            self.assertEqual(checked.returncode, 1)
            reasons = " ".join(decode_json(checked)["reasons"])
            self.assertIn("catalog_sha256", reasons)

    def test_count_reduction_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            pin = root / "pin.json"
            self.assertEqual(run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                                     "--min-cases", "6", "--out", str(pin)).returncode, 0)
            lines = [line for line in cases.read_text(encoding="utf-8").splitlines()
                     if "`beta`" not in line]
            cases.write_text("\n".join(lines) + "\n", encoding="utf-8")
            checked = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                              "--min-cases", "6", "--check", str(pin), "--json")
            self.assertEqual(checked.returncode, 1)
            report = decode_json(checked)
            self.assertTrue(any("count_decreased" in reason for reason in report["reasons"]))
            below = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                            "--min-cases", "6", "--json")
            self.assertEqual(below.returncode, 1)
            self.assertEqual(decode_json(below)["failures"], ["count_below_min"])

    def test_snapshot_validation_error_exits_2_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            target = root / "out.json"
            cases.write_text("# broken\n", encoding="utf-8")
            result = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                             "--min-cases", "0", "--out", str(target), "--json")
            self.assertEqual(result.returncode, 2)
            self.assertFalse(target.exists())
            self.assertTrue(result.stderr.startswith(b"error: "), result.stderr)
            payload = json.loads(result.stderr.decode("utf-8")[len("error: "):])
            self.assertEqual(payload["code"], "input_error")

    def test_non_utf8_skill_file_exits_2_without_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            (catalog / "skills/engineering/beta/SKILL.md").write_bytes(
                b"---\nname: beta\ndescription: \xff\xfe\n---\n"
            )
            target = root / "out.json"
            result = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                             "--min-cases", "0", "--out", str(target), "--json")
            self.assertEqual(result.returncode, 2)
            self.assertFalse(target.exists())
            self.assertNotIn(b"Traceback", result.stderr)
            self.assertTrue(result.stderr.startswith(b"error: "), result.stderr)
            payload = json.loads(result.stderr.decode("utf-8")[len("error: "):])
            self.assertEqual(payload["code"], "input_error")

    def test_sensitive_manifest_and_status_outputs_are_redacted(self):
        marker_source = "SECRET_MARKER_ALPHA_01"
        marker_skill = "TOKEN_MARKER_BETA_02"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root, skills=("alpha", marker_skill))
            sensitive_cases = root / f"{marker_source}.md"
            cases.rename(sensitive_cases)
            pin = root / "pin.json"
            written = run_cli("snapshot", "--cases", str(sensitive_cases), "--catalog", str(catalog),
                              "--min-cases", "6", "--out", str(pin), "--json")
            self.assertEqual(written.returncode, 0, written.stderr)
            pin_text = pin.read_text(encoding="utf-8")
            for output in (written.stdout.decode("utf-8"), pin_text):
                self.assertNotIn(marker_source, output)
                self.assertNotIn(marker_skill, output)
                self.assertIn("[REDACTED]", output)
            manifest = json.loads(pin_text)
            self.assertEqual(manifest["source"], "[REDACTED].md")
            self.assertIn("[REDACTED]", manifest["skills"])
            checked = run_cli("snapshot", "--cases", str(sensitive_cases), "--catalog", str(catalog),
                              "--check", str(pin), "--json")
            self.assertEqual(checked.returncode, 0, checked.stderr)
            checked_text = checked.stdout.decode("utf-8")
            self.assertNotIn(marker_source, checked_text)
            self.assertNotIn(marker_skill, checked_text)
            self.assertIn("[REDACTED]", checked_text)
            self.assertEqual(decode_json(checked)["drift"], False)

            raw_pin = json.loads(pin_text)
            raw_pin["source"] = f"{marker_source}.md"
            raw_pin_path = root / "raw-pin.json"
            raw_pin_path.write_text(json.dumps(raw_pin), encoding="utf-8")
            raw_checked = run_cli("snapshot", "--cases", str(sensitive_cases), "--catalog", str(catalog),
                                  "--check", str(raw_pin_path), "--json")
            self.assertEqual(raw_checked.returncode, 1)
            raw_text = raw_checked.stdout.decode("utf-8")
            self.assertNotIn(marker_source, raw_text)
            self.assertIn("[REDACTED]", raw_text)
            self.assertTrue(any("source changed" in reason
                                for reason in decode_json(raw_checked)["reasons"]))

            status = run_cli("status", "--cases", str(sensitive_cases), "--catalog", str(catalog),
                             "--min-cases", "6", "--json")
            self.assertEqual(status.returncode, 0, status.stderr)
            status_text = status.stdout.decode("utf-8")
            self.assertNotIn(marker_source, status_text)
            self.assertNotIn(marker_skill, status_text)
            self.assertIn("[REDACTED]", status_text)
            self.assertGreater(decode_json(status)["redaction"]["fields"], 0)

    def test_snapshot_rejects_skills_colliding_after_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root, skills=("SECRET_SKILL_A", "TOKEN_SKILL_B"))
            target = root / "pin.json"
            result = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                             "--min-cases", "6", "--out", str(target), "--json")
            self.assertEqual(result.returncode, 2)
            self.assertFalse(target.exists())
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(b"SECRET_SKILL_A", result.stderr)
            self.assertNotIn(b"TOKEN_SKILL_B", result.stderr)
            self.assertTrue(result.stderr.startswith(b"error: "), result.stderr)
            payload = json.loads(result.stderr.decode("utf-8")[len("error: "):])
            self.assertEqual(payload["code"], "input_error")
            self.assertIn("redaction", payload["message"])

    def test_check_reasons_are_field_only_with_sensitive_source(self):
        marker_source = "SECRET_MARKER_ALPHA_01"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            sensitive_cases = root / f"{marker_source}.md"
            cases.rename(sensitive_cases)
            pin = root / "pin.json"
            self.assertEqual(run_cli("snapshot", "--cases", str(sensitive_cases), "--catalog", str(catalog),
                                     "--min-cases", "6", "--out", str(pin)).returncode, 0)
            raw_pin = json.loads(pin.read_text(encoding="utf-8"))
            raw_pin["source"] = f"{marker_source}.md"
            raw_pin["distribution"]["positive"] += 1
            raw_pin["distribution"]["boundary"] -= 1
            raw_pin_path = root / "raw-pin.json"
            raw_pin_path.write_text(json.dumps(raw_pin), encoding="utf-8")
            checked = run_cli("snapshot", "--cases", str(sensitive_cases), "--catalog", str(catalog),
                              "--check", str(raw_pin_path), "--json")
            self.assertEqual(checked.returncode, 1)
            text = checked.stdout.decode("utf-8")
            self.assertNotIn(marker_source, text)
            self.assertIn("[REDACTED]", text)
            report = decode_json(checked)
            self.assertFalse(report["ok"])
            self.assertTrue(report["drift"])
            self.assertEqual(report["reasons"], ["source changed", "distribution changed"])
            self.assertNotIn("pinned=", text)
            self.assertNotIn("current=", text)

    def test_check_detects_source_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            pin = root / "pin.json"
            self.assertEqual(run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                                     "--min-cases", "6", "--out", str(pin)).returncode, 0)
            data = json.loads(pin.read_text(encoding="utf-8"))
            data["source"] = "other-cases.md"
            pin.write_text(json.dumps(data), encoding="utf-8")
            checked = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                              "--check", str(pin), "--json")
            self.assertEqual(checked.returncode, 1)
            report = decode_json(checked)
            self.assertFalse(report["ok"])
            self.assertEqual(report["reasons"], ["source changed"])

    def test_check_mode_uses_pinned_manifest_and_ignores_min_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            pin = root / "pin.json"
            self.assertEqual(run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                                     "--min-cases", "6", "--out", str(pin)).returncode, 0)
            checked = run_cli("snapshot", "--cases", str(cases), "--catalog", str(catalog),
                              "--min-cases", "999", "--check", str(pin), "--json")
            self.assertEqual(checked.returncode, 0, checked.stderr)
            report = decode_json(checked)
            self.assertTrue(report["ok"])
            self.assertFalse(report["drift"])
            self.assertEqual(report["reasons"], [])


class ScoreTests(unittest.TestCase):
    def test_all_correct_real_deck_record_passes(self):
        deck = real_deck()
        record = make_correct_record(deck)
        with tempfile.TemporaryDirectory() as tmp:
            record_path = Path(tmp) / "record.json"
            record_path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            result = run_cli("score", "--record", str(record_path), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            report = decode_json(result)
            self.assertTrue(report["ok"])
            self.assertEqual(report["summary"]["covered"], EXPECTED_CASES)
            self.assertEqual(report["summary"]["positive"]["total"], EXPECTED_SKILLS)
            self.assertEqual(report["summary"]["positive"]["hits"], EXPECTED_SKILLS)
            self.assertEqual(report["summary"]["neighbor"]["false_triggers"], 0)
            self.assertEqual(report["summary"]["boundary"]["consistent"], EXPECTED_SKILLS)
            self.assertEqual(len(report["details"]), EXPECTED_CASES)
            self.assertEqual(report["conclusion"], "pass")

    def test_positive_rate_threshold_boundary(self):
        deck = manual_deck(positive=20, neighbor=20, boundary=20)
        passed = routing.evaluate_record(deck, manual_record(deck, miss_ids={1}))
        self.assertTrue(passed["ok"], passed["failures"])
        self.assertEqual(passed["summary"]["positive"]["hits"], 19)
        self.assertTrue(passed["summary"]["positive"]["passed"])

        failed = routing.evaluate_record(deck, manual_record(deck, miss_ids={1, 2}))
        self.assertFalse(failed["ok"])
        self.assertIn("positive_below_threshold", failed["failures"])
        self.assertEqual(failed["summary"]["positive"]["hits"], 18)

    def test_neighbor_false_trigger_threshold_boundary(self):
        deck = manual_deck(positive=20, neighbor=50, boundary=20)
        neighbor_ids = [q["id"] for q in deck["questions"] if q["kind"] == "neighbor"]
        at_limit = routing.evaluate_record(deck, manual_record(deck, false_trigger_ids=neighbor_ids[:1]))
        self.assertTrue(at_limit["ok"], at_limit["summary"])
        self.assertTrue(at_limit["summary"]["neighbor"]["passed"])

        over_limit = routing.evaluate_record(deck, manual_record(deck, false_trigger_ids=neighbor_ids[:2]))
        self.assertFalse(over_limit["ok"])
        self.assertIn("neighbor_above_threshold", over_limit["failures"])
        self.assertEqual(over_limit["summary"]["neighbor"]["false_triggers"], 2)

    def test_unblinded_and_missing_records_fail_closed(self):
        deck = real_deck()
        unblinded = make_correct_record(deck, blind=False)
        unblinded_report = routing.evaluate_record(deck, unblinded)
        self.assertFalse(unblinded_report["ok"])
        self.assertIn("unblinded", unblinded_report["failures"])

        missing = make_correct_record(deck)
        removed = missing["records"].pop(0)
        missing_report = routing.evaluate_record(deck, missing)
        self.assertFalse(missing_report["ok"])
        self.assertIn("missing_records", missing_report["failures"])
        self.assertEqual(missing_report["summary"]["covered"], EXPECTED_CASES - 1)
        self.assertEqual(missing_report["details"][removed["question_id"] - 1]["outcome"], "missing_record")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "record.json"
            path.write_text(json.dumps(missing, ensure_ascii=False), encoding="utf-8")
            result = run_cli("score", "--record", str(path), "--json")
            self.assertEqual(result.returncode, 1)
            self.assertFalse(decode_json(result)["ok"])

    def test_boundary_written_rule_consistency_fail_closed(self):
        deck = manual_deck(positive=20, neighbor=20, boundary=20)
        inconsistent = routing.evaluate_record(deck, manual_record(deck, boundary_choice=None))
        self.assertFalse(inconsistent["ok"])
        self.assertIn("boundary_inconsistent", inconsistent["failures"])
        self.assertEqual(inconsistent["summary"]["boundary"]["inconsistent"], 20)

        record = manual_record(deck, rule_text="   ")
        missing_rule = routing.evaluate_record(deck, record)
        self.assertFalse(missing_rule["ok"])
        self.assertIn("boundary_rule_missing", missing_rule["failures"])
        self.assertEqual(missing_rule["summary"]["boundary"]["missing_rules"], 20)

        record = manual_record(deck)
        record["records"][-1]["rule"] = "unknown-rule"
        unknown_rule = routing.evaluate_record(deck, record)
        self.assertFalse(unknown_rule["ok"])
        self.assertIn("boundary_rule_missing", unknown_rule["failures"])

    def test_explicit_only_positive_requires_no_automatic_selection(self):
        deck = manual_deck(positive=20, neighbor=20, boundary=20, explicit_only=True)
        record = manual_record(deck, boundary_choice=None, rule_decision="none")
        self.assertTrue(routing.evaluate_record(deck, record)["ok"])
        automatic = manual_record(deck, boundary_choice="alpha", rule_decision="none",
                                  force_positive_choice="alpha")
        report = routing.evaluate_record(deck, automatic)
        self.assertFalse(report["ok"])
        self.assertIn("forbidden_automatic_choice", report["failures"])
        self.assertIn("positive_below_threshold", report["failures"])

    def test_malformed_record_exits_2_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            deck = routing.build_deck(catalog, cases)
            record = make_correct_record(deck)
            record["records"][1]["question_id"] = record["records"][0]["question_id"]
            record_path = root / "record.json"
            record_path.write_text(json.dumps(record), encoding="utf-8")
            out = root / "report.json"
            result = run_cli("score", "--cases", str(cases), "--catalog", str(catalog),
                             "--record", str(record_path), "--out", str(out), "--json")
            self.assertEqual(result.returncode, 2)
            self.assertFalse(out.exists())
            self.assertTrue(result.stderr.startswith(b"error: "))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            record = make_correct_record(routing.build_deck(catalog, cases), snapshot_fingerprint="0" * 64)
            record_path = root / "record.json"
            record_path.write_text(json.dumps(record), encoding="utf-8")
            stale = run_cli("score", "--cases", str(cases), "--catalog", str(catalog),
                            "--record", str(record_path), "--json")
            self.assertEqual(stale.returncode, 1)
            self.assertIn("snapshot_fingerprint_mismatch", decode_json(stale)["failures"])

            invalid = make_correct_record(routing.build_deck(catalog, cases))
            invalid["records"][0]["choice"] = "not-a-skill"
            record_path.write_text(json.dumps(invalid), encoding="utf-8")
            rejected = run_cli("score", "--cases", str(cases), "--catalog", str(catalog),
                               "--record", str(record_path), "--json")
            self.assertEqual(rejected.returncode, 2)


class LocateTests(unittest.TestCase):
    def test_six_fault_classes_with_evidence_and_confidence_bounds(self):
        samples = [
            locate_sample("s-dispatch", {"assigned": False, "expected_skill": "alpha"},
                          repro="synthetic dispatch replay"),
            locate_sample("s-load", {"assigned": True, "expected_skill": "alpha",
                                     "expected_version": "v2", "loaded_version": "v1"},
                          repro="synthetic stale session replay"),
            locate_sample("s-selection", {"assigned": True, "expected_skill": "alpha",
                                          "selected_skill": "beta", "candidate_skills": ["alpha", "beta"],
                                          "expected_version": "v2", "loaded_version": "v2"},
                          repro="synthetic routing replay"),
            locate_sample("s-content", {"assigned": True, "expected_skill": "alpha",
                                        "selected_skill": "alpha", "candidate_skills": ["alpha"],
                                        "expected_version": "v2", "loaded_version": "v2",
                                        "body_has_required_step": False,
                                        "missing_steps": ["verify-rollback"],
                                        "external_tool_available": True},
                          repro="synthetic body gap replay"),
            locate_sample("s-environment", {"assigned": True, "expected_skill": "alpha",
                                            "selected_skill": "alpha", "candidate_skills": ["alpha"],
                                            "expected_version": "v2", "loaded_version": "v2",
                                            "body_has_required_step": True,
                                            "external_tool_available": False,
                                            "external_tool": "synthetic-tool"},
                          repro="synthetic environment replay"),
            locate_sample("s-execution", {"assigned": True, "expected_skill": "alpha",
                                          "selected_skill": "alpha", "candidate_skills": ["alpha"],
                                          "expected_version": "v2", "loaded_version": "v2",
                                          "body_has_required_step": True,
                                          "external_tool_available": True,
                                          "execution_failed": True,
                                          "execution_detail": "wrong step order"},
                          repro="synthetic execution replay"),
        ]
        report = routing.locate_samples(samples)
        self.assertTrue(report["ok"])
        categories = {item["id"]: item["category"] for item in report["results"]}
        self.assertEqual(categories, {
            "s-dispatch": "分发",
            "s-load": "加载",
            "s-selection": "选用",
            "s-content": "内容",
            "s-environment": "环境",
            "s-execution": "执行",
        })
        revisions = {item["id"]: item["suggest_body_revision"] for item in report["results"]}
        self.assertEqual(revisions, {
            "s-dispatch": False,
            "s-load": False,
            "s-selection": False,
            "s-content": True,
            "s-environment": False,
            "s-execution": False,
        })
        for item in report["results"]:
            self.assertEqual(item["confidence"], "high")
            self.assertTrue(item["basis"])
            self.assertTrue(item["confidence_boundaries"])
            self.assertTrue(item["repro"].startswith("synthetic "))
            self.assertTrue(item["root_cause_key"])
            if item["category"] == "内容":
                self.assertIn("补充", item["recommendation"])
            else:
                self.assertIn("正文", item["recommendation"])
        self.assertEqual(report["summary"]["by_category"], {
            "分发": 1, "加载": 1, "选用": 1, "环境": 1, "内容": 1, "执行": 1,
        })

    def test_unknown_when_evidence_insufficient_or_conflicting(self):
        samples = [
            locate_sample("u-none", {"assigned": False}, evidence=[]),
            locate_sample("u-healthy", {"assigned": True, "expected_skill": "alpha",
                                        "selected_skill": "alpha", "candidate_skills": ["alpha"],
                                        "expected_version": "v2", "loaded_version": "v2",
                                        "body_has_required_step": True,
                                        "external_tool_available": True,
                                        "execution_failed": False}),
            locate_sample("u-conflict", {"assigned": True, "expected_skill": "alpha",
                                         "body_has_required_step": True,
                                         "missing_steps": ["verify-rollback"]}),
        ]
        report = routing.locate_samples(samples)
        for item in report["results"]:
            self.assertEqual(item["category"], "unknown")
            self.assertEqual(item["confidence"], "unknown")
            self.assertFalse(item["suggest_body_revision"])
            self.assertIsNone(item["root_cause_key"])
            self.assertTrue(item["unknown_reason"])
        self.assertEqual(sorted(report["unknown_samples"]), ["u-conflict", "u-healthy", "u-none"])
        self.assertEqual(report["tracking_items"], [])
        self.assertEqual(report["summary"]["unknown"], 3)

    def test_same_root_cause_is_merged_into_one_tracking_item(self):
        samples = [
            locate_sample("m1", {"assigned": True, "expected_skill": "alpha",
                                 "selected_skill": "alpha", "candidate_skills": ["alpha"],
                                 "expected_version": "v2", "loaded_version": "v2",
                                 "body_has_required_step": False,
                                 "missing_steps": ["verify-rollback"],
                                 "external_tool_available": True}),
            locate_sample("m2", {"assigned": True, "expected_skill": "alpha",
                                 "selected_skill": "alpha", "candidate_skills": ["alpha"],
                                 "expected_version": "v2", "loaded_version": "v2",
                                 "body_has_required_step": False,
                                 "missing_steps": ["verify-rollback"],
                                 "external_tool_available": True}),
            locate_sample("m3", {"assigned": True, "expected_skill": "alpha",
                                 "selected_skill": "beta", "candidate_skills": ["alpha", "beta"],
                                 "expected_version": "v2", "loaded_version": "v2"}),
        ]
        report = routing.locate_samples(samples)
        self.assertEqual(len(report["tracking_items"]), 2)
        merged = report["tracking_items"][0]
        self.assertEqual(merged["sample_ids"], ["m1", "m2"])
        self.assertEqual(merged["occurrences"], 2)
        self.assertTrue(merged["suggest_body_revision"])
        self.assertEqual(report["summary"]["merged_duplicates"], 1)
        second = report["tracking_items"][1]
        self.assertEqual(second["category"], "选用")
        self.assertFalse(second["suggest_body_revision"])

    def test_locate_redacts_sensitive_markers(self):
        marker_one = "SECRET_MARKER_ALPHA_01"
        marker_two = "TOKEN_MARKER_BETA_02"
        samples = [
            locate_sample(
                "r1",
                {"assigned": True, "expected_skill": "alpha", "selected_skill": "alpha",
                 "candidate_skills": ["alpha"], "expected_version": "v2", "loaded_version": "v2",
                 "body_has_required_step": False, "missing_steps": ["verify-rollback"],
                 "external_tool_available": True},
                evidence=[f"synthetic capture with {marker_one} and {marker_two}"],
                repro=f"synthetic replay {marker_one}",
            )
        ]
        report = routing.locate_samples(samples)
        serialized = json.dumps(report, ensure_ascii=False)
        self.assertNotIn(marker_one, serialized)
        self.assertNotIn(marker_two, serialized)
        self.assertIn("[REDACTED]", serialized)
        self.assertGreater(report["redaction"]["fields"], 0)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_path = root / "samples.json"
            input_path.write_text(json.dumps({"schema": 1, "samples": samples}), encoding="utf-8")
            out = root / "report.json"
            result = run_cli("locate", "--input", str(input_path), "--out", str(out), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            for text in (result.stdout.decode("utf-8"), out.read_text(encoding="utf-8")):
                self.assertNotIn(marker_one, text)
                self.assertNotIn(marker_two, text)
                self.assertIn("[REDACTED]", text)

    def test_locate_validation_error_exits_2_zero_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_path = root / "samples.json"
            out = root / "report.json"
            input_path.write_text(json.dumps({"schema": 1, "samples": [
                {"id": "x", "observations": {"assigned": "not-a-bool"}, "evidence": []},
            ]}), encoding="utf-8")
            result = run_cli("locate", "--input", str(input_path), "--out", str(out), "--json")
            self.assertEqual(result.returncode, 2)
            self.assertFalse(out.exists())
            self.assertTrue(result.stderr.startswith(b"error: "))


class RegressionTests(unittest.TestCase):
    def test_false_trigger_registration_is_idempotent_and_linked_to_deck(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            ledger = root / "ledger.json"
            records = root / "records.json"
            payload = {
                "schema": 1,
                "cases": [{
                    "skill": "alpha",
                    "request": "real task that wrongly triggered alpha",
                    "triggered_skill": "alpha",
                    "source": "real",
                    "note": "synthetic regression seed",
                }],
            }
            records.write_text(json.dumps(payload), encoding="utf-8")
            first = run_cli("regress", "--cases", str(cases), "--catalog", str(catalog),
                            "--ledger", str(ledger), "--records", str(records), "--json")
            self.assertEqual(first.returncode, 0, first.stderr)
            report = decode_json(first)
            self.assertEqual(report["summary"]["added"], 1)
            self.assertEqual(report["summary"]["total"], 1)
            stored = json.loads(ledger.read_text(encoding="utf-8"))
            entry = stored["entries"][0]
            self.assertEqual(entry["skill"], "alpha")
            self.assertEqual(entry["source"], "real")
            self.assertEqual(entry["snapshot_fingerprint"], routing.build_deck(catalog, cases)["fingerprint"])
            self.assertEqual(len(entry["linked_questions"]), 1)
            self.assertTrue(entry["key"])
            first_bytes = ledger.read_bytes()

            second = run_cli("regress", "--cases", str(cases), "--catalog", str(catalog),
                             "--ledger", str(ledger), "--records", str(records), "--json")
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(decode_json(second)["summary"]["added"], 0)
            self.assertEqual(decode_json(second)["summary"]["duplicates"], 1)
            self.assertEqual(ledger.read_bytes(), first_bytes)

            duplicated = {
                "schema": 1,
                "cases": [
                    {"skill": "alpha", "request": "another synthetic false trigger",
                     "triggered_skill": "alpha", "source": "real"},
                    {"skill": "alpha", "request": "another synthetic false trigger",
                     "triggered_skill": "alpha", "source": "real"},
                ],
            }
            records.write_text(json.dumps(duplicated), encoding="utf-8")
            third = run_cli("regress", "--cases", str(cases), "--catalog", str(catalog),
                            "--ledger", str(ledger), "--records", str(records), "--json")
            self.assertEqual(third.returncode, 0, third.stderr)
            summary = decode_json(third)["summary"]
            self.assertEqual(summary["added"], 1)
            self.assertEqual(summary["duplicates"], 1)
            self.assertEqual(summary["total"], 2)

    def test_regression_redaction_counts_request_and_note_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            ledger = root / "ledger.json"
            records = root / "records.json"
            payload = {
                "schema": 1,
                "cases": [{
                    "skill": "alpha",
                    "request": "synthetic SECRET_MARKER_ALPHA_01 request",
                    "triggered_skill": "alpha",
                    "source": "real",
                    "note": "synthetic TOKEN_MARKER_BETA_02 note",
                }],
            }
            records.write_text(json.dumps(payload), encoding="utf-8")
            result = run_cli("regress", "--cases", str(cases), "--catalog", str(catalog),
                             "--ledger", str(ledger), "--records", str(records), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            report = decode_json(result)
            self.assertGreaterEqual(report["redaction"]["fields"], 2)
            output_text = result.stdout.decode("utf-8")
            for marker in ("SECRET_MARKER_ALPHA_01", "TOKEN_MARKER_BETA_02"):
                self.assertNotIn(marker, output_text)
            ledger_text = ledger.read_text(encoding="utf-8")
            self.assertNotIn("SECRET_MARKER_ALPHA_01", ledger_text)
            self.assertNotIn("TOKEN_MARKER_BETA_02", ledger_text)
            self.assertIn("[REDACTED]", ledger_text)
            entry = json.loads(ledger_text)["entries"][0]
            self.assertEqual(entry["request"], "synthetic [REDACTED] request")
            self.assertEqual(entry["note"], "synthetic [REDACTED] note")

    def test_regression_validation_error_leaves_ledger_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            ledger = root / "ledger.json"
            ledger.write_text(json.dumps({"schema": 1, "entries": []}, ensure_ascii=False),
                              encoding="utf-8")
            before = ledger.read_bytes()
            records = root / "records.json"
            records.write_text(json.dumps({"schema": 1, "cases": [
                {"skill": "unknown-skill", "request": "synthetic", "triggered_skill": "alpha",
                 "source": "real"},
            ]}), encoding="utf-8")
            result = run_cli("regress", "--cases", str(cases), "--catalog", str(catalog),
                             "--ledger", str(ledger), "--records", str(records), "--json")
            self.assertEqual(result.returncode, 2)
            self.assertEqual(ledger.read_bytes(), before)
            self.assertTrue(result.stderr.startswith(b"error: "))

            records.write_text(json.dumps({"schema": 1, "cases": [
                {"skill": "alpha", "request": "synthetic", "triggered_skill": "alpha",
                 "source": "real"},
            ]}), encoding="utf-8")
            ledger.write_text("{not json", encoding="utf-8")
            corrupt = ledger.read_bytes()
            corrupt_result = run_cli("regress", "--cases", str(cases), "--catalog", str(catalog),
                                     "--ledger", str(ledger), "--records", str(records), "--json")
            self.assertEqual(corrupt_result.returncode, 2)
            self.assertEqual(ledger.read_bytes(), corrupt)


class CliAndStatusTests(unittest.TestCase):
    def test_status_reports_snapshot_thresholds_and_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, catalog = write_fixture_repo(root)
            ledger = root / "ledger.json"
            records = root / "records.json"
            records.write_text(json.dumps({"schema": 1, "cases": [{
                "skill": "beta", "request": "synthetic field false trigger",
                "triggered_skill": "beta", "source": "real",
            }]}), encoding="utf-8")
            self.assertEqual(run_cli("regress", "--cases", str(cases), "--catalog", str(catalog),
                                     "--ledger", str(ledger), "--records", str(records)).returncode, 0)
            status = run_cli("status", "--cases", str(cases), "--catalog", str(catalog),
                             "--ledger", str(ledger), "--min-cases", "6", "--json")
            self.assertEqual(status.returncode, 0, status.stderr)
            report = decode_json(status)
            self.assertTrue(report["ok"])
            self.assertEqual(report["snapshot"]["total"], 6)
            self.assertEqual(report["snapshot"]["distribution"],
                             {"positive": 2, "neighbor": 2, "boundary": 2})
            self.assertEqual(report["thresholds"]["positive_min_rate"], 0.95)
            self.assertEqual(report["thresholds"]["neighbor_max_false_trigger_rate"], 0.02)
            self.assertEqual(report["ledger"], {"exists": True, "total": 1})

    def test_cli_errors_are_structured_and_utf8_output_survives_gbk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            record = root / "record.json"
            record.write_text("{broken", encoding="utf-8")
            result = run_cli("score", "--record", str(record), "--json")
            self.assertEqual(result.returncode, 2)
            self.assertTrue(result.stderr.startswith(b"error: "))
            error_payload = json.loads(result.stderr.decode("utf-8")[len("error: "):])
            self.assertEqual(error_payload["code"], "input_error")

        bad_subcommand = run_cli("does-not-exist")
        self.assertEqual(bad_subcommand.returncode, 2)
        self.assertTrue(bad_subcommand.stderr.startswith(b"error: "))

        samples_payload = {
            "schema": 1,
            "samples": [locate_sample("utf8-sample", {
                "assigned": False, "expected_skill": "alpha",
            }, repro="合成复现样例")],
        }
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "samples.json"
            input_path.write_text(json.dumps(samples_payload, ensure_ascii=False), encoding="utf-8")
            first = run_cli("locate", "--input", str(input_path), "--json",
                            env={"PYTHONIOENCODING": "gbk:strict"})
            second = run_cli("locate", "--input", str(input_path), "--json",
                             env={"PYTHONIOENCODING": "gbk:strict"})
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(first.stdout, second.stdout)
            decoded = json.loads(first.stdout.decode("utf-8", errors="strict"))
            self.assertEqual(decoded["results"][0]["category"], "分发")
            self.assertIn("分发", first.stdout.decode("utf-8", errors="strict"))


if __name__ == "__main__":
    unittest.main()
