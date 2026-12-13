"""Replay redacted snapshots without a client or a session registry."""

import io
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

checker = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/check_handoff.py"))


def row(project="one/lib", item="MR1", state="new"):
    target = dict(project=project, session="client/" + project, owner="team",
                  item=item, version="rev1")
    record = dict(target=target, matches=[target.copy()], writers=[], state=state)
    if state in ("accepted", "completed"):
        record["receipt"] = dict(target, ref="ack/" + project + "/" + item)
    if state == "completed":
        record["receipt"]["result"] = "checks/" + project + "/" + item
    return record


class HandoffTest(unittest.TestCase):
    def run_cli(self, raw, expected):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("sys.stdin", io.StringIO(raw)), patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            self.assertEqual(checker["main"](["-"]), expected)
        if expected == 2:
            self.assertEqual(stdout.getvalue(), "")
            self.assertTrue(stderr.getvalue())
            self.assertNotIn("one/lib", stderr.getvalue())
            return
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn("one/lib", stdout.getvalue())
        return json.loads(stdout.getvalue())

    def test_four_items_two_sessions(self):
        rows = [row(project, item) for project in ("one/lib", "two/lib") for item in ("MR1", "MR2")]
        report = self.run_cli(json.dumps(rows), 0)
        self.assertEqual(report["status"], "ready")
        self.assertEqual([r["index"] for r in report["items"]], list(range(4)))
        self.assertTrue(all(r["status"] == "ready" and not r["reasons"] for r in report["items"]))

    def test_no_fallback_or_duplicate_dispatch(self):
        target = row()["target"]
        for change in (dict(matches=[]), dict(matches=[target, target]),
                       dict(writers=["other"]), dict(writers=[target["session"]]),
                       dict(state="sent"), dict(state="timeout"), dict(state="unknown")):
            with self.subTest(change=change):
                report = self.run_cli(json.dumps([dict(row(), **change)]), 1)
                self.assertEqual(report["status"], "reconcile")
                self.assertTrue(report["items"][0]["reasons"])

    def test_reserved_status_is_not_an_identity_or_verification(self):
        for placeholder in ("TBD", "未验证", "-", "None", "pending", "NA"):
            for state in ("new", "accepted", "completed"):
                with self.subTest(placeholder=placeholder, state=state):
                    record = row(state=state)
                    if state == "new":
                        record["target"]["version"] = record["matches"][0]["version"] = placeholder
                    else:
                        record["receipt"]["result" if state == "completed" else "ref"] = placeholder
                    self.run_cli(json.dumps([record]), 2)

    def test_utf8_pipe_ignores_console_encoding(self):
        record = row()
        record["target"]["version"] = record["matches"][0]["version"] = "未知"
        data = json.dumps([record], ensure_ascii=False).encode("utf-8")
        with io.TextIOWrapper(io.BytesIO(data), encoding="cp1252") as stream:
            with patch("sys.stdin", stream), patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
                self.assertEqual(checker["main"](["-"]), 2)

    def test_each_identity_field_must_still_match(self):
        for key in row()["target"]:
            for source in ("current", "receipt"):
                with self.subTest(key=key, source=source):
                    record = row(state="completed")
                    observed = record["matches"][0] if source == "current" else record["receipt"]
                    observed[key] = "two/lib"
                    self.assertEqual(self.run_cli(json.dumps([record]), 1)["status"], "reconcile")

    def test_placeholder_is_neither_a_version_nor_a_receipt(self):
        for key, value in (("version", "unknown"), ("owner", "?"), ("result", "未知"), ("ref", "N/A")):
            with self.subTest(key=key):
                record = row(state="completed")
                if key in record["target"]:
                    record["target"][key] = record["matches"][0][key] = value
                record["receipt"][key] = value
                self.run_cli(json.dumps([record]), 2)

    def test_duplicate_work_even_after_version_change(self):
        other = row()
        other["target"]["version"] = other["matches"][0]["version"] = "rev2"
        report = self.run_cli(json.dumps([row(), other]), 1)
        self.assertEqual([r["status"] for r in report["items"]], ["reconcile", "reconcile"])

    def test_acceptance_and_partial_results(self):
        a, b = row(state="accepted"), row(item="MR2", state="completed")
        for records, expected in (([a], "accepted"), ([b], "completed"),
                                  ([a, b], "pending"), ([row(), b], "pending")):
            self.assertEqual(self.run_cli(json.dumps(records), 0)["status"], expected)
        b["receipt"].pop("result")
        report = self.run_cli(json.dumps([a, b]), 1)
        self.assertEqual([r["status"] for r in report["items"]], ["accepted", "reconcile"])
        a.pop("receipt")
        self.assertEqual(self.run_cli(json.dumps([a]), 1)["status"], "reconcile")

    def test_unknown_identity_is_not_a_match_even_if_repeated(self):
        for field in row()["target"]:
            for state in ("new", "accepted", "completed"):
                with self.subTest(field=field, state=state):
                    record = row(state=state)
                    for identity in (record["target"], *record["matches"], record.get("receipt", {})):
                        identity[field] = None
                    report = self.run_cli(json.dumps([record]), 1)
                    self.assertIn("unknown_identity", report["items"][0]["reasons"])

    def test_invalid_or_ambiguous_input_is_never_ready(self):
        raw = json.dumps([row()])
        for value in ("[", "[]", "null", "[1]", raw.replace('"new"', '"sent", "state":"new"'),
                      raw.replace('"rev1"', '"  "'), raw.replace('"rev1"', 'true'),
                      raw.replace('"new"', '"mistyped"'), raw.replace('"writers": []', '"writers": null'),
                      json.dumps([dict(row(state="accepted"), state="new")])):
            with self.subTest(value=value):
                self.run_cli(value, 2)


if __name__ == "__main__":
    unittest.main()
