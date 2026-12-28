#!/usr/bin/env python3
"""Run a synthetic install, uninstall, failure-recovery, and rollback drill.

The drill only writes inside a fresh OS temporary workspace with a synthetic
HOME, synthetic device root, and synthetic downstream project. It reuses the
existing repository tooling instead of reimplementing installation logic:

- scripts/install.sh for synthetic-HOME install/uninstall previews and strict
  conflict preflight;
- scripts/skills_cli.py for device preview, apply, status, fault injection, and
  resume;
- scripts/skill_profiles.py for exact installed-copy fingerprint checks;
- scripts/skill_contracts.py for downstream contract alignment checks.

A passing drill proves the synthetic mechanics and rollback snapshots only. It
does not prove that a real client loads the skills at runtime.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
REQUIRED_SKILLS = (
    "session-coordinator",
    "engineering-controls-auditor",
    "quality-assurance-coordinator",
    "skill-evaluator",
)
DRILL_SKILL = "workplace-writer"
MARKER_NAME = ".personal-skills-install-source"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class DrillFailure(RuntimeError):
    """Raised when a drill step observes an unexpected result."""


def configure_standard_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="strict")
            except (AttributeError, OSError, ValueError):
                pass


def clip(text: str, limit: int = 600) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[:limit] + "...(truncated)"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise DrillFailure(message)


def is_link(path: Path) -> bool:
    return path.is_symlink() or (
        hasattr(path, "is_junction") and path.is_junction()
    ) or (
        hasattr(os.path, "isjunction") and os.path.isjunction(path)
    )


def remove_link(path: Path) -> None:
    if hasattr(os.path, "isjunction") and os.path.isjunction(path):
        os.rmdir(str(path))
        return
    try:
        os.unlink(str(path))
    except OSError:
        os.rmdir(str(path))


def remove_path(path: Path) -> None:
    if not path.exists() and not is_link(path):
        return
    if is_link(path):
        remove_link(path)
        return
    if path.is_dir():
        for child in sorted(path.iterdir(), key=lambda item: item.name):
            remove_path(child)
        path.rmdir()
        return
    path.unlink()


def snapshot_tree(root: Path) -> dict[str, dict[str, object]] | None:
    root = Path(root)
    if not root.exists() and not is_link(root):
        return None
    entries: dict[str, dict[str, object]] = {}

    def visit(path: Path, rel: str) -> None:
        if is_link(path):
            entries[rel] = {
                "kind": "link",
                "target": os.readlink(str(path)),
                "dir": path.is_dir(),
            }
            return
        if path.is_dir():
            entries[rel] = {"kind": "dir"}
            for child in sorted(path.iterdir(), key=lambda item: item.name):
                child_rel = child.name if not rel else f"{rel}/{child.name}"
                visit(child, child_rel)
            return
        if path.is_file():
            data = path.read_bytes()
            entries[rel] = {
                "kind": "file",
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "data": data,
            }
            return
        entries[rel] = {"kind": "other"}

    visit(root, "")
    return entries


def snapshot_digest(snapshot: dict[str, dict[str, object]] | None) -> str | None:
    if snapshot is None:
        return None
    digest = hashlib.sha256()
    for rel in sorted(snapshot):
        entry = snapshot[rel]
        kind = entry["kind"]
        if kind == "file":
            line = f"file\t{rel}\t{entry['sha256']}\n"
        elif kind == "link":
            line = f"link\t{rel}\t{entry['target']}\t{entry['dir']}\n"
        else:
            line = f"{kind}\t{rel}\n"
        digest.update(line.encode("utf-8"))
    return digest.hexdigest()


def snapshots_equal(
    left: dict[str, dict[str, object]] | None,
    right: dict[str, dict[str, object]] | None,
) -> bool:
    if left is None or right is None:
        return left is None and right is None
    if set(left) != set(right):
        return False
    for rel in left:
        a = left[rel]
        b = right[rel]
        if a["kind"] != b["kind"]:
            return False
        if a["kind"] == "file":
            if a["sha256"] != b["sha256"] or a["size"] != b["size"]:
                return False
        elif a["kind"] == "link":
            if a["target"] != b["target"] or a["dir"] != b["dir"]:
                return False
    return True


def restore_tree(root: Path, snapshot: dict[str, dict[str, object]] | None) -> None:
    root = Path(root)
    if snapshot is None:
        remove_path(root)
        return
    if is_link(root):
        remove_link(root)
    root.mkdir(parents=True, exist_ok=True)

    def clean(path: Path, rel: str) -> None:
        if is_link(path) or not path.is_dir():
            return
        for child in sorted(path.iterdir(), key=lambda item: item.name):
            child_rel = child.name if not rel else f"{rel}/{child.name}"
            if child_rel not in snapshot:
                remove_path(child)
            else:
                clean(child, child_rel)

    clean(root, "")
    for rel in sorted(key for key in snapshot if key):
        entry = snapshot[rel]
        path = root / rel
        kind = entry["kind"]
        if kind == "dir":
            if is_link(path) or (path.exists() and not path.is_dir()):
                remove_path(path)
            path.mkdir(parents=True, exist_ok=True)
        elif kind == "file":
            if is_link(path) or path.is_dir():
                remove_path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(entry["data"])
        elif kind == "link":
            if path.exists() or is_link(path):
                remove_path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(str(entry["target"]), str(path), target_is_directory=bool(entry["dir"]))
        else:
            raise DrillFailure(f"cannot restore unsupported entry kind at {rel}")


def find_bash() -> str:
    if os.name != "nt":
        executable = shutil.which("bash")
        if executable:
            return executable
    else:
        candidates: list[Path] = []
        git_exe = shutil.which("git")
        if git_exe:
            git_root = Path(git_exe).resolve().parent.parent
            candidates.extend([git_root / "bin" / "bash.exe", git_root / "usr" / "bin" / "bash.exe"])
        candidates.extend([
            Path(r"C:\Program Files\Git\bin\bash.exe"),
            Path(r"C:\Program Files\Git\usr\bin\bash.exe"),
            Path(r"C:\Program Files (x86)\Git\bin\bash.exe"),
            Path(r"C:\Program Files (x86)\Git\usr\bin\bash.exe"),
        ])
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
        executable = shutil.which("bash")
        if executable:
            return executable
    raise DrillFailure("bash executable not found; install Git Bash or bash to run scripts/install.sh checks")


def skill_flags(skill_names) -> list[str]:
    flags: list[str] = []
    for name in skill_names:
        flags.extend(["--skill", name])
    return flags


def skill_source_rel(name: str) -> Path:
    matches = sorted((ROOT / "skills").glob(f"*/{name}/SKILL.md"))
    require(len(matches) == 1, f"cannot locate unique source skill: {name}")
    return matches[0].parent.relative_to(ROOT)


def make_synthetic_source(workspace: Path, label: str, skill_names: list[str]) -> Path:
    source = workspace / label / "source"
    (source / "scripts").mkdir(parents=True)
    shutil.copyfile(SCRIPTS / "skill-names.tsv", source / "scripts" / "skill-names.tsv")
    for name in skill_names:
        relative = skill_source_rel(name)
        destination = source / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(ROOT / relative, destination)
    return source


def bump_skill(source: Path, name: str, revision: int) -> None:
    matches = sorted((Path(source) / "skills").glob(f"*/{name}/SKILL.md"))
    require(len(matches) == 1, f"cannot locate synthetic skill source: {name}")
    file = matches[0]
    text = file.read_text(encoding="utf-8")
    marker = f"Synthetic rollback drill revision {revision}."
    require(marker not in text, f"revision marker already present: {revision}")
    file.write_text(text + f"\n\n{marker}\n", encoding="utf-8")


class Drill:
    def __init__(self, workspace: Path, mode: str, source: Path):
        self.workspace = Path(workspace)
        self.mode = mode
        self.source = Path(source).resolve()
        self.steps: list[dict[str, object]] = []
        self.effective_modes: dict[str, str] = {}
        self.catalog_versions: dict[str, str] = {}
        self.install_mode: str | None = None
        self.home = self.workspace / "home"
        self.tmp = self.workspace / "tmp"
        self.bash_exe: str | None = None

    def base_env(self, home: Path | None = None) -> dict[str, str]:
        env = os.environ.copy()
        target_home = self.home if home is None else Path(home)
        if home is not None:
            # Only the installer runs as a legacy shell. Never strip Orca
            # context for an arbitrary HOME or a redirected client directory.
            expected = self.workspace.resolve() / "scenario-installer" / "home"
            require(target_home.resolve() == expected, "installer requires the synthetic HOME")
            for path in (expected / ".agents", expected / ".agents" / "skills"):
                require(path.resolve() == path, "redirected synthetic installer directory")
            env = {key: value for key, value in env.items() if not key.startswith("ORCA_")}
            env.pop("BASH_ENV", None)
        env["HOME"] = target_home.as_posix()
        if os.name == "nt":
            env["USERPROFILE"] = str(target_home)
        self.tmp.mkdir(parents=True, exist_ok=True)
        env["TMPDIR"] = self.tmp.as_posix()
        env["TEMP"] = str(self.tmp)
        env["TMP"] = str(self.tmp)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def run_process(
        self,
        argv: list[object],
        *,
        expect: int | None = None,
        home: Path | None = None,
        label: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        command = [str(part) for part in argv]
        try:
            completed = subprocess.run(
                command,
                cwd=str(ROOT),
                env=self.base_env(home),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                creationflags=CREATE_NO_WINDOW,
                timeout=120,
            )
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            raise DrillFailure(f"command failed to run ({label or command[0]}): {exc}") from exc
        if expect is not None and completed.returncode != expect:
            raise DrillFailure(
                f"{label or command[0]} exited {completed.returncode}, expected {expect}; "
                f"stdout={clip(completed.stdout)} stderr={clip(completed.stderr)}"
            )
        return completed

    def run_python(
        self,
        script: str,
        args: list[object],
        *,
        expect: int | None = None,
    ) -> subprocess.CompletedProcess[str]:
        argv: list[object] = [sys.executable, "-I", "-B", SCRIPTS / script, *args]
        return self.run_process(argv, expect=expect, label=script)

    def run_json(self, script: str, args: list[object], *, expect: int | None = 0) -> tuple[dict[str, object], int]:
        completed = self.run_python(script, args, expect=None)
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise DrillFailure(
                f"{script} returned non-JSON output (rc={completed.returncode}): "
                f"stdout={clip(completed.stdout)} stderr={clip(completed.stderr)}"
            ) from exc
        require(isinstance(payload, dict), f"{script} did not return a JSON object")
        if expect is not None and completed.returncode != expect:
            detail = payload.get("error") or payload.get("state") or ""
            raise DrillFailure(
                f"{script} exited {completed.returncode}, expected {expect}; {detail}; "
                f"stderr={clip(completed.stderr)}"
            )
        return payload, completed.returncode

    def skills_cli(
        self,
        command: str,
        device: Path,
        source: Path,
        *extra: object,
        expect: int | None = 0,
    ) -> tuple[dict[str, object], int]:
        args: list[object] = [command, "--device", device, "--source", source, *extra, "--json"]
        return self.run_json("skills_cli.py", args, expect=expect)

    def profiles(self, *extra: object, expect: int | None = 0) -> tuple[dict[str, object], int]:
        return self.run_json("skill_profiles.py", list(extra), expect=expect)

    def contracts(self, *extra: object, expect: int | None = 0) -> tuple[dict[str, object], int]:
        return self.run_json("skill_contracts.py", list(extra), expect=expect)

    def bash_install(self, *args: object, home: Path) -> tuple[int, str, str]:
        if self.bash_exe is None:
            self.bash_exe = find_bash()
        script = (SCRIPTS / "install.sh").resolve().as_posix()
        completed = self.run_process([self.bash_exe, script, *args], home=home, label="install.sh")
        return completed.returncode, completed.stdout, completed.stderr

    def run_step(self, name: str, func) -> None:
        try:
            details = func() or {}
        except Exception as exc:
            self.steps.append({"name": name, "ok": False, "error": str(exc)})
            raise
        self.steps.append({"name": name, "ok": True, "details": details})

    def run_all(self) -> None:
        scenario_install_cycle(self)
        scenario_installer(self)
        scenario_fault_resume(self)
        scenario_rollback_old(self)


def scenario_install_cycle(drill: Drill) -> None:
    base = drill.workspace / "scenario-install"
    device = base / "device"
    flat = device / "clients" / "agents" / "skills"
    (flat / "local-notes").mkdir(parents=True)
    (flat / "local-notes" / "README.md").write_text("synthetic local note\n", encoding="utf-8")
    (flat / "keep.txt").write_text("keep\n", encoding="utf-8")
    project = base / "project"
    baseline_device = snapshot_tree(device)
    baseline_project = snapshot_tree(project)
    connect_args: list[object] = ["--client", "agents"]
    for name in REQUIRED_SKILLS:
        connect_args.extend(["--global", name])

    def preview() -> dict[str, object]:
        payload, rc = drill.skills_cli(
            "connect", device, drill.source, *connect_args, "--mode", drill.mode, expect=None
        )
        require(
            rc == 0 and payload["ok"] is True,
            f"connect preview failed: rc={rc} payload={clip(json.dumps(payload, ensure_ascii=False))}",
        )
        require(payload["preview"] is True and payload["state"] == "preview", "preview state mismatch")
        require(payload["changed"] is False and payload["operation_id"] is None, "preview reported changes")
        require(payload["conflicts"] == [] and payload["failures"] == [], "preview reported conflicts or failures")
        actions = payload["actions"]
        require(len(actions) == len(REQUIRED_SKILLS), "unexpected preview action count")
        require(
            all(action["action"] == "install" and action["writes"] is True for action in actions),
            "preview actions are not installs",
        )
        require(not (device / ".skills-cli").exists(), "preview created device state")
        require(snapshots_equal(snapshot_tree(device), baseline_device), "preview modified device tree")
        return {"actions": len(actions), "effective_mode": payload["effective_mode"]}

    drill.run_step("install.preview_zero_write", preview)

    def install() -> dict[str, object]:
        payload, rc = drill.skills_cli(
            "connect", device, drill.source, *connect_args, "--mode", drill.mode, "--apply", expect=None
        )
        require(
            rc == 0 and payload["ok"] is True,
            f"connect apply failed: rc={rc} payload={clip(json.dumps(payload, ensure_ascii=False))}",
        )
        require(payload["state"] == "ok" and payload["changed"] is True, "apply did not change state")
        require(payload["conflicts"] == [] and payload["failures"] == [], "apply reported conflicts or failures")
        require(bool(payload["operation_id"]), "apply did not record an operation")
        effective = str(payload["effective_mode"])
        require(effective in ("copy", "symlink"), f"unexpected effective mode: {effective}")
        installed_actions = [action for action in payload["actions"] if action["action"] == "install"]
        require(len(installed_actions) == len(REQUIRED_SKILLS), "unexpected install action count")
        require(
            all(action.get("applied") is True for action in installed_actions),
            "install actions were not all applied",
        )
        for name in REQUIRED_SKILLS:
            target = flat / name
            require(target.exists(), f"installed target missing: {name}")
            if effective == "symlink":
                require(is_link(target), f"{name} should be a symlink")
            else:
                require(target.is_dir() and not is_link(target), f"{name} should be a copy directory")
                require((target / MARKER_NAME).is_file(), f"{name} missing copy marker")
        require(
            (flat / "local-notes" / "README.md").read_text(encoding="utf-8") == "synthetic local note\n",
            "unrelated local note changed",
        )
        require((flat / "keep.txt").read_text(encoding="utf-8") == "keep\n", "unrelated local file changed")
        drill.install_mode = effective
        drill.effective_modes["skills_cli"] = effective
        return {"effective_mode": effective, "actions": len(installed_actions), "operation_id": payload["operation_id"]}

    drill.run_step("install.apply", install)

    def verify_installed() -> dict[str, object]:
        status, rc = drill.skills_cli("status", device, drill.source, expect=None)
        require(
            rc == 0 and status["ok"] is True,
            f"status failed: rc={rc} payload={clip(json.dumps(status, ensure_ascii=False))}",
        )
        require(status["connected"] is True and status["state"] == "ok", "status is not ok")
        require(status["conflicts"] == [] and status["failures"] == [], "status reported conflicts or failures")
        require(status["mode"] == drill.install_mode, "status mode differs from installed mode")
        rows = {row["name"]: row for row in status["skills"]}
        require(set(rows) == set(REQUIRED_SKILLS), f"unexpected status skills: {sorted(rows)}")
        catalog, rc = drill.profiles(*skill_flags(REQUIRED_SKILLS), expect=None)
        require(rc == 0, f"profile catalog lookup failed: rc={rc}")
        expected = {row["name"]: row["version"] for row in catalog["skills"]}
        require(set(expected) == set(REQUIRED_SKILLS), "catalog selection mismatch")
        drill.catalog_versions = expected
        for name in REQUIRED_SKILLS:
            row = rows[name]
            rel = f"clients/agents/skills/{name}"
            require(row["state"] == "in_sync", f"{name} status is {row['state']}")
            require(row["source_version"] == expected[name], f"{name} source version mismatch")
            require(row["installed_versions"].get(rel) == expected[name], f"{name} installed version mismatch")
            targets = [item for item in row["targets"] if item["target"] == rel]
            require(len(targets) == 1 and targets[0]["state"] == "in_sync", f"{name} target is not in_sync")
        installed, rc = drill.profiles(
            *skill_flags(REQUIRED_SKILLS), "--installed", flat, "--exact", expect=None
        )
        require(
            rc == 0 and installed["exact"] is True and installed["count"] == len(REQUIRED_SKILLS),
            f"profile exact check failed: rc={rc} payload={clip(json.dumps(installed, ensure_ascii=False))}",
        )
        require(
            {row["name"]: row["version"] for row in installed["skills"]} == expected,
            "installed profile versions differ from catalog",
        )
        return {"skills": len(rows), "versions_match": True, "mode": drill.install_mode}

    drill.run_step("verify.installed_copy_and_contract_fingerprint", verify_installed)

    def contract_alignment() -> dict[str, object]:
        pins = dict(drill.catalog_versions)
        require(len(pins) == len(REQUIRED_SKILLS), "catalog versions unavailable")
        (project / ".harness").mkdir(parents=True, exist_ok=True)
        (project / "scripts").mkdir(parents=True, exist_ok=True)
        contract_path = project / ".harness" / "skills.json"
        contract_path.write_text(
            json.dumps(
                {"schema": 1, "skills": pins, "guide": "AGENTS.md", "check": "scripts/gate.py"},
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        (project / "AGENTS.md").write_text(
            "# Synthetic downstream project\n\nContract: `.harness/skills.json`\n", encoding="utf-8"
        )
        (project / "scripts" / "gate.py").write_text("# synthetic check entry\n", encoding="utf-8")
        aligned, rc = drill.contracts("impact", project, expect=None)
        require(
            rc == 0 and aligned["projects"][0]["status"] == "aligned",
            f"synthetic project not aligned: rc={rc} payload={clip(json.dumps(aligned, ensure_ascii=False))}",
        )
        project_snapshot = snapshot_tree(project)
        name = REQUIRED_SKILLS[0]
        original = pins[name]
        tampered = dict(pins)
        tampered[name] = original[:-1] + ("0" if original[-1] != "0" else "1")
        contract_path.write_text(
            json.dumps(
                {"schema": 1, "skills": tampered, "guide": "AGENTS.md", "check": "scripts/gate.py"},
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        changed, rc = drill.contracts("impact", project, expect=None)
        require(
            rc == 1 and changed["projects"][0]["status"] == "changed",
            f"tampered pin was not flagged: rc={rc} payload={clip(json.dumps(changed, ensure_ascii=False))}",
        )
        require(changed["projects"][0].get("update") == [name], f"unexpected changed skills: {changed['projects'][0]}")
        restore_tree(project, project_snapshot)
        require(snapshots_equal(snapshot_tree(project), project_snapshot), "project rollback was not exact")
        aligned_again, rc = drill.contracts("impact", project, expect=None)
        require(
            rc == 0 and aligned_again["projects"][0]["status"] == "aligned",
            f"restored project not aligned: rc={rc}",
        )
        return {"aligned": True, "tamper_blocked": True, "tampered_skill": name}

    drill.run_step("verify.contract_alignment_and_tamper_gate", contract_alignment)

    def repeat_install() -> dict[str, object]:
        before = snapshot_tree(device)
        payload, rc = drill.skills_cli(
            "connect", device, drill.source, *connect_args, "--mode", drill.install_mode, "--apply", expect=None
        )
        require(
            rc == 0 and payload["ok"] is True,
            f"repeat connect failed: rc={rc} payload={clip(json.dumps(payload, ensure_ascii=False))}",
        )
        require(payload["changed"] is False and payload["operation_id"] is None, "repeat connect changed state")
        require(payload["conflicts"] == [] and payload["failures"] == [], "repeat connect reported issues")
        actions = payload["actions"]
        require(len(actions) == len(REQUIRED_SKILLS), "unexpected repeat action count")
        require(
            all(action["action"] == "noop" and action["writes"] is False for action in actions),
            "repeat connect actions are not noop",
        )
        require(snapshots_equal(snapshot_tree(device), before), "repeat connect modified device bytes")
        return {"changed": False, "device_bytes_identical": True}

    drill.run_step("install.idempotent_repeat", repeat_install)

    def uninstall() -> dict[str, object]:
        payload, rc = drill.skills_cli(
            "connect", device, drill.source, "--client", "agents", "--mode", drill.install_mode, "--apply", expect=None
        )
        require(
            rc == 0 and payload["ok"] is True,
            f"uninstall connect failed: rc={rc} payload={clip(json.dumps(payload, ensure_ascii=False))}",
        )
        require(
            payload["changed"] is True and payload["conflicts"] == [] and payload["failures"] == [],
            "uninstall did not cleanly change state",
        )
        removes = [action for action in payload["actions"] if action["action"] == "remove"]
        require(len(removes) == len(REQUIRED_SKILLS), "unexpected uninstall action count")
        require(all(action.get("applied") is True for action in removes), "uninstall actions were not all applied")
        for name in REQUIRED_SKILLS:
            target = flat / name
            require(not target.exists() and not is_link(target), f"uninstall left {name}")
        require((flat / "local-notes" / "README.md").is_file(), "uninstall removed unrelated directory")
        require((flat / "keep.txt").is_file(), "uninstall removed unrelated file")
        status, rc = drill.skills_cli("status", device, drill.source, expect=None)
        require(
            rc == 0 and status["ok"] is True and status["state"] == "ok",
            f"post-uninstall status failed: rc={rc} payload={clip(json.dumps(status, ensure_ascii=False))}",
        )
        require(status["skills"] == [], f"post-uninstall status still lists skills: {status['skills']}")
        return {"removed": len(removes), "unrelated_preserved": True}

    drill.run_step("uninstall.cleanup", uninstall)

    def rollback() -> dict[str, object]:
        require(not (flat / REQUIRED_SKILLS[0]).exists(), "precondition failed: installed skill still present")
        restore_tree(device, baseline_device)
        require(snapshots_equal(snapshot_tree(device), baseline_device), "rollback did not restore device baseline")
        require(not (device / ".skills-cli").exists(), "rollback left device state directory")
        for name in REQUIRED_SKILLS:
            require(not (flat / name).exists() and not is_link(flat / name), f"rollback left {name}")
        restore_tree(project, baseline_project)
        require(snapshots_equal(snapshot_tree(project), baseline_project), "rollback did not remove synthetic project")
        return {"restored": "absent_baseline", "device_digest": snapshot_digest(baseline_device)}

    drill.run_step("rollback.absent_baseline", rollback)


def scenario_installer(drill: Drill) -> None:
    base = drill.workspace / "scenario-installer"
    home = base / "home"
    flat = home / ".agents" / "skills"
    (flat / "local-notes").mkdir(parents=True)
    (flat / "local-notes" / "README.md").write_text("synthetic local note\n", encoding="utf-8")
    baseline_home = snapshot_tree(home)
    skills = list(REQUIRED_SKILLS)
    conflict = flat / skills[0]
    conflict.mkdir(parents=True)
    (conflict / "SKILL.md").write_text("unmanaged conflicting content\n", encoding="utf-8")
    conflict_snapshot = snapshot_tree(conflict)

    def strict_conflict() -> dict[str, object]:
        rc, out, err = drill.bash_install("--strict", "--mode", "copy", "--target", "agents", *skills, home=home)
        require(rc == 1, f"strict preflight exited {rc}, expected 1; out={clip(out)} err={clip(err)}")
        require("[preserve]" in err, "strict preflight did not report the conflict")
        require("[strict] Preflight failed" in err, "strict preflight did not report failure")
        require(snapshots_equal(snapshot_tree(conflict), conflict_snapshot), "strict preflight modified conflict dir")
        require(not (flat / skills[1]).exists(), "strict preflight partially installed")
        remove_path(conflict)
        return {"exit_code": rc, "partial_writes": False}

    drill.run_step("installer.strict_conflict_preflight", strict_conflict)

    def preview() -> dict[str, object]:
        before = snapshot_tree(home)
        rc, out, err = drill.bash_install("--dry-run", "--mode", "copy", "--target", "agents", *skills, home=home)
        require(rc == 0, f"dry-run exited {rc}: out={clip(out)} err={clip(err)}")
        require(out.count("[dry-run] Would copy") == len(skills), f"unexpected dry-run output: {clip(out)}")
        require(snapshots_equal(snapshot_tree(home), before), "dry-run modified synthetic home")
        return {"planned_copies": len(skills), "home_bytes_identical": True}

    drill.run_step("installer.preview_zero_write", preview)

    def install_auto() -> dict[str, object]:
        rc, out, err = drill.bash_install("--mode", "auto", "--target", "agents", *skills, home=home)
        require(rc == 0, f"auto install exited {rc}: out={clip(out)} err={clip(err)}")
        linked = [is_link(flat / name) for name in skills]
        if all(linked):
            effective = "symlink"
            require(out.count("Linked ") == len(skills), "symlink install output missing Linked lines")
        else:
            require(not any(linked), "mixed symlink and copy install results")
            effective = "copy"
            require("[fallback]" in err, "copy fallback did not explain symlink unavailability")
            require(out.count("Copied ") == len(skills), "copy install output missing Copied lines")
            for name in skills:
                require((flat / name / MARKER_NAME).is_file(), f"{name} missing copy marker")
        drill.effective_modes["installer"] = effective
        return {"effective_mode": effective, "skills": len(skills)}

    drill.run_step("installer.install_auto", install_auto)

    def verify_installer() -> dict[str, object]:
        catalog = drill.catalog_versions
        require(len(catalog) == len(skills), "catalog versions unavailable")
        installed, rc = drill.profiles(
            *skill_flags(skills), "--installed", flat, "--exact", expect=None
        )
        require(
            rc == 0 and installed["exact"] is True and installed["count"] == len(skills),
            f"installer profile exact check failed: rc={rc} payload={clip(json.dumps(installed, ensure_ascii=False))}",
        )
        require(
            {row["name"]: row["version"] for row in installed["skills"]} == catalog,
            "installer versions differ from catalog",
        )
        return {"count": installed["count"], "versions_match": True}

    drill.run_step("installer.verify_exact_versions", verify_installer)

    def repeat_installer() -> dict[str, object]:
        effective = drill.effective_modes["installer"]
        before = snapshot_tree(home)
        rc, out, err = drill.bash_install("--mode", effective, "--target", "agents", *skills, home=home)
        require(rc == 0, f"repeat install exited {rc}: out={clip(out)} err={clip(err)}")
        expected_marker = "[skip] already linked" if effective == "symlink" else "[skip] already copied"
        require(out.count(expected_marker) == len(skills), f"unexpected repeat install output: {clip(out)}")
        require(snapshots_equal(snapshot_tree(home), before), "repeat install modified synthetic home")
        return {"effective_mode": effective, "skipped": len(skills), "home_bytes_identical": True}

    drill.run_step("installer.idempotent_repeat", repeat_installer)

    def uninstall_installer() -> dict[str, object]:
        rc, out, err = drill.bash_install("--uninstall", "--target", "agents", *skills, home=home)
        require(rc == 0, f"uninstall exited {rc}: out={clip(out)} err={clip(err)}")
        for name in skills:
            target = flat / name
            require(not target.exists() and not is_link(target), f"installer uninstall left {name}")
        require((flat / "local-notes" / "README.md").is_file(), "installer uninstall removed unrelated entry")
        missing = drill.run_python(
            "skill_profiles.py", [*skill_flags(skills), "--installed", flat, "--exact"], expect=None
        )
        require(
            missing.returncode == 2 and "missing" in missing.stderr,
            f"post-uninstall verification should reject missing skills: rc={missing.returncode} "
            f"stderr={clip(missing.stderr)}",
        )
        rc, out, err = drill.bash_install("--mode", "copy", "--target", "agents", *skills, home=home)
        require(rc == 0, f"reinstall before rollback exited {rc}: out={clip(out)} err={clip(err)}")
        for name in skills:
            require((flat / name / MARKER_NAME).is_file(), f"reinstall missing marker for {name}")
        return {"removed": len(skills), "unrelated_preserved": True, "verification_rejected_missing": True}

    drill.run_step("installer.uninstall_cleanup", uninstall_installer)

    def rollback_installer() -> dict[str, object]:
        restore_tree(home, baseline_home)
        require(snapshots_equal(snapshot_tree(home), baseline_home), "installer rollback did not restore baseline home")
        for name in skills:
            require(not (flat / name).exists() and not is_link(flat / name), f"rollback left {name}")
        return {"restored": "absent_baseline", "home_digest": snapshot_digest(baseline_home)}

    drill.run_step("installer.rollback_absent_baseline", rollback_installer)


def scenario_fault_resume(drill: Drill) -> None:
    base = drill.workspace / "scenario-fault"
    source = make_synthetic_source(drill.workspace, "scenario-fault", [DRILL_SKILL])
    device = base / "device"
    flat = device / "clients" / "agents" / "skills"
    flat.mkdir(parents=True)
    rel = f"clients/agents/skills/{DRILL_SKILL}"
    target = device / rel
    connect = ("--client", "agents", "--global", DRILL_SKILL, "--mode", "copy")
    state: dict[str, object] = {}

    def install_v1() -> dict[str, object]:
        payload, rc = drill.skills_cli("connect", device, source, *connect, "--apply", expect=None)
        require(
            rc == 0 and payload["ok"] is True and payload["effective_mode"] == "copy",
            f"v1 install failed: rc={rc} payload={clip(json.dumps(payload, ensure_ascii=False))}",
        )
        status, rc = drill.skills_cli("status", device, source, expect=None)
        require(rc == 0 and status["ok"] is True, f"v1 status failed: rc={rc}")
        rows = {row["name"]: row for row in status["skills"]}
        require(set(rows) == {DRILL_SKILL}, f"unexpected synthetic skills: {sorted(rows)}")
        row = rows[DRILL_SKILL]
        require(
            row["state"] == "in_sync" and row["installed_versions"].get(rel) == row["source_version"],
            "v1 is not in_sync",
        )
        state["v1"] = row["source_version"]
        state["v1_snapshot"] = snapshot_tree(target)
        return {"source_version": row["source_version"], "installed_version": row["installed_versions"][rel]}

    drill.run_step("fault.install_v1", install_v1)

    def interrupted() -> dict[str, object]:
        bump_skill(source, DRILL_SKILL, 2)
        failed, rc = drill.skills_cli("sync", device, source, "--apply", "--fault", "interrupted", expect=None)
        require(rc == 1 and failed["ok"] is False, f"interrupted sync should fail: rc={rc}")
        failures = failed["failures"]
        require(len(failures) == 1, f"expected one failure: {failures}")
        failure = failures[0]
        require(
            failure["reason"] == "interrupted" and failure["last_success_version"] == state["v1"],
            f"unexpected failure: {failure}",
        )
        require(failure["target"] == rel and failure["skill"] == DRILL_SKILL, "failure target mismatch")
        require(
            snapshots_equal(snapshot_tree(target), state["v1_snapshot"]),
            "failed update modified the installed copy",
        )
        staging = device / ".skills-cli" / "staging"
        require(not staging.exists() or not any(staging.iterdir()), "staging leftovers after interrupted failure")
        status, rc = drill.skills_cli("status", device, source, expect=None)
        require(rc == 0 and status["ok"] is True, f"status after interrupted failure failed: rc={rc}")
        row = status["skills"][0]
        require(row["state"] == "update_available", f"expected update_available, got {row['state']}")
        require(row["installed_versions"].get(rel) == state["v1"], "installed version changed after failure")
        next_version = row["source_version"]
        require(next_version != state["v1"], "source version did not change after mutation")
        state["v2"] = next_version
        state["failed_op"] = failed["operation_id"]
        return {
            "failure": failure["reason"],
            "preserved_version": state["v1"],
            "next_version": next_version,
            "operation_id": failed["operation_id"],
        }

    drill.run_step("fault.interrupted_update", interrupted)

    def resume_interrupted() -> dict[str, object]:
        resumed, rc = drill.skills_cli("sync", device, source, "--apply", "--resume", expect=None)
        require(
            rc == 0 and resumed["ok"] is True and resumed["changed"] is True,
            f"resume failed: rc={rc} payload={clip(json.dumps(resumed, ensure_ascii=False))}",
        )
        require(resumed["failures"] == [] and resumed["conflicts"] == [], "resume reported failures or conflicts")
        require(resumed["operation_id"] == state["failed_op"], "resume did not continue the failed operation id")
        status, rc = drill.skills_cli("status", device, source, expect=None)
        require(rc == 0 and status["ok"] is True, f"status after resume failed: rc={rc}")
        row = status["skills"][0]
        require(
            row["state"] == "in_sync"
            and row["installed_versions"].get(rel) == state["v2"]
            and row["source_version"] == state["v2"],
            "resume did not reach in_sync",
        )
        state["v2_snapshot"] = snapshot_tree(target)
        require(
            not snapshots_equal(state["v2_snapshot"], state["v1_snapshot"]),
            "resumed copy matches the v1 snapshot",
        )
        return {"operation_id": resumed["operation_id"], "installed_version": state["v2"]}

    drill.run_step("fault.resume_interrupted", resume_interrupted)

    def fingerprint() -> dict[str, object]:
        bump_skill(source, DRILL_SKILL, 3)
        failed, rc = drill.skills_cli("sync", device, source, "--apply", "--fault", "fingerprint", expect=None)
        require(rc == 1 and failed["ok"] is False, f"fingerprint sync should fail: rc={rc}")
        failures = failed["failures"]
        require(len(failures) == 1, f"expected one failure: {failures}")
        failure = failures[0]
        require(failure["reason"] == "fingerprint_error", f"unexpected failure: {failure}")
        require(failure["last_success_version"] == state["v2"], f"unexpected last_success_version: {failure}")
        require(
            snapshots_equal(snapshot_tree(target), state["v2_snapshot"]),
            "fingerprint failure modified the installed copy",
        )
        staging = device / ".skills-cli" / "staging"
        require(not staging.exists() or not any(staging.iterdir()), "staging leftovers after fingerprint failure")
        status, rc = drill.skills_cli("status", device, source, expect=None)
        require(rc == 0 and status["ok"] is True, f"status after fingerprint failure failed: rc={rc}")
        row = status["skills"][0]
        require(row["state"] == "update_available", f"expected update_available, got {row['state']}")
        require(row["installed_versions"].get(rel) == state["v2"], "installed version changed after fingerprint failure")
        next_version = row["source_version"]
        require(next_version not in (state["v1"], state["v2"]), "source version did not change for fingerprint step")
        state["v3"] = next_version
        state["failed_op2"] = failed["operation_id"]
        return {
            "failure": failure["reason"],
            "preserved_version": state["v2"],
            "next_version": next_version,
            "operation_id": failed["operation_id"],
        }

    drill.run_step("fault.fingerprint_mismatch", fingerprint)

    def resume_fingerprint() -> dict[str, object]:
        resumed, rc = drill.skills_cli("sync", device, source, "--apply", "--resume", expect=None)
        require(
            rc == 0 and resumed["ok"] is True and resumed["failures"] == [] and resumed["conflicts"] == [],
            f"second resume failed: rc={rc} payload={clip(json.dumps(resumed, ensure_ascii=False))}",
        )
        require(resumed["operation_id"] == state["failed_op2"], "second resume did not continue the failed operation id")
        status, rc = drill.skills_cli("status", device, source, expect=None)
        require(rc == 0 and status["ok"] is True, f"status after second resume failed: rc={rc}")
        row = status["skills"][0]
        require(
            row["state"] == "in_sync" and row["installed_versions"].get(rel) == state["v3"],
            "second resume did not reach in_sync",
        )
        return {"operation_id": resumed["operation_id"], "installed_version": state["v3"]}

    drill.run_step("fault.resume_fingerprint", resume_fingerprint)


def scenario_rollback_old(drill: Drill) -> None:
    base = drill.workspace / "scenario-rollback-old"
    source = make_synthetic_source(drill.workspace, "scenario-rollback-old", [DRILL_SKILL])
    device = base / "device"
    (device / "clients" / "agents" / "skills").mkdir(parents=True)
    rel = f"clients/agents/skills/{DRILL_SKILL}"
    target = device / rel
    connect = ("--client", "agents", "--global", DRILL_SKILL, "--mode", "copy")
    state: dict[str, object] = {}

    def install_v1() -> dict[str, object]:
        payload, rc = drill.skills_cli("connect", device, source, *connect, "--apply", expect=None)
        require(rc == 0 and payload["ok"] is True, f"v1 install failed: rc={rc}")
        status, rc = drill.skills_cli("status", device, source, expect=None)
        require(rc == 0 and status["ok"] is True, f"v1 status failed: rc={rc}")
        row = status["skills"][0]
        require(row["state"] == "in_sync", "v1 is not in_sync")
        state["v1"] = row["source_version"]
        state["old_device"] = snapshot_tree(device)
        state["old_target"] = snapshot_tree(target)
        return {"installed_version": state["v1"]}

    drill.run_step("rollback_old.install_v1", install_v1)

    def upgrade_v2() -> dict[str, object]:
        bump_skill(source, DRILL_SKILL, 2)
        payload, rc = drill.skills_cli("sync", device, source, "--apply", expect=None)
        require(
            rc == 0 and payload["ok"] is True and payload["changed"] is True,
            f"upgrade failed: rc={rc} payload={clip(json.dumps(payload, ensure_ascii=False))}",
        )
        status, rc = drill.skills_cli("status", device, source, expect=None)
        require(rc == 0 and status["ok"] is True, f"v2 status failed: rc={rc}")
        row = status["skills"][0]
        require(
            row["state"] == "in_sync" and row["installed_versions"].get(rel) == row["source_version"],
            "upgrade did not reach in_sync",
        )
        v2 = row["source_version"]
        require(v2 != state["v1"], "upgrade did not change version")
        state["v2"] = v2
        require(
            not snapshots_equal(snapshot_tree(target), state["old_target"]),
            "upgraded copy matches the old snapshot",
        )
        return {"from_version": state["v1"], "to_version": v2}

    drill.run_step("rollback_old.upgrade_v2", upgrade_v2)

    def rollback_to_old() -> dict[str, object]:
        restore_tree(device, state["old_device"])
        require(
            snapshots_equal(snapshot_tree(device), state["old_device"]),
            "rollback did not restore the old device snapshot",
        )
        require(
            snapshots_equal(snapshot_tree(target), state["old_target"]),
            "rollback did not restore the old skill copy",
        )
        status, rc = drill.skills_cli("status", device, source, expect=None)
        require(rc == 0 and status["ok"] is True, f"status after old-version rollback failed: rc={rc}")
        row = status["skills"][0]
        require(
            row["installed_versions"].get(rel) == state["v1"],
            f"rolled-back installed version is {row['installed_versions'].get(rel)}, expected {state['v1']}",
        )
        require(row["source_version"] == state["v2"], "source version changed unexpectedly")
        require(row["state"] == "update_available", f"expected update_available after rollback, got {row['state']}")
        return {
            "restored_version": state["v1"],
            "available_version": state["v2"],
            "state": row["state"],
        }

    drill.run_step("rollback_old.restore_v1", rollback_to_old)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rollback_drill.py",
        description=(
            "Run a synthetic install/uninstall/fault/rollback drill inside a fresh temporary "
            "workspace. Never writes to real user client directories."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "copy", "symlink"),
        default="auto",
        help="install mode passed to skills_cli (default: auto)",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=ROOT,
        help="authoritative skills repository (read-only; default: this repository)",
    )
    parser.add_argument("--json", action="store_true", help="print one machine-readable JSON report")
    parser.add_argument("--keep", action="store_true", help="keep the synthetic temporary workspace for inspection")
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_standard_streams()
    args = build_parser().parse_args(argv)
    workspace = Path(tempfile.mkdtemp(prefix="skills-rollback-drill-"))
    drill = Drill(workspace, args.mode, args.source)
    error: str | None = None
    try:
        drill.run_all()
    except Exception as exc:
        error = str(exc)
    report: dict[str, object] = {
        "schema": 1,
        "command": "rollback-drill",
        "ok": error is None,
        "mode": args.mode,
        "effective_modes": drill.effective_modes,
        "source": str(drill.source),
        "workspace": str(workspace),
        "kept": bool(args.keep),
        "steps": drill.steps,
        "summary": {
            "total": len(drill.steps),
            "passed": sum(1 for step in drill.steps if step["ok"]),
            "failed": sum(1 for step in drill.steps if not step["ok"]),
        },
    }
    if error is not None:
        report["error"] = error
    if not args.keep:
        try:
            remove_path(workspace)
        except OSError as exc:
            report["ok"] = False
            message = f"workspace cleanup failed: {exc}"
            report["error"] = f"{report['error']}; {message}" if report.get("error") else message
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"ROLLBACK DRILL RESULT: {'PASS' if report['ok'] else 'FAIL'}")
        print(
            f"mode={args.mode} effective={json.dumps(drill.effective_modes, sort_keys=True)} source={drill.source}"
        )
        for step in drill.steps:
            if step["ok"]:
                details = json.dumps(step.get("details", {}), ensure_ascii=False, sort_keys=True)
                print(f"step {step['name']}: ok {details}".rstrip())
            else:
                print(f"step {step['name']}: FAIL {step.get('error', '')}".rstrip())
        summary = report["summary"]
        print(f"summary: {summary['passed']}/{summary['total']} steps passed")
        if args.keep:
            print(f"workspace: kept ({workspace})")
        else:
            print(f"workspace: cleaned ({workspace})")
        if error is not None:
            print(f"error: {error}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
