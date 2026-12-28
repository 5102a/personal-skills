#!/usr/bin/env python3
"""Regression tests for the synthetic install/uninstall/rollback drill."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import rollback_drill

DRILL = SCRIPTS / "rollback_drill.py"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EXPECTED_STEPS = [
    "install.preview_zero_write",
    "install.apply",
    "verify.installed_copy_and_contract_fingerprint",
    "verify.contract_alignment_and_tamper_gate",
    "install.idempotent_repeat",
    "uninstall.cleanup",
    "rollback.absent_baseline",
    "installer.strict_conflict_preflight",
    "installer.preview_zero_write",
    "installer.install_auto",
    "installer.verify_exact_versions",
    "installer.idempotent_repeat",
    "installer.uninstall_cleanup",
    "installer.rollback_absent_baseline",
    "fault.install_v1",
    "fault.interrupted_update",
    "fault.resume_interrupted",
    "fault.fingerprint_mismatch",
    "fault.resume_fingerprint",
    "rollback_old.install_v1",
    "rollback_old.upgrade_v2",
    "rollback_old.restore_v1",
]


def run_drill(args: list[str], env: dict[str, str] | None = None, timeout: int = 240):
    command = [sys.executable, "-I", "-B", str(DRILL), *args]
    return subprocess.run(
        command,
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="strict",
        creationflags=CREATE_NO_WINDOW,
        timeout=timeout,
    )


def isolated_env(base: Path) -> tuple[dict[str, str], Path, Path]:
    sentinel = base / "home"
    sentinel.mkdir()
    (sentinel / "keep.txt").write_text("do not touch\n", encoding="utf-8")
    isolated_tmp = base / "tmp"
    isolated_tmp.mkdir()
    env = os.environ.copy()
    env["HOME"] = str(sentinel)
    env["USERPROFILE"] = str(sentinel)
    env["TMPDIR"] = str(isolated_tmp)
    env["TEMP"] = str(isolated_tmp)
    env["TMP"] = str(isolated_tmp)
    return env, sentinel, isolated_tmp


class RollbackDrillTest(unittest.TestCase):
    def test_snapshot_restore_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "device"
            old_file = root / "clients" / "agents" / "skills" / "old-skill" / "SKILL.md"
            old_file.parent.mkdir(parents=True)
            old_bytes = b"---\nname: old-skill\n---\nold version\n"
            old_file.write_bytes(old_bytes)
            (root / "empty-dir").mkdir()
            external = base / "external"
            external.mkdir()
            (external / "keep.txt").write_text("external\n", encoding="utf-8")
            link = root / "external-link"
            try:
                os.symlink(str(external), str(link), target_is_directory=True)
                link_created = True
            except OSError:
                link_created = False

            baseline = rollback_drill.snapshot_tree(root)
            digest = rollback_drill.snapshot_digest(baseline)
            self.assertEqual(digest, rollback_drill.snapshot_digest(rollback_drill.snapshot_tree(root)))

            old_file.write_bytes(b"modified\n")
            (root / "extra-dir" / "nested").mkdir(parents=True)
            (root / "extra-dir" / "nested" / "extra.txt").write_text("extra\n", encoding="utf-8")
            new_skill = root / "clients" / "agents" / "skills" / "new-skill"
            new_skill.mkdir()
            (new_skill / "SKILL.md").write_text("new\n", encoding="utf-8")
            (old_file.parent / "junk.bin").write_bytes(b"junk")
            changed = rollback_drill.snapshot_tree(root)
            self.assertNotEqual(rollback_drill.snapshot_digest(changed), digest)

            rollback_drill.restore_tree(root, baseline)
            restored = rollback_drill.snapshot_tree(root)
            self.assertTrue(rollback_drill.snapshots_equal(restored, baseline))
            self.assertEqual(rollback_drill.snapshot_digest(restored), digest)
            self.assertEqual(old_file.read_bytes(), old_bytes)
            self.assertFalse((root / "extra-dir").exists())
            self.assertFalse(new_skill.exists())
            self.assertTrue((root / "empty-dir").is_dir())
            if link_created:
                self.assertTrue(rollback_drill.is_link(link))
                self.assertTrue(link.is_dir())
            self.assertEqual((external / "keep.txt").read_text(encoding="utf-8"), "external\n")

            rollback_drill.restore_tree(root, None)
            self.assertFalse(root.exists())
            self.assertEqual((external / "keep.txt").read_text(encoding="utf-8"), "external\n")

    def test_installer_environment_is_scoped_to_synthetic_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            drill = rollback_drill.Drill(workspace, "auto", ROOT)
            home = workspace / "scenario-installer" / "home"
            home.mkdir(parents=True)
            with patch.dict(os.environ, {"ORCA_SESSION_ID": "fixture", "BASH_ENV": "fixture"}):
                child = drill.base_env(home)
                self.assertEqual(child["HOME"], home.as_posix())
                self.assertFalse(any(name.startswith("ORCA_") for name in child))
                self.assertNotIn("BASH_ENV", child)
                self.assertEqual(os.environ["ORCA_SESSION_ID"], "fixture")
                self.assertEqual(drill.base_env()["ORCA_SESSION_ID"], "fixture")
                with self.assertRaisesRegex(rollback_drill.DrillFailure, "synthetic HOME"):
                    drill.base_env(workspace / "unrelated")
                try:
                    (home / ".agents").symlink_to(workspace, target_is_directory=True)
                except OSError:
                    self.assertFalse((home / ".agents").exists())
                else:
                    with self.assertRaisesRegex(rollback_drill.DrillFailure, "redirected"):
                        drill.base_env(home)

    def test_drill_json_copy_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            env, sentinel, isolated_tmp = isolated_env(Path(tmp))
            env.update(ORCA_SESSION_ID="fixture", ORCA_TERMINAL_HANDLE="fixture", ORCA_CLI_COMMAND="fixture")
            completed = run_drill(["--mode", "copy", "--json"], env=env)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            report = json.loads(completed.stdout)
            self.assertTrue(report["ok"])
            self.assertTrue(Path(report["workspace"]).resolve().is_relative_to(isolated_tmp.resolve()))
            self.assertEqual(list(isolated_tmp.iterdir()), [])
            self.assertEqual(report["command"], "rollback-drill")
            self.assertEqual(report["mode"], "copy")
            self.assertEqual(report["effective_modes"]["skills_cli"], "copy")
            self.assertIn(report["effective_modes"]["installer"], ("copy", "symlink"))
            self.assertFalse(report["kept"])
            self.assertFalse(Path(report["workspace"]).exists())
            self.assertEqual(report["summary"]["failed"], 0)
            self.assertEqual(report["summary"]["total"], len(EXPECTED_STEPS))
            self.assertEqual([step["name"] for step in report["steps"]], EXPECTED_STEPS)
            self.assertTrue(all(step["ok"] for step in report["steps"]))
            self.assertEqual([item.name for item in sentinel.iterdir()], ["keep.txt"])
            self.assertEqual((sentinel / "keep.txt").read_text(encoding="utf-8"), "do not touch\n")

    def test_drill_human_output_auto_mode(self):
        completed = run_drill(["--mode", "auto"])
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("ROLLBACK DRILL RESULT: PASS", completed.stdout)
        self.assertIn(f"summary: {len(EXPECTED_STEPS)}/{len(EXPECTED_STEPS)} steps passed", completed.stdout)
        self.assertIn("workspace: cleaned", completed.stdout)
        self.assertTrue(
            '"effective_mode": "copy"' in completed.stdout
            or '"effective_mode": "symlink"' in completed.stdout,
            completed.stdout,
        )

    def test_invalid_arguments_exit_two(self):
        completed = run_drill(["--mode", "bogus"])
        self.assertEqual(completed.returncode, 2)
        self.assertIn("invalid choice", completed.stderr)

    def test_missing_source_fails_closed_in_isolated_temp(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            env, sentinel, isolated_tmp = isolated_env(base)
            empty_source = base / "empty-source"
            empty_source.mkdir()
            completed = run_drill(["--source", str(empty_source), "--json"], env=env)
            self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
            report = json.loads(completed.stdout)
            self.assertFalse(report["ok"])
            self.assertIn("source_missing", report["error"])
            self.assertEqual(report["summary"]["failed"], 1)
            self.assertEqual(report["steps"][0]["name"], "install.preview_zero_write")
            self.assertFalse(report["steps"][0]["ok"])
            self.assertFalse(Path(report["workspace"]).exists())
            self.assertEqual(list(isolated_tmp.iterdir()), [])
            self.assertEqual([item.name for item in sentinel.iterdir()], ["keep.txt"])
            self.assertEqual((sentinel / "keep.txt").read_text(encoding="utf-8"), "do not touch\n")

    def test_keep_preserves_workspace_for_inspection(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            env, sentinel, isolated_tmp = isolated_env(base)
            empty_source = base / "empty-source"
            empty_source.mkdir()
            completed = run_drill(["--source", str(empty_source), "--json", "--keep"], env=env)
            self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
            report = json.loads(completed.stdout)
            self.assertTrue(report["kept"])
            workspace = Path(report["workspace"])
            self.assertTrue(workspace.is_dir())
            self.assertTrue(workspace.resolve().is_relative_to(isolated_tmp.resolve()))
            self.assertEqual([item.name for item in sentinel.iterdir()], ["keep.txt"])
            rollback_drill.remove_path(workspace)
            self.assertFalse(workspace.exists())


if __name__ == "__main__":
    unittest.main()
