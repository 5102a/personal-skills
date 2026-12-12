from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np


SKILL_DIR = Path(__file__).resolve().parents[1]
CLI = SKILL_DIR / "scripts" / "compare_ui.py"


def fixture() -> np.ndarray:
    image = np.full((96, 160, 3), 246, np.uint8)
    cv2.rectangle(image, (16, 16), (144, 80), (235, 238, 242), -1)
    cv2.rectangle(image, (16, 16), (144, 80), (54, 60, 68), 2, cv2.LINE_AA)
    cv2.putText(image, "UI", (32, 54), cv2.FONT_HERSHEY_SIMPLEX, .65, (24, 28, 34), 1, cv2.LINE_AA)
    return image


class PragmaticCliTests(unittest.TestCase):
    def run_cli(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(CLI), *arguments],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def make_images(self, root: Path) -> tuple[Path, Path]:
        reference, actual = root / "reference.png", root / "actual.png"
        image = fixture()
        cv2.imwrite(str(reference), image)
        cv2.imwrite(str(actual), image)
        return reference, actual

    def test_positional_defaults_to_atomic_and_writes_overview_and_component_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, actual = self.make_images(root)
            output = root / "result"
            completed = self.run_cli(str(reference), str(actual), "-o", str(output))
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(
                {path.name for path in output.iterdir()},
                {
                    "report.json", "report.md", "comparison.png", "comparison-components.png",
                    "alignment-overlay.png", "difference-only.png",
                },
            )
            report = json.loads((output / "report.json").read_text())
            self.assertEqual(report["execution"]["mode"], "atomic")
            self.assertEqual(report["report_variant"], "complete")
            self.assertEqual(report["capture"]["reference"]["renderer"]["kind"], "web")
            self.assertEqual(report["alignment"]["scale_consistency"]["executed"], False)
            self.assertEqual(report["extensions"]["fidelity_capture"]["status"], "pass")
            self.assertFalse(report["extensions"]["fidelity_capture"]["browser_recapture_recommended"])
            self.assertEqual(report["artifacts"]["comparison"], "comparison.png")
            self.assertEqual(report["artifacts"]["component_comparison"], "comparison-components.png")
            self.assertEqual(report["artifacts"]["alignment_overlay"], "alignment-overlay.png")
            self.assertEqual(report["artifacts"]["difference_only"], "difference-only.png")
            overview = cv2.imread(str(output / "comparison.png"))
            components = cv2.imread(str(output / "comparison-components.png"))
            self.assertIsNotNone(overview)
            self.assertIsNotNone(components)
            self.assertGreaterEqual(components.shape[1], overview.shape[1])

    def test_pair_and_hidden_legacy_flags_remain_compatible(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, actual = self.make_images(root)
            paired = self.run_cli(str(reference), str(actual), "--pair", "figma-web", "-o", str(root / "paired"))
            self.assertEqual(paired.returncode, 0, paired.stderr)
            paired_report = json.loads((root / "paired/report.json").read_text())
            self.assertEqual(paired_report["capture"]["reference"]["renderer"]["kind"], "figma")

            compatible = self.run_cli(
                "--atomic", "--reference", str(reference), "--actual", str(actual),
                "--reference-renderer", "web", "--actual-renderer", "web",
                "--output", str(root / "compatible"),
            )
            self.assertEqual(compatible.returncode, 0, compatible.stderr)
            self.assertTrue((root / "compatible/report.json").is_file())
            self.assertFalse((root / "compatible/atomic-report.json").exists())

    def test_figma_web_adapts_to_safe_translation_beyond_32_pixels(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference = np.full((160, 260, 3), 246, np.uint8)
            actual = reference.copy()
            cv2.rectangle(reference, (20, 35), (150, 105), (54, 60, 68), 3, cv2.LINE_AA)
            cv2.putText(reference, "UI", (52, 80), cv2.FONT_HERSHEY_SIMPLEX, .65, (24, 28, 34), 1, cv2.LINE_AA)
            cv2.rectangle(actual, (60, 35), (190, 105), (54, 60, 68), 3, cv2.LINE_AA)
            cv2.putText(actual, "UI", (92, 80), cv2.FONT_HERSHEY_SIMPLEX, .65, (24, 28, 34), 1, cv2.LINE_AA)
            reference_path, actual_path = root / "reference.png", root / "actual.png"
            cv2.imwrite(str(reference_path), reference)
            cv2.imwrite(str(actual_path), actual)
            output = root / "translated"
            completed = self.run_cli(
                str(reference_path), str(actual_path), "--pair", "figma-web", "-o", str(output),
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads((output / "report.json").read_text())
            self.assertEqual(abs(report["alignment"]["shift"]["x"]), 40)
            self.assertGreater(report["alignment"]["overlap_ratio"], .8)

    def test_responsive_actuals_add_a_separate_multi_viewport_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, actual = self.make_images(root)
            narrow = root / "actual-narrow.png"
            cv2.imwrite(str(narrow), cv2.resize(fixture(), (120, 96), interpolation=cv2.INTER_AREA))
            output = root / "responsive"
            completed = self.run_cli(
                str(reference), str(actual), "--pair", "figma-web",
                "--responsive-actual", str(narrow), "-o", str(output),
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            names = {path.name for path in output.iterdir()}
            self.assertTrue({
                "responsive-report.json", "responsive-report.md", "responsive-comparison.png",
            } <= names)
            report = json.loads((output / "report.json").read_text())
            self.assertEqual(report["extensions"]["responsive"]["status"], "complete")
            self.assertEqual(report["extensions"]["responsive"]["comparison_policy"]["absolute_position_across_viewports"], "not_compared")
            self.assertEqual(report["artifacts"]["responsive_report"], "responsive-report.json")
            responsive = json.loads((output / "responsive-report.json").read_text())
            self.assertEqual(len(responsive["screenshots"]), 2)

    def test_legacy_and_opt_in_artifacts_are_separate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, actual = self.make_images(root)
            legacy = self.run_cli(str(reference), str(actual), "--legacy", "-o", str(root / "legacy"))
            self.assertEqual(legacy.returncode, 0, legacy.stderr)
            self.assertEqual(json.loads((root / "legacy/report.json").read_text())["execution"]["mode"], "legacy")

            evidence = self.run_cli(
                str(reference), str(actual), "--legacy-evidence", "--debug-artifacts",
                "-o", str(root / "evidence"),
            )
            self.assertEqual(evidence.returncode, 0, evidence.stderr)
            names = {path.name for path in (root / "evidence").iterdir()}
            self.assertTrue({"report.json", "report.md", "comparison.png"} <= names)
            self.assertTrue({"legacy-report.json", "legacy-report.md", "legacy-heatmap.png", "legacy-defect-mask.png"} <= names)
            self.assertTrue({"aligned-reference.png", "aligned-actual.png", "side-by-side.png"} <= names)

    def test_input_conflicts_fail_closed_and_force_guards_all_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, actual = self.make_images(root)
            conflict = self.run_cli(
                str(reference), str(actual), "--reference", str(reference),
                "-o", str(root / "conflict"),
            )
            self.assertEqual(conflict.returncode, 2, conflict.stderr)
            report = json.loads((root / "conflict/report.json").read_text())
            self.assertEqual(report["report_variant"], "error")

            guarded_output = root / "guarded"
            advanced = self.run_cli(
                str(reference), str(actual), "--legacy-evidence", "--debug-artifacts",
                "-o", str(guarded_output),
            )
            self.assertEqual(advanced.returncode, 0, advanced.stderr)
            unknown = guarded_output / "user-note.txt"
            unknown.write_text("keep me")
            guarded = self.run_cli(str(reference), str(actual), "-o", str(guarded_output))
            self.assertNotEqual(guarded.returncode, 0)
            forced = self.run_cli(str(reference), str(actual), "-o", str(guarded_output), "--force")
            self.assertEqual(forced.returncode, 0, forced.stderr)
            known_after_force = {path.name for path in guarded_output.iterdir() if path.name in {
                "report.json", "report.md", "comparison.png", "comparison-components.png",
                "alignment-overlay.png", "difference-only.png",
                "legacy-report.json", "legacy-report.md", "legacy-heatmap.png", "legacy-defect-mask.png",
                "heatmap.png", "defect-mask.png", "side-by-side.png", "aligned-reference.png", "aligned-actual.png",
                "atomic-report.json", "atomic-report.md", "atomic-comparison.png",
            }}
            self.assertEqual(
                known_after_force,
                {
                    "report.json", "report.md", "comparison.png", "comparison-components.png",
                    "alignment-overlay.png", "difference-only.png",
                },
            )
            self.assertEqual(unknown.read_text(), "keep me")

            directory_collision = root / "directory-collision"
            directory_collision.mkdir()
            (directory_collision / "legacy-heatmap.png").mkdir()
            rejected = self.run_cli(str(reference), str(actual), "-o", str(directory_collision), "--force")
            self.assertNotEqual(rejected.returncode, 0)
            self.assertTrue((directory_collision / "legacy-heatmap.png").is_dir())

            symlink_collision = root / "symlink-collision"
            symlink_collision.mkdir()
            external_target = root / "external-report.json"
            external_target.write_text("do not change")
            symlink_path = symlink_collision / "report.json"
            try:
                symlink_path.symlink_to(external_target)
            except OSError as exc:
                if getattr(exc, "winerror", None) != 1314:
                    raise
                # Windows without SeCreateSymbolicLinkPrivilege: verify reparse-point
                # rejection via a real junction in the CLI subprocess and verify
                # ensure_output's symlink/broken-symlink guards directly.
                from unittest import mock

                scripts_str = str(CLI.parent)
                if scripts_str not in sys.path:
                    sys.path.insert(0, scripts_str)
                import compare_ui

                junction_target = root / "junction-target"
                junction_target.mkdir()
                (junction_target / "keep.txt").write_text("do not change")
                junction_collision = root / "junction-collision"
                junction_collision.mkdir()
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(junction_collision / "report.json"), str(junction_target)],
                    check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                junction_rejected = self.run_cli(str(reference), str(actual), "-o", str(junction_collision), "--force")
                self.assertNotEqual(junction_rejected.returncode, 0)
                self.assertEqual((junction_target / "keep.txt").read_text(), "do not change")

                symlink_path.write_text("placeholder")
                orig_is_symlink = Path.is_symlink

                def fake_is_symlink(path_obj: Path) -> bool:
                    return path_obj == symlink_path.resolve(strict=False) or orig_is_symlink(path_obj)

                with mock.patch.object(Path, "is_symlink", autospec=True, side_effect=fake_is_symlink):
                    with self.assertRaisesRegex(FileExistsError, "known_output_is_not_regular_file"):
                        compare_ui.ensure_output(symlink_collision, force=True)
                self.assertEqual(external_target.read_text(), "do not change")

                broken_collision = root / "broken-symlink-collision"
                broken_collision.mkdir()
                broken_path = (broken_collision / "report.json").resolve(strict=False)
                missing_target = root / "must-not-be-created.json"

                def fake_broken_symlink(path_obj: Path) -> bool:
                    return path_obj == broken_path or orig_is_symlink(path_obj)

                with mock.patch.object(Path, "is_symlink", autospec=True, side_effect=fake_broken_symlink):
                    with self.assertRaisesRegex(FileExistsError, "known_output_is_not_regular_file"):
                        compare_ui.ensure_output(broken_collision, force=True)
                self.assertFalse(missing_target.exists())
            else:
                symlink_rejected = self.run_cli(str(reference), str(actual), "-o", str(symlink_collision), "--force")
                self.assertNotEqual(symlink_rejected.returncode, 0)
                self.assertEqual(external_target.read_text(), "do not change")
                self.assertTrue(symlink_path.is_symlink())

                broken_collision = root / "broken-symlink-collision"
                broken_collision.mkdir()
                missing_target = root / "must-not-be-created.json"
                (broken_collision / "report.json").symlink_to(missing_target)
                broken_rejected = self.run_cli(str(reference), str(actual), "-o", str(broken_collision), "--force")
                self.assertNotEqual(broken_rejected.returncode, 0)
                self.assertFalse(missing_target.exists())
                self.assertTrue((broken_collision / "report.json").is_symlink())

    def test_legacy_rejects_atomic_renderer_flags_instead_of_ignoring_them(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, actual = self.make_images(root)
            completed = self.run_cli(
                str(reference), str(actual), "--legacy",
                "--reference-renderer", "web", "--actual-renderer", "web",
                "-o", str(root / "conflict"),
            )
            self.assertEqual(completed.returncode, 2, completed.stderr)
            report = json.loads((root / "conflict/report.json").read_text())
            self.assertEqual(report["report_variant"], "error")
            self.assertIn("legacy_mode_conflicts_with_atomic_options", report["execution"]["errors"][0]["message"])


if __name__ == "__main__":
    unittest.main()
