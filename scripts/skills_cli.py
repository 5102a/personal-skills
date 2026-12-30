#!/usr/bin/env python3
"""Project CLI for skill connection, synchronization and status (P0 slice).

Commands:
  connect  preview or apply client/role/project assignments, revocations, retirements
  sync     preview/apply updates from one authoritative source, or report offline state
  status   read-only device/role/skill/operation status
  load     resolve visible skills, simulate/explicitly record session loads
  run      one-command connect -> sync -> status loop with one correlation id
"""

import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import sys
import tempfile
import uuid

try:
    import yaml
except ImportError:
    yaml = None

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
import skill_profiles

SCHEMA = 1
MARKER_NAME = ".personal-skills-install-source"
STATE_SCHEMA = 1
CLIENTS = ("agents", "claude", "codex", "trae")
NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# PMO-only skills travel through their own distribution channel. This CLI and
# the legacy installer never write them, whatever role, flag or saved state asks.
PMO_GROUPS = ("pmo",)
PMO_SKILL_NAMES = ("project-portfolio-coordinator",)
FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.M | re.S)

_EVIDENCE = runpy.run_path(str(REPO_ROOT / "skills/meta/skill-evaluator/scripts/evidence.py"))
_SKILL_VERSION = _EVIDENCE["skill_version"]
_VALIDATOR = None


def configure_standard_streams():
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="strict")
            except (AttributeError, OSError, ValueError):
                pass


class CliError(Exception):
    def __init__(self, message, code=2, reason="invalid_input", details=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.reason = reason
        self.details = details or {}


class InstallFailure(Exception):
    def __init__(self, reason, message, details=None):
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.details = details or {}


def now_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def strip_windows_extended_prefix(value):
    text = str(value)
    if text.startswith("\\\\?\\"):
        if text[4:8].upper() == "UNC\\":
            return "\\\\" + text[8:]
        return text[4:]
    return text


def norm_path(value):
    text = str(value)
    if os.name == "nt":
        text = strip_windows_extended_prefix(text)
    return os.path.normcase(os.path.normpath(text))


def valid_slug(value):
    return isinstance(value, str) and bool(NAME_RE.fullmatch(value))


def is_pmo_skill(name):
    return isinstance(name, str) and name.lower() in PMO_SKILL_NAMES


def is_pmo_source_path(path):
    """A source location (catalog entry, marker or link target) in the PMO group or a reserved name."""
    raw_parts = [
        p for p in str(path).replace("\\", "/").lower().split("/") if p not in ("", ".")
    ]
    folded_parts = []
    for part in raw_parts:
        if part == "..":
            if folded_parts:
                folded_parts.pop()
        else:
            folded_parts.append(part)
    # Both the raw segments and the ".."-folded segments count: a trailing
    # "/sub/.." must not hide the reserved name or skills/pmo group it lands in.
    for parts in (raw_parts, folded_parts):
        if parts and parts[-1] in PMO_SKILL_NAMES:
            return True
        if "skills" in parts:
            if PMO_GROUPS[0] in parts[parts.index("skills") + 1:]:
                return True
        elif parts and parts[0] == PMO_GROUPS[0]:
            return True
    return False


def is_pmo_source(name, source):
    return is_pmo_skill(name) or is_pmo_source_path(source)


def physical_path(path):
    """OS-resolved path: symlinks first, then ".."; never a lexical fold."""
    return os.path.realpath(os.fspath(path))


def entry_is_pmo(path):
    """Device entry that is a PMO skill by name, link target or managed-copy marker."""
    path = Path(path)
    if is_pmo_skill(path.name):
        return True
    try:
        if is_link(path):
            return is_pmo_source_path(read_link_target(path))
        marker = path / MARKER_NAME
        if is_link(marker):
            # A symlinked managed-copy marker cannot be trusted to name its source.
            return True
        if marker.is_file():
            return is_pmo_source_path(marker.read_text(encoding="utf-8").strip())
        if marker.exists():
            return True
    except (OSError, UnicodeError):
        # An unreadable link target or managed-copy marker cannot be verified as
        # foreign to PMO: fail closed so it stays protected from removal.
        return True
    return False


def pmo_violations(targets, state, catalog=None, device=None):
    """PMO skills named by assignments, retired map, installed records or device entries."""
    catalog = catalog or {}
    state = state or {}

    def restricted(skill):
        return is_pmo_skill(skill) or bool(catalog.get(skill, {}).get("pmo"))

    found = set()
    for key, info in (targets or {}).items():
        for skill in (info or {}).get("skills", []):
            if restricted(skill):
                found.add(f"{key}/{skill}")
    for old, new in (state.get("retired") or {}).items():
        if restricted(old) or restricted(new):
            found.add(f"retired:{old}->{new}")
    for rel, record in (state.get("installed") or {}).items():
        if (
            restricted(rel.rsplit("/", 1)[-1])
            or is_pmo_source_path((record or {}).get("source"))
            or (device is not None and entry_is_pmo(Path(device) / rel))
        ):
            found.add(rel)
    if device is not None:
        # Unregistered entries under any target scope directory still count:
        # a PMO skill on the device refuses the whole request, even when
        # state.json has never recorded it.
        root = Path(device)
        for scope in ("clients", "roles", "projects"):
            scope_root = root / scope
            if not scope_root.is_dir():
                continue
            for skills_dir in sorted(scope_root.glob("*/skills")):
                if not skills_dir.is_dir():
                    continue
                for entry in iter_entries(skills_dir):
                    if entry_is_pmo(entry) or bool(catalog.get(entry.name, {}).get("pmo")):
                        found.add(f"{scope}/{skills_dir.parent.name}/skills/{entry.name}")
    return sorted(found)


def ensure_no_pmo(targets, state, catalog=None, device=None):
    found = pmo_violations(targets, state, catalog, device)
    if found:
        raise CliError(
            "PMO-only skills are not distributed by this CLI: " + ", ".join(found),
            code=1,
            reason="pmo_restricted",
            details={"targets": found},
        )


def guard_pmo_actions(actions, device):
    """Last gate before execution: no planned write may touch a PMO entry."""
    for action in actions:
        if action.get("writes") and (
            is_pmo_skill(action.get("skill")) or entry_is_pmo(Path(device) / action["target"])
        ):
            raise CliError(
                f"PMO-only skills are not distributed by this CLI: {action['target']}",
                code=1,
                reason="pmo_restricted",
                details={"targets": [action["target"]]},
            )


def ensure_targets_inside_device(device, targets):
    """Scope directories and their existing ancestors may not leave the device root through a link."""
    device_path = Path(device)
    root = physical_path(device_path)
    for key in targets:
        path = device_path / key
        # realpath resolves every existing ancestor link, so an escape is caught
        # even when the leaf directory does not exist yet.
        physical = physical_path(path)
        if physical != root and not physical.startswith(root + os.sep):
            raise CliError(
                f"target directory leads outside the device root: {path} -> {physical}",
                code=1,
                reason="target_outside_device",
                details={"target": key, "physical": physical},
            )
        ancestor = path.parent
        while True:
            if is_link(ancestor) or ancestor.exists():
                ancestor_physical = physical_path(ancestor)
                if ancestor_physical != root and not ancestor_physical.startswith(root + os.sep):
                    raise CliError(
                        f"target directory leads outside the device root: {ancestor} -> {ancestor_physical}",
                        code=1,
                        reason="target_outside_device",
                        details={"target": key, "physical": ancestor_physical},
                    )
            if norm_path(ancestor) == norm_path(device_path):
                break
            parent = ancestor.parent
            if parent == ancestor:
                break
            ancestor = parent


def same_path(left, right):
    """Compare physical paths; macOS /var is a symlink to /private/var."""
    return norm_path(physical_path(left)) == norm_path(physical_path(right))


def dedupe(values):
    result = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def parse_list(values):
    result = []
    for value in values or []:
        for item in str(value).split(","):
            item = item.strip()
            if item:
                result.append(item)
    return dedupe(result)


def is_link(path):
    path = Path(path)
    return path.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


def read_link_target(path):
    raw = os.readlink(str(path))
    if os.name == "nt":
        raw = strip_windows_extended_prefix(raw)
    if not os.path.isabs(raw):
        raw = os.path.join(os.path.dirname(os.fspath(path)), raw)
    # Join first, then let the OS resolve: abspath would fold "link/.." lexically
    # and hide a hop through a symlinked directory. A dangling target keeps its
    # unresolved tail, which callers compare against the expected source.
    return Path(os.path.normpath(physical_path(raw)))


def get_validator():
    global _VALIDATOR
    if yaml is None:
        raise CliError(
            "missing dependency: PyYAML is required to read skill frontmatter",
            code=2,
            reason="missing_dependency",
        )
    if _VALIDATOR is None:
        _VALIDATOR = runpy.run_path(
            str(REPO_ROOT / "skills/meta/custom-skill-creator/scripts/validate_skill.py")
        )
    return _VALIDATOR


def read_frontmatter(skill_file):
    text = Path(skill_file).read_text(encoding="utf-8")
    name, description, error = get_validator()["parse_frontmatter"](text)
    if error:
        raise ValueError(error)
    block = FRONTMATTER_RE.match(text)
    meta = yaml.safe_load(block.group(1)) if block else None
    explicit = bool(meta.get("disable-model-invocation", False)) if isinstance(meta, dict) else False
    return {
        "name": name,
        "description": description,
        "explicit_only": explicit,
        "text": text,
    }


def try_skill_version(path):
    try:
        return _SKILL_VERSION(Path(path))[1]
    except (OSError, ValueError):
        return None


def file_hashes(root):
    root = Path(root).resolve()
    if not root.is_dir():
        return {}
    files = {}
    for current, dirs, names in os.walk(root):
        folder = Path(current)
        dirs[:] = sorted(
            d for d in dirs
            if not d.startswith(".")
            and d not in {"__pycache__", "node_modules"}
            and not is_link(folder / d)
            and (folder / d).resolve().is_relative_to(root)
        )
        for name in sorted(names):
            if name.startswith(".") or name.endswith((".pyc", ".pyo", ".log")):
                continue
            file_path = folder / name
            if is_link(file_path) or not file_path.is_file():
                continue
            if file_path.resolve().is_relative_to(root):
                files[file_path.relative_to(root).as_posix()] = hashlib.sha256(
                    file_path.read_bytes()
                ).hexdigest()
    return files


def diff_entry(local_path, source_path):
    local_files = file_hashes(local_path)
    source_files = file_hashes(source_path)
    return {
        "local_only": sorted(set(local_files) - set(source_files)),
        "source_only": sorted(set(source_files) - set(local_files)),
        "modified": sorted(
            name for name in set(local_files) & set(source_files)
            if local_files[name] != source_files[name]
        ),
    }


def remove_entry(path):
    path = Path(path)
    if is_link(path):
        if hasattr(os.path, "isjunction") and os.path.isjunction(path):
            os.rmdir(str(path))
        else:
            os.unlink(str(path))
    elif path.is_dir():
        shutil.rmtree(str(path))
    elif path.exists():
        path.unlink()


def remove_quietly(path):
    try:
        remove_entry(path)
    except OSError:
        pass


def state_dir(device):
    return Path(device) / ".skills-cli"


def state_path(device):
    return state_dir(device) / "state.json"


def state_text(state):
    return json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def empty_state(device):
    return {
        "schema": STATE_SCHEMA,
        "device": Path(device).name,
        "mode": None,
        "assignments": {"targets": {}},
        "installed": {},
        "sessions": {},
        "operations": [],
        "last_known": {"versions": {}, "time": None},
        "last_success": None,
        "retired": {},
    }


def load_state(device, required=False):
    path = state_path(device)
    if not path.is_file():
        if required:
            raise CliError(
                "device is not connected; run connect --apply or run first",
                code=2,
                reason="not_connected",
            )
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(
            f"cannot read device state: {exc}",
            code=2,
            reason="invalid_state",
        )
    if not isinstance(data, dict) or data.get("schema") != STATE_SCHEMA:
        raise CliError("unsupported or malformed device state", code=2, reason="invalid_state")
    if not isinstance(data.get("assignments"), dict) or not isinstance(
        data["assignments"].get("targets"), dict
    ):
        raise CliError("malformed device state assignments", code=2, reason="invalid_state")
    data.setdefault("device", Path(device).name)
    data.setdefault("mode", None)
    data.setdefault("installed", {})
    data.setdefault("sessions", {})
    data.setdefault("operations", [])
    data.setdefault("last_known", {"versions": {}, "time": None})
    data.setdefault("last_success", None)
    data.setdefault("retired", {})
    return data


def save_state(device, state):
    directory = state_dir(device)
    directory.mkdir(parents=True, exist_ok=True)
    path = state_path(device)
    data = state_text(state)
    if path.is_file() and path.read_text(encoding="utf-8") == data:
        return False
    tmp = path.with_name(f".state.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(data, encoding="utf-8")
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            remove_quietly(tmp)
    return True


def probe_symlink_support():
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "source"
        source.mkdir()
        target = Path(directory) / "link"
        try:
            os.symlink(str(source), str(target), target_is_directory=True)
            return True
        except OSError:
            return False


def resolve_effective_mode(mode):
    if mode == "auto":
        return "symlink" if probe_symlink_support() else "copy"
    return mode


def target_rel(scope, name):
    if scope == "client":
        return f"clients/{name}/skills"
    if scope == "role":
        return f"roles/{name}/skills"
    if scope == "project":
        return f"projects/{name}/skills"
    raise CliError(f"unknown target scope: {scope}", code=2, reason="invalid_input")


def load_source_catalog(source_root):
    source_root = Path(source_root).resolve()
    skills_root = source_root / "skills"
    if not skills_root.is_dir():
        raise CliError(
            f"authoritative source skills directory not found: {skills_root}",
            code=2,
            reason="source_missing",
        )
    entries = {}
    problems = []
    # Collect PMO names from every real directory first: a same-named directory
    # in another category stays restricted even when the skills/pmo/ copy has
    # broken frontmatter and is skipped below.
    pmo_names = set()
    for candidate in sorted(skills_root.glob("*/*")):
        if not candidate.is_dir():
            continue
        rel_candidate = candidate.relative_to(source_root).as_posix()
        if is_pmo_source(candidate.name, rel_candidate):
            pmo_names.add(candidate.name.lower())
    for skill_file in sorted(skills_root.glob("*/*/SKILL.md")):
        skill_dir = skill_file.parent
        name = skill_dir.name
        if not valid_slug(name):
            problems.append(f"{name}: invalid skill directory name")
            continue
        # Only real directories inside this checkout's skills tree are sources. A
        # symlinked skill or category directory could alias the PMO group or a
        # skill outside the checkout, so it is never distributable.
        physical = physical_path(skill_dir)
        if norm_path(physical) != norm_path(skill_dir) or is_link(skill_dir):
            problems.append(
                f"{name}: symlinked skill directory is not a distributable source "
                f"({skill_dir.relative_to(source_root).as_posix()})"
            )
            continue
        try:
            meta = read_frontmatter(skill_file)
            if meta["name"] != name:
                raise ValueError(f"frontmatter name mismatch ({meta['name']})")
            version = _SKILL_VERSION(skill_dir)[1]
        except (OSError, UnicodeError, ValueError) as exc:
            problems.append(f"{name}: {exc}")
            continue
        entry_pmo = is_pmo_source(name, skill_dir.relative_to(source_root).as_posix()) or name.lower() in pmo_names
        if name in entries and (entries[name].get("pmo") or entry_pmo):
            # A same-named directory in another category must never strip the
            # PMO restriction from a reserved name or a skills/pmo/ entry.
            entry_pmo = True
        entries[name] = {
            "name": name,
            "source": skill_dir.relative_to(source_root).as_posix(),
            "abs": str(skill_dir),
            "version": version,
            "explicit_only": meta["explicit_only"],
            "description": meta["description"],
            "pmo": entry_pmo,
        }
    return entries, problems


def load_legacy_map(source_root):
    path = Path(source_root) / "scripts/skill-names.tsv"
    if not path.is_file():
        path = REPO_ROOT / "scripts/skill-names.tsv"
    mapping = {}
    if not path.is_file():
        return mapping
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return mapping
    for line in lines:
        parts = line.split("\t")
        if len(parts) >= 3:
            old, new = parts[1].strip(), parts[2].strip()
            if old and new:
                mapping[old] = new
    return mapping


def entry_status(device, target_abs, target_rel_path, skill_name, source_entry, installed_record):
    target = Path(target_abs)
    expected = Path(physical_path(source_entry["abs"]))
    info = {
        "target": target_rel_path,
        "skill": skill_name,
        "source_version": source_entry["version"],
        "installed_version": None,
    }
    if not (target.exists() or is_link(target)):
        return "absent", info
    if is_link(target):
        info["mode"] = "symlink"
        if not target.exists():
            info["link_target"] = str(read_link_target(target))
            return "broken_link", info
        resolved = read_link_target(target)
        version = try_skill_version(target)
        info["installed_version"] = version
        info["link_target"] = str(resolved)
        if not same_path(resolved, expected):
            return "foreign_source", info
        if version == source_entry["version"]:
            return "symlink_current", info
        return "symlink_mismatch", info
    if not target.is_dir():
        return "unmanaged_file", info
    marker_file = target / MARKER_NAME
    marker_source = None
    if marker_file.is_file() and not is_link(marker_file):
        try:
            marker_source = marker_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            marker_source = ""
    version = try_skill_version(target)
    info["installed_version"] = version
    if marker_source is not None:
        info["mode"] = "copy"
        info["managed"] = True
        if not marker_source or not same_path(marker_source, expected):
            info["marker_source"] = marker_source
            return "managed_foreign_source", info
        if version is None:
            return "invalid_managed", info
        if version == source_entry["version"]:
            return "managed_current", info
        previous = (installed_record or {}).get("version")
        if previous is not None and version == previous:
            return "managed_stale", info
        info["diff"] = diff_entry(target, expected)
        return "managed_modified", info
    if version is None:
        return "unmanaged_invalid", info
    if version == source_entry["version"]:
        return "unmanaged_identical", info
    info["diff"] = diff_entry(target, expected)
    return "unmanaged_modified", info


def conflict_reason(status_name):
    mapping = {
        "managed_modified": "local_modified",
        "unmanaged_modified": "local_modified",
        "foreign_source": "foreign_source",
        "managed_foreign_source": "foreign_source",
        "broken_link": "broken_link",
        "unmanaged_file": "existing_file",
        "managed_invalid": "invalid_entry",
        "invalid_managed": "invalid_entry",
        "unmanaged_invalid": "invalid_entry",
    }
    return mapping.get(status_name, "conflict")


def managed_entry_kind(entry, source_root):
    entry = Path(entry)
    source_root = Path(source_root).resolve()
    if is_link(entry):
        if not entry.exists():
            return None
        resolved = read_link_target(entry).resolve()
        try:
            resolved.relative_to(source_root / "skills")
        except ValueError:
            return None
        return "symlink"
    if entry.is_dir():
        marker = entry / MARKER_NAME
        if marker.is_file() and not is_link(marker):
            try:
                marker_source = Path(marker.read_text(encoding="utf-8").strip()).resolve()
                marker_source.relative_to(source_root / "skills")
                return "copy"
            except (OSError, UnicodeError, ValueError):
                return None
    return None


def iter_entries(directory):
    directory = Path(directory)
    if not directory.is_dir():
        return []
    return [
        item for item in sorted(directory.iterdir(), key=lambda p: p.name)
        if not item.name.startswith(".") and (item.is_dir() or is_link(item))
    ]


def validate_source_entry(source_entry):
    skill_dir = Path(source_entry["abs"])
    skill_file = skill_dir / "SKILL.md"
    try:
        meta = read_frontmatter(skill_file)
    except (OSError, UnicodeError, ValueError) as exc:
        raise InstallFailure("invalid_source", f"invalid source frontmatter: {exc}")
    if meta["name"] != source_entry["name"]:
        raise InstallFailure(
            "invalid_source",
            f"source frontmatter name mismatch: expected {source_entry['name']}, got {meta['name']}",
        )
    links = get_validator()["invalid_resource_links"](skill_dir, meta["text"])
    if links:
        raise InstallFailure(
            "broken_reference",
            "source skill has unresolved resource links",
            {"source": source_entry["source"], "links": links},
        )


def cleanup_staging(device):
    root = state_dir(device) / "staging"
    if not root.is_dir():
        return
    for child in list(root.iterdir()):
        remove_quietly(child)
    try:
        root.rmdir()
    except OSError:
        pass


def copy_tree_filtered(source_dir, destination, fault=None):
    source_dir = Path(source_dir)
    destination = Path(destination)
    for current, dirs, names in os.walk(source_dir):
        folder = Path(current)
        rel = folder.relative_to(source_dir)
        dirs[:] = sorted(
            d for d in dirs
            if not d.startswith(".")
            and d not in {"__pycache__", "node_modules"}
            and not is_link(folder / d)
        )
        (destination / rel).mkdir(parents=True, exist_ok=True)
        for name in sorted(names):
            if name.startswith(".") or name.endswith((".pyc", ".pyo", ".log")):
                continue
            src = folder / name
            if is_link(src) or not src.is_file():
                continue
            dst = destination / rel / name
            if fault == "interrupted":
                data = src.read_bytes()
                dst.write_bytes(data[: max(1, len(data) // 2)])
                raise InstallFailure(
                    "interrupted",
                    "simulated transfer interruption while staging copy",
                    {"file": (rel / name).as_posix()},
                )
            shutil.copyfile(str(src), str(dst))


def swap_entry(new_path, target_path):
    new_path = Path(new_path)
    target_path = Path(target_path)
    backup = None
    if target_path.exists() or is_link(target_path):
        backup = target_path.parent / f".skills-cli-backup-{uuid.uuid4().hex}"
        os.replace(str(target_path), str(backup))
    try:
        os.replace(str(new_path), str(target_path))
    except Exception:
        if backup is not None and (backup.exists() or is_link(backup)):
            try:
                os.replace(str(backup), str(target_path))
            except OSError:
                pass
        raise
    if backup is not None:
        remove_quietly(backup)


def install_entry(device, mode, source_entry, target_abs, fault=None):
    source_dir = Path(source_entry["abs"])
    target = Path(target_abs)
    if is_pmo_skill(target.name) or source_entry.get("pmo"):
        raise InstallFailure(
            "pmo_restricted",
            f"PMO-only skill is not distributed by this CLI: {target}",
        )
    if mode == "symlink":
        if fault == "interrupted":
            raise InstallFailure("interrupted", "simulated transfer interruption before link install")
        if not probe_symlink_support():
            raise InstallFailure(
                "symlink_unsupported",
                "symlink mode is not supported for this directory; use --mode copy or --mode auto",
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.parent / f".skills-cli-link-{uuid.uuid4().hex}"
        try:
            os.symlink(str(source_dir.resolve()), str(tmp), target_is_directory=True)
            version = try_skill_version(tmp)
            if fault == "fingerprint":
                raise InstallFailure(
                    "fingerprint_error",
                    "simulated fingerprint mismatch after link creation",
                    {"expected": source_entry["version"], "observed": version},
                )
            if version != source_entry["version"]:
                raise InstallFailure(
                    "fingerprint_error",
                    "symlink fingerprint mismatch",
                    {"expected": source_entry["version"], "observed": version},
                )
            swap_entry(tmp, target)
        except InstallFailure:
            if tmp.exists() or is_link(tmp):
                remove_quietly(tmp)
            raise
        except OSError as exc:
            if tmp.exists() or is_link(tmp):
                remove_quietly(tmp)
            raise InstallFailure("install_failed", f"symlink install failed: {exc}")
        return {"mode": "symlink", "version": source_entry["version"]}

    staging_root = state_dir(device) / "staging"
    stage = None
    try:
        staging_root.mkdir(parents=True, exist_ok=True)
        stage = staging_root / f"stage-{uuid.uuid4().hex}"
        stage.mkdir(parents=True)
        new_entry = stage / "entry"
        new_entry.mkdir()
        copy_tree_filtered(source_dir, new_entry, fault=fault)
        (new_entry / MARKER_NAME).write_text(
            str(source_dir.resolve()) + "\n", encoding="utf-8"
        )
        version = try_skill_version(new_entry)
        if fault == "fingerprint":
            raise InstallFailure(
                "fingerprint_error",
                "simulated fingerprint mismatch after staging copy",
                {"expected": source_entry["version"], "observed": version},
            )
        if version is None or version != source_entry["version"]:
            raise InstallFailure(
                "fingerprint_error",
                "staged copy fingerprint mismatch",
                {"expected": source_entry["version"], "observed": version},
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        swap_entry(new_entry, target)
    except InstallFailure:
        raise
    except OSError as exc:
        raise InstallFailure("install_failed", f"copy install failed: {exc}")
    finally:
        if stage is not None:
            remove_quietly(stage)
        try:
            staging_root.rmdir()
        except OSError:
            pass
    return {"mode": "copy", "version": source_entry["version"]}


def installed_versions(state):
    return {
        record["skill"]: record["version"]
        for record in state.get("installed", {}).values()
    }


CLEANUP_ACTION_PRIORITY = {
    "forget": 1,
    "preserve": 1,
    "remove": 2,
    "remove_retired": 3,
    "removed_legacy": 3,
}


def cleanup_action_priority(action):
    return CLEANUP_ACTION_PRIORITY.get(action.get("action"), 0)


def add_cleanup_action(cleanup_actions, cleanup_by_target, action):
    target = action["target"]
    existing = cleanup_by_target.get(target)
    if existing is None:
        cleanup_by_target[target] = action
        cleanup_actions.append(action)
        return action
    if cleanup_action_priority(action) > cleanup_action_priority(existing):
        existing.clear()
        existing.update(action)
    return existing


def assemble_mutation_actions(primary_actions, cleanup_actions):
    actions = []
    seen = {}
    for action in list(primary_actions) + list(cleanup_actions):
        target = action["target"]
        existing = seen.get(target)
        if existing is None:
            seen[target] = action
            actions.append(action)
            continue
        if cleanup_action_priority(action) > cleanup_action_priority(existing):
            existing.clear()
            existing.update(action)
    return actions


def replacement_verified(device, catalog, target_root, replacement):
    source_entry = catalog.get(replacement)
    if source_entry is None:
        return False
    entry = Path(device) / target_root / replacement
    return try_skill_version(entry) == source_entry["version"]


def apply_retired_cleanup(device, action, catalog, state, failures, unsuccessful_targets):
    target_root = action["target_root"]
    replacement = action.get("replacement")
    if not replacement_verified(device, catalog, target_root, replacement):
        action["skipped"] = True
        action["preserved"] = True
        action["reason"] = "replacement_not_verified"
        replacement_rel = f"{target_root}/{replacement}"
        if replacement_rel not in unsuccessful_targets:
            action["failed"] = True
            failures.append({
                "target": action["target"],
                "skill": action["skill"],
                "reason": "replacement_not_verified",
                "details": {"replacement": replacement},
                "last_success_version": action.get("installed_version"),
            })
        return False, False
    try:
        remove_entry(Path(device) / action["target"])
    except OSError as exc:
        action["failed"] = True
        action["reason"] = "remove_failed"
        failures.append({
            "target": action["target"],
            "skill": action["skill"],
            "reason": "remove_failed",
            "details": {"message": str(exc)},
            "last_success_version": action.get("installed_version"),
        })
        return False, False
    action["applied"] = True
    state.get("installed", {}).pop(action["target"], None)
    return True, True


def initially_unsuccessful_targets(actions):
    return {
        action["target"]
        for action in actions
        if action.get("failed")
        or action.get("action") in ("conflict", "failure", "skipped")
    }


def record_operation(state, record):
    operations = state.setdefault("operations", [])
    now = record.get("last_finished") or now_utc()
    record.setdefault("last_finished", now)
    record.setdefault("first_started", now)
    for index, existing in enumerate(operations):
        if existing.get("id") == record["id"]:
            if existing.get("status") == "succeeded" and record.get("status") == "succeeded":
                return existing, False
            record["attempts"] = int(existing.get("attempts", 1)) + 1
            record["first_started"] = existing.get("first_started", record["first_started"])
            if not record.get("correlation_id"):
                record["correlation_id"] = existing.get("correlation_id")
            operations[index] = record
            return record, True
    record["attempts"] = 1
    operations.append(record)
    return record, True


def deterministic_op_id(seed):
    payload = json.dumps(seed, sort_keys=True, ensure_ascii=False)
    return "op-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def build_discovered(device, selected_clients, selected_roles, selected_projects):
    device = Path(device)
    clients = []
    base = device / "clients"
    existing_clients = sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
    for name in sorted(set(existing_clients) | set(CLIENTS) | set(selected_clients)):
        entry = base / name / "skills"
        clients.append({
            "name": name,
            "entry": str(entry),
            "exists": entry.is_dir(),
            "selected": name in selected_clients,
        })
    roles = {}
    base = device / "roles"
    existing_roles = sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
    for name in sorted(set(existing_roles) | set(selected_roles)):
        entry = base / name / "skills"
        roles[name] = {
            "name": name,
            "entry": str(entry),
            "exists": entry.is_dir(),
            "selected": name in selected_roles,
        }
    projects = {}
    base = device / "projects"
    existing_projects = sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
    for name in sorted(set(existing_projects) | set(selected_projects)):
        entry = base / name / "skills"
        projects[name] = {
            "name": name,
            "entry": str(entry),
            "exists": entry.is_dir(),
            "selected": name in selected_projects,
        }
    return {"clients": clients, "roles": roles, "projects": projects}


def project_private_info(entry):
    entry = Path(entry)
    if is_link(entry) or not entry.is_dir():
        return None
    skill_file = entry / "SKILL.md"
    if not skill_file.is_file():
        return None
    try:
        meta = read_frontmatter(skill_file)
        if meta["name"] != entry.name:
            return None
        version = _SKILL_VERSION(entry)[1]
    except (OSError, UnicodeError, ValueError):
        return None
    return {
        "name": entry.name,
        "version": version,
        "explicit_only": meta["explicit_only"],
        "description": meta["description"],
    }


def validate_connect_args(args):
    clients = parse_list(getattr(args, "clients", []))
    roles = parse_list(getattr(args, "roles", []))
    revoke_roles = parse_list(getattr(args, "revoke_roles", []))
    projects = parse_list(getattr(args, "projects", []))
    global_skills = parse_list(getattr(args, "global_skills", []))
    project_skills = parse_list(getattr(args, "project_skills", []))
    for client in clients:
        if client not in CLIENTS:
            raise CliError(
                f"unknown client '{client}'; expected one of: {', '.join(CLIENTS)}",
                code=2,
                reason="invalid_client",
            )
    for role in roles + revoke_roles:
        if not valid_slug(role) or role not in skill_profiles.PROFILES:
            raise CliError(
                f"unknown role '{role}'; expected one of: {', '.join(sorted(skill_profiles.PROFILES))}",
                code=2,
                reason="invalid_role",
            )
    for project in projects:
        if not valid_slug(project):
            raise CliError(
                f"invalid project name '{project}'",
                code=2,
                reason="invalid_project",
            )
    for skill in global_skills + project_skills:
        if not valid_slug(skill):
            raise CliError(f"invalid skill name '{skill}'", code=2, reason="invalid_skill")
    if project_skills and not projects:
        raise CliError("--project-skill requires --project", code=2, reason="invalid_input")
    retire_skill = getattr(args, "retire_skill", None)
    replacement = getattr(args, "replacement", None)
    pmo_requests = [skill for skill in global_skills + project_skills if is_pmo_skill(skill)]
    if retire_skill and is_pmo_skill(retire_skill):
        pmo_requests.append(retire_skill)
    if retire_skill and is_pmo_skill(replacement):
        pmo_requests.append(replacement)
    if pmo_requests:
        raise CliError(
            "PMO-only skills are not distributed by this CLI: " + ", ".join(pmo_requests),
            code=2,
            reason="pmo_restricted",
            details={"skills": pmo_requests},
        )
    if bool(retire_skill) != bool(replacement):
        raise CliError(
            "--retire-skill and --replacement must be provided together",
            code=2,
            reason="invalid_input",
        )
    if retire_skill:
        if not valid_slug(retire_skill) or not valid_slug(replacement):
            raise CliError("invalid skill name for retirement", code=2, reason="invalid_skill")
        if retire_skill == replacement:
            raise CliError(
                "--retire-skill and --replacement must differ",
                code=2,
                reason="invalid_input",
            )
    return {
        "clients": clients,
        "roles": roles,
        "revoke_roles": revoke_roles,
        "projects": projects,
        "global_skills": global_skills,
        "project_skills": project_skills,
        "retire_skill": retire_skill,
        "replacement": replacement,
    }


def execute_connect(device_arg, source_arg, args, apply, correlation_id=None):
    device = Path(device_arg).resolve()
    source = Path(source_arg).resolve()
    selection = validate_connect_args(args)
    clients = selection["clients"]
    roles = selection["roles"]
    revoke_roles = selection["revoke_roles"]
    projects = selection["projects"]
    global_skills = selection["global_skills"]
    project_skills = selection["project_skills"]
    retire_skill = selection["retire_skill"]
    replacement = selection["replacement"]

    catalog, problems = load_source_catalog(source)
    # The saved state is checked as it was found, before selections, revocations
    # or retirements rewrite it: a PMO skill anywhere in it refuses the request.
    saved_state = load_state(device)
    if saved_state is not None:
        ensure_no_pmo(
            saved_state.get("assignments", {}).get("targets", {}), saved_state, catalog, device
        )
    for role in revoke_roles:
        # Refuse an escaping role directory before reading or revoking anything in it.
        ensure_targets_inside_device(device, {target_rel("role", role): {}})
        role_dir = device / target_rel("role", role)
        if role_dir.is_dir() and any(entry_is_pmo(entry) for entry in iter_entries(role_dir)):
            raise CliError(
                f"role '{role}' holds PMO-only skills; this CLI does not remove them",
                code=1,
                reason="pmo_restricted",
                details={"role": role},
            )
    pmo_requests = [
        skill for skill in global_skills + project_skills + [retire_skill, replacement]
        if skill and catalog.get(skill, {}).get("pmo")
    ]
    if pmo_requests:
        raise CliError(
            "PMO-only skills are not distributed by this CLI: " + ", ".join(pmo_requests),
            code=2,
            reason="pmo_restricted",
            details={"skills": pmo_requests},
        )
    for skill in global_skills + project_skills:
        if skill not in catalog:
            detail = f" (source issues: {'; '.join(problems)})" if problems else ""
            raise CliError(
                f"skill not found in source: {skill}{detail}",
                code=2,
                reason="missing_source_skill",
            )
    for role in roles:
        for skill in skill_profiles.PROFILES[role]:
            if is_pmo_skill(skill):
                raise CliError(
                    f"role '{role}' requests PMO-only skill {skill}; this CLI does not distribute it",
                    code=2,
                    reason="pmo_restricted",
                    details={"role": role, "skill": skill},
                )
            if skill not in catalog:
                detail = f" (source issues: {'; '.join(problems)})" if problems else ""
                raise CliError(
                    f"profile skill not found in source: {skill}{detail}",
                    code=2,
                    reason="missing_source_skill",
                )
    if retire_skill and replacement not in catalog:
        raise CliError(
            f"replacement skill not found in source: {replacement}",
            code=2,
            reason="replacement_missing",
        )

    mode_arg = getattr(args, "mode", "auto") or "auto"
    support = None
    if mode_arg == "auto":
        support = probe_symlink_support()
        effective_mode = "symlink" if support else "copy"
    else:
        effective_mode = mode_arg
        if effective_mode == "symlink":
            support = probe_symlink_support()
            if not support:
                raise CliError(
                    "symlink mode is not supported for this directory; use --mode copy or --mode auto",
                    code=1,
                    reason="symlink_unsupported",
                )

    state = copy.deepcopy(saved_state) if saved_state is not None else empty_state(device)
    before_text = state_text(state)
    state["device"] = device.name

    discovered = build_discovered(device, clients, roles, projects)
    targets = {
        key: {
            "scope": value.get("scope"),
            "name": value.get("name"),
            "skills": list(value.get("skills", [])),
        }
        for key, value in state["assignments"]["targets"].items()
    }
    for client in clients:
        key = target_rel("client", client)
        targets[key] = {
            "scope": "client",
            "name": client,
            "skills": dedupe(global_skills),
        }
    for role in roles:
        key = target_rel("role", role)
        targets[key] = {
            "scope": "role",
            "name": role,
            "skills": dedupe(skill_profiles.PROFILES[role]),
        }
    for project in projects:
        key = target_rel("project", project)
        targets[key] = {
            "scope": "project",
            "name": project,
            "skills": dedupe(project_skills),
        }
    if revoke_roles:
        # Check the roles about to be revoked as well, before they are dropped from
        # the plan: a roles/<role> link outside the device must never be touched.
        ensure_targets_inside_device(
            device, {**targets, **{target_rel("role", role): {} for role in revoke_roles}}
        )
    for role in revoke_roles:
        targets.pop(target_rel("role", role), None)

    if retire_skill:
        for key in sorted(list(targets)):
            skills = targets[key]["skills"]
            if retire_skill in skills:
                replaced = []
                for skill in skills:
                    candidate = replacement if skill == retire_skill else skill
                    if candidate not in replaced:
                        replaced.append(candidate)
                targets[key]["skills"] = replaced

    effective_retired = dict(state.get("retired", {}))
    if retire_skill:
        effective_retired[retire_skill] = replacement
    # Old assignments or installed records naming a PMO skill fail the whole
    # request (preview and apply) before any action is assembled or written.
    ensure_no_pmo(targets, state, catalog, device)
    ensure_targets_inside_device(device, targets)

    primary_actions = []
    cleanup_actions = []
    cleanup_by_target = {}
    conflicts = []
    failures = []

    for key in sorted(targets):
        info = targets[key]
        desired = info["skills"]
        desired_set = set(desired)
        for rel in sorted(list(state["installed"])):
            if not rel.startswith(key + "/"):
                continue
            skill = rel.rsplit("/", 1)[-1]
            if skill in desired_set:
                continue
            retired_replacement = effective_retired.get(skill)
            use_retired_cleanup = (
                retired_replacement is not None
                and retired_replacement != skill
                and retired_replacement in desired_set
            )
            entry_path = device / rel
            if not (entry_path.exists() or is_link(entry_path)):
                add_cleanup_action(cleanup_actions, cleanup_by_target, {
                    "target": rel,
                    "target_root": key,
                    "skill": skill,
                    "scope": info["scope"],
                    "name": info["name"],
                    "action": "forget",
                    "writes": False,
                    "applied": False,
                    "reason": "entry_absent",
                })
                continue
            kind = managed_entry_kind(entry_path, source)
            if kind:
                if use_retired_cleanup:
                    action = {
                        "target": rel,
                        "target_root": key,
                        "skill": skill,
                        "scope": info["scope"],
                        "name": info["name"],
                        "action": "remove_retired",
                        "writes": True,
                        "applied": False,
                        "reason": f"retired_to:{retired_replacement}",
                        "replacement": retired_replacement,
                    }
                else:
                    action = {
                        "target": rel,
                        "target_root": key,
                        "skill": skill,
                        "scope": info["scope"],
                        "name": info["name"],
                        "action": "remove",
                        "writes": True,
                        "applied": False,
                        "reason": "not_assigned",
                    }
                add_cleanup_action(cleanup_actions, cleanup_by_target, action)
            else:
                reason = "unowned_retired" if use_retired_cleanup else "unowned_dropped"
                conflict = {
                    "target": rel,
                    "skill": skill,
                    "reason": reason,
                    "preserved": True,
                }
                conflicts.append(conflict)
                add_cleanup_action(cleanup_actions, cleanup_by_target, {
                    "target": rel,
                    "target_root": key,
                    "skill": skill,
                    "scope": info["scope"],
                    "name": info["name"],
                    "action": "preserve",
                    "writes": False,
                    "applied": False,
                    "reason": reason,
                    "preserved": True,
                })
        for skill in sorted(desired):
            src = catalog[skill]
            rel = f"{key}/{skill}"
            target_abs = device / rel
            installed_record = state["installed"].get(rel)
            status_name, einfo = entry_status(
                device, target_abs, rel, skill, src, installed_record
            )
            base = {
                "target": rel,
                "target_root": key,
                "skill": skill,
                "scope": info["scope"],
                "name": info["name"],
                "source": src["source"],
                "source_version": src["version"],
                "installed_version": einfo.get("installed_version"),
                "writes": False,
                "applied": False,
            }
            if status_name == "absent":
                base.update(action="install", writes=True)
            elif status_name in ("symlink_current", "managed_current"):
                base.update(action="noop")
            elif status_name == "unmanaged_identical":
                base.update(action="noop_duplicate")
            elif status_name in ("managed_stale", "symlink_mismatch"):
                base.update(action="update", writes=True)
            else:
                reason = conflict_reason(status_name)
                diff = einfo.get("diff")
                base.update(action="conflict", reason=reason, preserved=True)
                if diff is not None:
                    base["diff"] = diff
                conflict = {
                    "target": rel,
                    "skill": skill,
                    "reason": reason,
                    "preserved": True,
                }
                if diff is not None:
                    conflict["diff"] = diff
                conflicts.append(conflict)
            primary_actions.append(base)
        for old_skill, old_replacement in sorted(effective_retired.items()):
            if old_skill in desired_set or old_replacement not in desired_set:
                continue
            old_rel = f"{key}/{old_skill}"
            if old_rel in cleanup_by_target:
                continue
            old_path = device / old_rel
            if old_path.exists() or is_link(old_path):
                kind = managed_entry_kind(old_path, source)
                if kind:
                    add_cleanup_action(cleanup_actions, cleanup_by_target, {
                        "target": old_rel,
                        "target_root": key,
                        "skill": old_skill,
                        "scope": info["scope"],
                        "name": info["name"],
                        "action": "remove_retired",
                        "writes": True,
                        "applied": False,
                        "reason": f"retired_to:{old_replacement}",
                        "replacement": old_replacement,
                    })
                else:
                    conflict = {
                        "target": old_rel,
                        "skill": old_skill,
                        "reason": "unowned_retired",
                        "preserved": True,
                    }
                    conflicts.append(conflict)
                    add_cleanup_action(cleanup_actions, cleanup_by_target, {
                        "target": old_rel,
                        "target_root": key,
                        "skill": old_skill,
                        "scope": info["scope"],
                        "name": info["name"],
                        "action": "preserve",
                        "writes": False,
                        "applied": False,
                        "reason": "unowned_retired",
                        "preserved": True,
                    })
            elif old_rel in state["installed"]:
                add_cleanup_action(cleanup_actions, cleanup_by_target, {
                    "target": old_rel,
                    "target_root": key,
                    "skill": old_skill,
                    "scope": info["scope"],
                    "name": info["name"],
                    "action": "forget",
                    "writes": False,
                    "applied": False,
                    "reason": "entry_absent",
                })

    for role in revoke_roles:
        key = target_rel("role", role)
        for entry in iter_entries(device / key):
            rel = f"{key}/{entry.name}"
            kind = managed_entry_kind(entry, source)
            base = {
                "target": rel,
                "target_root": key,
                "skill": entry.name,
                "scope": "role",
                "name": role,
                "writes": False,
                "applied": False,
            }
            if kind:
                base.update(action="remove", writes=True, reason="role_revoked")
            else:
                base.update(
                    action="preserve",
                    reason="unowned_entry",
                    preserved=True,
                )
                conflicts.append({
                    "target": rel,
                    "skill": entry.name,
                    "reason": "unowned_entry",
                    "preserved": True,
                })
            add_cleanup_action(cleanup_actions, cleanup_by_target, base)

    actions = assemble_mutation_actions(primary_actions, cleanup_actions)
    guard_pmo_actions(actions, device)
    changed = False
    operation = None
    operation_id = None
    if apply:
        previous_assignments = copy.deepcopy(state.get("assignments"))
        previous_mode = state.get("mode")
        previous_retired = copy.deepcopy(state.get("retired"))
        previous_last_known = copy.deepcopy(state.get("last_known"))
        previous_installed = copy.deepcopy(state.get("installed"))
        cleanup_staging(device)
        abort_remaining = False
        unsuccessful_targets = initially_unsuccessful_targets(actions)
        for action in actions:
            if abort_remaining:
                break
            if not action.get("writes"):
                if action["action"] == "forget":
                    state["installed"].pop(action["target"], None)
                elif action["action"] == "noop":
                    key = action["target_root"]
                    skill = action["skill"]
                    info = targets.get(key)
                    if info and skill in catalog:
                        src = catalog[skill]
                        rel = action["target"]
                        status_name, einfo = entry_status(
                            device,
                            device / rel,
                            rel,
                            skill,
                            src,
                            state["installed"].get(rel),
                        )
                        if status_name in ("symlink_current", "managed_current"):
                            record = {
                                "skill": skill,
                                "mode": einfo.get("mode"),
                                "source": src["abs"],
                                "version": src["version"],
                            }
                            if state["installed"].get(rel) != record:
                                state["installed"][rel] = record
                continue
            target_abs = device / action["target"]
            kind = action["action"]
            if kind in ("install", "update"):
                src = catalog[action["skill"]]
                try:
                    validate_source_entry(src)
                    result = install_entry(device, effective_mode, src, target_abs)
                except InstallFailure as exc:
                    action["failed"] = True
                    action["reason"] = exc.reason
                    unsuccessful_targets.add(action["target"])
                    failures.append({
                        "target": action["target"],
                        "skill": action["skill"],
                        "reason": exc.reason,
                        "details": exc.details,
                        "last_success_version": action.get("installed_version"),
                    })
                    continue
                action["applied"] = True
                action["mode"] = result["mode"]
                action["result_version"] = result["version"]
                state["installed"][action["target"]] = {
                    "skill": action["skill"],
                    "mode": result["mode"],
                    "source": src["abs"],
                    "version": result["version"],
                }
                changed = True
            elif kind == "remove":
                try:
                    remove_entry(target_abs)
                except OSError as exc:
                    action["failed"] = True
                    action["reason"] = "remove_failed"
                    failures.append({
                        "target": action["target"],
                        "skill": action["skill"],
                        "reason": "remove_failed",
                        "details": {"message": str(exc)},
                        "last_success_version": action.get("installed_version"),
                    })
                    continue
                action["applied"] = True
                state["installed"].pop(action["target"], None)
                changed = True
            elif kind == "remove_retired":
                _applied, remove_changed = apply_retired_cleanup(
                    device, action, catalog, state, failures, unsuccessful_targets
                )
                if remove_changed:
                    changed = True

        state["assignments"]["targets"] = targets
        state["mode"] = effective_mode
        if retire_skill:
            state["retired"][retire_skill] = replacement
        versions = installed_versions(state)
        last_known = state.get("last_known") or {}
        if last_known.get("versions") != versions or not last_known.get("time"):
            state["last_known"] = {"versions": versions, "time": now_utc()}

        seed = {
            "command": "connect",
            "device": str(device),
            "source": str(source),
            "mode": effective_mode,
            "targets": {
                key: sorted(value.get("skills", []))
                for key, value in sorted(targets.items())
            },
            "revoked": sorted(revoke_roles),
            "retired": {retire_skill: replacement} if retire_skill else {},
            "versions": {
                skill: catalog[skill]["version"]
                for value in targets.values()
                for skill in value.get("skills", [])
                if skill in catalog
            },
        }
        operation_id = deterministic_op_id(seed)
        safe = len(conflicts) == 0 and len(failures) == 0
        if safe:
            op_status = "succeeded"
        elif changed:
            op_status = "partial"
        else:
            op_status = "failed"
        next_steps = []
        if conflicts:
            next_steps.append("resolve conflicts (preserved local changes) then rerun connect --apply or sync --apply")
        if failures:
            next_steps.append("fix failed installs or references then rerun connect --apply")
        if not conflicts and not failures:
            next_steps.append("run sync --apply to distribute updates")
        record = {
            "id": operation_id,
            "command": "connect",
            "correlation_id": correlation_id,
            "status": op_status,
            "changes": [
                {"target": a["target"], "skill": a["skill"], "action": a["action"]}
                for a in actions if a.get("applied")
            ],
            "conflicts": [
                {"target": c["target"], "skill": c["skill"], "reason": c["reason"]}
                for c in conflicts
            ],
            "failures": failures,
            "next": next_steps,
            "input": {
                "device": str(device),
                "source": str(source),
                "mode": effective_mode,
                "clients": clients,
                "roles": roles,
                "projects": projects,
                "global_skills": global_skills,
                "project_skills": project_skills,
                "revoke_roles": revoke_roles,
                "retire_skill": retire_skill,
                "replacement": replacement,
                "targets": {
                    key: sorted(value.get("skills", []))
                    for key, value in sorted(targets.items())
                },
            },
            "first_started": now_utc(),
            "last_finished": now_utc(),
        }
        semantic_state_changed = (
            state.get("assignments") != previous_assignments
            or state.get("mode") != previous_mode
            or state.get("retired") != previous_retired
            or state.get("last_known") != previous_last_known
            or state.get("installed") != previous_installed
        )
        should_record = bool(
            changed or conflicts or failures or semantic_state_changed
        )
        if should_record:
            operation, _ = record_operation(state, record)
            if state_text(state) != before_text:
                save_state(device, state)
        else:
            operation = None
            operation_id = None
    else:
        next_steps = []
        if conflicts:
            next_steps.append("review conflicts then rerun connect --apply")
        if failures:
            next_steps.append("fix failures then rerun connect --apply")
        if not conflicts and not failures:
            next_steps.append("run connect --apply to apply this preview")

    safe = len(conflicts) == 0 and len(failures) == 0
    payload = {
        "schema": SCHEMA,
        "command": "connect",
        "ok": safe,
        "preview": not apply,
        "mode": "apply" if apply else "preview",
        "effective_mode": effective_mode,
        "state": ("ok" if safe else "attention") if apply else "preview",
        "device": device.name,
        "device_path": str(device),
        "source": str(source),
        "discovered": discovered,
        "assignments": {
            key: sorted(value.get("skills", []))
            for key, value in sorted(targets.items())
        },
        "actions": actions,
        "conflicts": conflicts,
        "failures": failures,
        "changed": changed,
        "operation_id": operation_id,
        "operation": operation,
        "correlation_id": correlation_id,
        "next": next_steps,
    }
    return payload, 0 if safe else 1


def execute_sync(device_arg, source_arg, args, apply, correlation_id=None):
    device = Path(device_arg).resolve()
    source = Path(source_arg).resolve()
    offline = bool(getattr(args, "offline", False))
    fault = getattr(args, "fault", None)
    resume = bool(getattr(args, "resume", False))

    state = load_state(device, required=True)
    catalog = None
    if offline:
        try:
            catalog, _problems = load_source_catalog(source)
        except CliError:
            catalog = None
    ensure_no_pmo(state.get("assignments", {}).get("targets", {}), state, catalog, device)
    if offline:
        conflicts = []
        skills_map = {}
        for rel, record in sorted(state.get("installed", {}).items()):
            skill = record.get("skill")
            target_root = rel.rsplit("/", 1)[0] if "/" in rel else ""
            current_version = try_skill_version(device / rel)
            state_name = "in_sync" if current_version == record.get("version") else "local_modified"
            if state_name == "local_modified":
                conflicts.append({
                    "target": rel,
                    "skill": skill,
                    "reason": "local_modified",
                    "preserved": True,
                })
            row = skills_map.setdefault(skill, {
                "name": skill,
                "source": record.get("source"),
                "source_version": record.get("version"),
                "explicit_only": False,
                "installed_versions": {},
                "targets": [],
            })
            row["installed_versions"][rel] = current_version
            row["targets"].append({
                "target": rel,
                "target_root": target_root,
                "state": state_name,
                "version": current_version,
                "source_version": record.get("version"),
            })
        for skill, version in sorted(state.get("last_known", {}).get("versions", {}).items()):
            if skill not in skills_map:
                skills_map[skill] = {
                    "name": skill,
                    "source": "last_known",
                    "source_version": version,
                    "explicit_only": False,
                    "installed_versions": {},
                    "targets": [],
                }
        skills = [skills_map[name] for name in sorted(skills_map)]
        next_steps = ["reconnect and run sync --apply to align with the authoritative source"]
        payload = {
            "schema": SCHEMA,
            "command": "sync",
            "ok": len(conflicts) == 0,
            "preview": False,
            "mode": "offline",
            "offline": True,
            "state": "offline",
            "device": device.name,
            "device_path": str(device),
            "source": str(source),
            "actions": [],
            "conflicts": conflicts,
            "failures": [],
            "changed": False,
            "skills": skills,
            "last_success": state.get("last_success"),
            "last_known": state.get("last_known"),
            "operation_id": None,
            "operation": None,
            "correlation_id": correlation_id,
            "next": next_steps,
        }
        return payload, 0 if not conflicts else 1

    catalog, problems = load_source_catalog(source)
    legacy = load_legacy_map(source)
    mode = state.get("mode")
    if mode not in ("copy", "symlink"):
        mode = resolve_effective_mode("auto")
    effective_mode = mode
    if effective_mode == "symlink" and not probe_symlink_support():
        raise CliError(
            "state selects symlink mode but symlinks are not supported here; reconnect with --mode copy",
            code=1,
            reason="symlink_unsupported",
        )

    before_text = state_text(state)
    targets = state.get("assignments", {}).get("targets", {})
    ensure_no_pmo(targets, state, catalog, device)
    ensure_targets_inside_device(device, targets)
    retired_map = state.get("retired", {})
    primary_actions = []
    cleanup_actions = []
    cleanup_by_target = {}
    conflicts = []
    failures = []

    for key in sorted(targets):
        info = targets[key]
        scope = info.get("scope") or key.split("/")[0].rstrip("s")
        name = info.get("name") or (key.split("/")[1] if "/" in key else "")
        desired = list(info.get("skills", []))
        desired_set = set(desired)
        target_dir = device / key

        for rel in sorted(list(state.get("installed", {}))):
            if not rel.startswith(key + "/"):
                continue
            skill = rel.rsplit("/", 1)[-1]
            if skill in desired_set:
                continue
            retirement_replacement = retired_map.get(skill)
            if retirement_replacement not in desired_set:
                retirement_replacement = None
            entry_path = device / rel
            if not (entry_path.exists() or is_link(entry_path)):
                add_cleanup_action(cleanup_actions, cleanup_by_target, {
                    "target": rel,
                    "target_root": key,
                    "skill": skill,
                    "scope": scope,
                    "name": name,
                    "action": "forget",
                    "writes": False,
                    "applied": False,
                    "reason": "entry_absent",
                })
                continue
            kind = managed_entry_kind(entry_path, source)
            if kind:
                action = {
                    "target": rel,
                    "target_root": key,
                    "skill": skill,
                    "scope": scope,
                    "name": name,
                    "action": "remove",
                    "writes": True,
                    "applied": False,
                    "reason": "not_assigned",
                }
                if retirement_replacement:
                    action.update(
                        action="remove_retired",
                        reason=f"retired_to:{retirement_replacement}",
                        replacement=retirement_replacement,
                    )
                add_cleanup_action(cleanup_actions, cleanup_by_target, action)
            else:
                conflicts.append({
                    "target": rel,
                    "skill": skill,
                    "reason": "unowned_dropped",
                    "preserved": True,
                })
                add_cleanup_action(cleanup_actions, cleanup_by_target, {
                    "target": rel,
                    "target_root": key,
                    "skill": skill,
                    "scope": scope,
                    "name": name,
                    "action": "preserve",
                    "writes": False,
                    "applied": False,
                    "reason": "unowned_dropped",
                    "preserved": True,
                })

        for skill in sorted(desired):
            rel = f"{key}/{skill}"
            target_abs = device / rel
            installed_record = state.get("installed", {}).get(rel)
            if skill not in catalog:
                previous = (installed_record or {}).get("version")
                failure = {
                    "target": rel,
                    "skill": skill,
                    "reason": "source_missing",
                    "details": {
                        "message": "source skill not found in authoritative catalog",
                        "source_issues": problems,
                    },
                    "last_success_version": previous,
                }
                failures.append(failure)
                primary_actions.append({
                    "target": rel,
                    "target_root": key,
                    "skill": skill,
                    "scope": scope,
                    "name": name,
                    "action": "failure",
                    "writes": False,
                    "applied": False,
                    "reason": "source_missing",
                    "source_version": None,
                    "installed_version": previous,
                })
                continue
            src = catalog[skill]
            status_name, einfo = entry_status(
                device, target_abs, rel, skill, src, installed_record
            )
            base = {
                "target": rel,
                "target_root": key,
                "skill": skill,
                "scope": scope,
                "name": name,
                "source": src["source"],
                "source_version": src["version"],
                "installed_version": einfo.get("installed_version"),
                "writes": False,
                "applied": False,
            }
            action_name = None
            if status_name == "absent":
                action_name = "install"
                base.update(action="install", writes=True)
            elif status_name in ("managed_current", "symlink_current"):
                base.update(action="noop")
            elif status_name in ("managed_stale", "symlink_mismatch"):
                action_name = "update"
                base.update(action="update", writes=True)
            elif status_name == "unmanaged_identical":
                action_name = "replace_duplicate"
                base.update(action="replaced_duplicate", writes=True)
            else:
                reason = conflict_reason(status_name)
                diff = einfo.get("diff")
                base.update(action="conflict", reason=reason, preserved=True)
                if diff is not None:
                    base["diff"] = diff
                conflict = {
                    "target": rel,
                    "skill": skill,
                    "reason": reason,
                    "preserved": True,
                }
                if diff is not None:
                    conflict["diff"] = diff
                conflicts.append(conflict)
            if action_name in ("install", "update", "replace_duplicate"):
                try:
                    validate_source_entry(src)
                except InstallFailure as exc:
                    failure = {
                        "target": rel,
                        "skill": skill,
                        "reason": exc.reason,
                        "details": exc.details,
                        "last_success_version": einfo.get("installed_version"),
                    }
                    failures.append(failure)
                    base.update(
                        action="failure",
                        writes=False,
                        reason=exc.reason,
                        failed=True,
                    )
                    primary_actions.append(base)
                    continue
            primary_actions.append(base)

        for entry in iter_entries(target_dir):
            entry_name = entry.name
            if entry_name in desired_set:
                continue
            rel = f"{key}/{entry_name}"
            if (
                entry_name in retired_map
                and retired_map[entry_name] in desired_set
                and rel in state.get("installed", {})
            ):
                retirement_replacement = retired_map[entry_name]
                kind = managed_entry_kind(entry, source)
                if kind:
                    add_cleanup_action(cleanup_actions, cleanup_by_target, {
                        "target": rel,
                        "target_root": key,
                        "skill": entry_name,
                        "scope": scope,
                        "name": name,
                        "action": "remove_retired",
                        "writes": True,
                        "applied": False,
                        "reason": f"retired_to:{retirement_replacement}",
                        "replacement": retirement_replacement,
                    })
                else:
                    conflicts.append({
                        "target": rel,
                        "skill": entry_name,
                        "reason": "unowned_dropped",
                        "preserved": True,
                    })
                    add_cleanup_action(cleanup_actions, cleanup_by_target, {
                        "target": rel,
                        "target_root": key,
                        "skill": entry_name,
                        "scope": scope,
                        "name": name,
                        "action": "preserve",
                        "writes": False,
                        "applied": False,
                        "reason": "unowned_dropped",
                        "preserved": True,
                    })
                continue
            if entry_name in catalog:
                if rel in state.get("installed", {}):
                    kind = managed_entry_kind(entry, source)
                    if kind:
                        add_cleanup_action(cleanup_actions, cleanup_by_target, {
                            "target": rel,
                            "target_root": key,
                            "skill": entry_name,
                            "scope": scope,
                            "name": name,
                            "action": "remove",
                            "writes": True,
                            "applied": False,
                            "reason": "not_assigned",
                        })
                    else:
                        conflicts.append({
                            "target": rel,
                            "skill": entry_name,
                            "reason": "unowned_dropped",
                            "preserved": True,
                        })
                        add_cleanup_action(cleanup_actions, cleanup_by_target, {
                            "target": rel,
                            "target_root": key,
                            "skill": entry_name,
                            "scope": scope,
                            "name": name,
                            "action": "preserve",
                            "writes": False,
                            "applied": False,
                            "reason": "unowned_dropped",
                            "preserved": True,
                        })
                else:
                    add_cleanup_action(cleanup_actions, cleanup_by_target, {
                        "target": rel,
                        "target_root": key,
                        "skill": entry_name,
                        "scope": scope,
                        "name": name,
                        "action": "preserved_unmanaged",
                        "writes": False,
                        "applied": False,
                        "reason": "outside_assigned_scope",
                    })
                continue
            if entry_name in legacy and legacy[entry_name] in catalog:
                new_name = legacy[entry_name]
                src = catalog[new_name]
                version = try_skill_version(entry)
                base = {
                    "target": rel,
                    "target_root": key,
                    "skill": new_name,
                    "legacy_name": entry_name,
                    "scope": scope,
                    "name": name,
                    "source": src["source"],
                    "source_version": src["version"],
                    "installed_version": version,
                    "writes": False,
                    "applied": False,
                }
                if is_link(entry) and not entry.exists():
                    conflicts.append({
                        "target": rel,
                        "skill": new_name,
                        "reason": "broken_link",
                        "preserved": True,
                    })
                    base.update(action="conflict", reason="broken_link", preserved=True)
                elif version is None:
                    conflicts.append({
                        "target": rel,
                        "skill": new_name,
                        "reason": "invalid_entry",
                        "preserved": True,
                    })
                    base.update(action="conflict", reason="invalid_entry", preserved=True)
                elif version == src["version"]:
                    if new_name in desired_set:
                        base.update(action="removed_legacy", writes=True)
                    else:
                        base.update(action="preserved_legacy", reason="replacement_not_assigned")
                else:
                    diff = diff_entry(entry, src["abs"])
                    base.update(action="conflict", reason="legacy_modified", preserved=True, diff=diff)
                    conflicts.append({
                        "target": rel,
                        "skill": new_name,
                        "reason": "legacy_modified",
                        "preserved": True,
                        "diff": diff,
                    })
                add_cleanup_action(cleanup_actions, cleanup_by_target, base)
                continue
            if scope == "project":
                private = project_private_info(entry)
                if private:
                    add_cleanup_action(cleanup_actions, cleanup_by_target, {
                        "target": rel,
                        "target_root": key,
                        "skill": entry_name,
                        "scope": scope,
                        "name": name,
                        "action": "project_private",
                        "writes": False,
                        "applied": False,
                        "source_version": private["version"],
                        "installed_version": private["version"],
                    })
                    continue
            add_cleanup_action(cleanup_actions, cleanup_by_target, {
                "target": rel,
                "target_root": key,
                "skill": entry_name,
                "scope": scope,
                "name": name,
                "action": "unrelated",
                "writes": False,
                "applied": False,
                "reason": "no_source_skill",
            })

    actions = assemble_mutation_actions(primary_actions, cleanup_actions)
    guard_pmo_actions(actions, device)
    changed = False
    operation = None
    operation_id = None
    if apply:
        cleanup_staging(device)
        abort_remaining = False
        fault_used = False
        unsuccessful_targets = initially_unsuccessful_targets(actions)
        for action in actions:
            if abort_remaining:
                break
            if not action.get("writes"):
                if action["action"] in ("noop",) and action["skill"] in catalog:
                    rel = action["target"]
                    src = catalog[action["skill"]]
                    status_name, einfo = entry_status(
                        device,
                        device / rel,
                        rel,
                        action["skill"],
                        src,
                        state.get("installed", {}).get(rel),
                    )
                    if status_name in ("managed_current", "symlink_current"):
                        record = {
                            "skill": action["skill"],
                            "mode": einfo.get("mode"),
                            "source": src["abs"],
                            "version": src["version"],
                        }
                        if state.get("installed", {}).get(rel) != record:
                            state.setdefault("installed", {})[rel] = record
                elif action["action"] == "forget":
                    state.get("installed", {}).pop(action["target"], None)
                continue
            target_abs = device / action["target"]
            kind = action["action"]
            if kind in ("install", "update", "replaced_duplicate"):
                src = catalog.get(action["skill"])
                if src is None:
                    continue
                try:
                    validate_source_entry(src)
                    use_fault = fault if (fault and not fault_used) else None
                    if use_fault:
                        fault_used = True
                    result = install_entry(
                        device, effective_mode, src, target_abs, fault=use_fault
                    )
                except InstallFailure as exc:
                    action["failed"] = True
                    action["reason"] = exc.reason
                    unsuccessful_targets.add(action["target"])
                    previous = action.get("installed_version")
                    if previous is None:
                        previous = (state.get("installed", {}).get(action["target"]) or {}).get("version")
                    failures.append({
                        "target": action["target"],
                        "skill": action["skill"],
                        "reason": exc.reason,
                        "details": exc.details,
                        "last_success_version": previous,
                    })
                    if exc.reason == "interrupted":
                        abort_remaining = True
                    continue
                action["applied"] = True
                action["mode"] = result["mode"]
                action["result_version"] = result["version"]
                state.setdefault("installed", {})[action["target"]] = {
                    "skill": action["skill"],
                    "mode": result["mode"],
                    "source": src["abs"],
                    "version": result["version"],
                }
                changed = True
            elif kind == "remove_retired":
                _applied, remove_changed = apply_retired_cleanup(
                    device, action, catalog, state, failures, unsuccessful_targets
                )
                if remove_changed:
                    changed = True
            elif kind == "removed_legacy":
                src = catalog.get(action["skill"])
                replacement_entry = device / action["target_root"] / action["skill"]
                verified = (
                    src is not None
                    and try_skill_version(replacement_entry) == src["version"]
                )
                if not verified:
                    action["failed"] = True
                    action["reason"] = "replacement_not_verified"
                    failures.append({
                        "target": action["target"],
                        "skill": action["skill"],
                        "reason": "replacement_not_verified",
                        "details": {"legacy_name": action.get("legacy_name")},
                        "last_success_version": action.get("installed_version"),
                    })
                    continue
                try:
                    remove_entry(target_abs)
                except OSError as exc:
                    action["failed"] = True
                    action["reason"] = "remove_failed"
                    failures.append({
                        "target": action["target"],
                        "skill": action["skill"],
                        "reason": "remove_failed",
                        "details": {"message": str(exc)},
                        "last_success_version": action.get("installed_version"),
                    })
                    continue
                action["applied"] = True
                changed = True
            elif kind == "remove":
                try:
                    remove_entry(target_abs)
                except OSError as exc:
                    action["failed"] = True
                    action["reason"] = "remove_failed"
                    failures.append({
                        "target": action["target"],
                        "skill": action["skill"],
                        "reason": "remove_failed",
                        "details": {"message": str(exc)},
                        "last_success_version": action.get("installed_version"),
                    })
                    continue
                action["applied"] = True
                state.get("installed", {}).pop(action["target"], None)
                changed = True

        versions = installed_versions(state)
        last_known = state.get("last_known") or {}
        if last_known.get("versions") != versions or not last_known.get("time"):
            state["last_known"] = {"versions": versions, "time": now_utc()}

        if resume:
            candidates = [
                op for op in state.get("operations", [])
                if op.get("command") == "sync" and op.get("status") in ("failed", "partial")
            ]
            if candidates:
                operation_id = candidates[-1]["id"]
        if operation_id is None:
            seed = {
                "command": "sync",
                "device": str(device),
                "source": str(source),
                "mode": effective_mode,
                "targets": {
                    key: {
                        "skills": sorted(value.get("skills", [])),
                        "versions": {
                            skill: catalog[skill]["version"]
                            for skill in value.get("skills", [])
                            if skill in catalog
                        },
                    }
                    for key, value in sorted(targets.items())
                },
            }
            operation_id = deterministic_op_id(seed)

        safe = len(conflicts) == 0 and len(failures) == 0
        if safe:
            op_status = "succeeded"
            previous_success = state.get("last_success")
            if (
                not isinstance(previous_success, dict)
                or previous_success.get("versions") != versions
                or not previous_success.get("time")
            ):
                state["last_success"] = {
                    "operation_id": operation_id,
                    "time": now_utc(),
                    "versions": versions,
                }
            else:
                # keep existing last_success time for idempotent repeats
                if previous_success.get("operation_id") != operation_id:
                    # a different logical operation succeeded with identical versions: keep time
                    pass
        elif changed:
            op_status = "partial"
        else:
            op_status = "failed"

        next_steps = []
        if conflicts:
            next_steps.append("resolve conflicts (preserved local changes) then rerun sync --apply")
        if failures:
            if any(f.get("reason") == "broken_reference" for f in failures):
                next_steps.append("fix broken resource links in the authoritative source, then rerun sync --apply --resume")
            elif any(f.get("reason") in ("interrupted", "fingerprint_error") for f in failures):
                next_steps.append("rerun sync --apply --resume to continue from the last verified version")
            else:
                next_steps.append("fix failures then rerun sync --apply --resume")
        if not conflicts and not failures:
            next_steps.append("no action needed" if not changed else "open a new session or reload clients with pending updates")
        record = {
            "id": operation_id,
            "command": "sync",
            "correlation_id": correlation_id,
            "status": op_status,
            "changes": [
                {"target": a["target"], "skill": a["skill"], "action": a["action"]}
                for a in actions if a.get("applied")
            ],
            "conflicts": [
                {"target": c["target"], "skill": c["skill"], "reason": c["reason"]}
                for c in conflicts
            ],
            "failures": failures,
            "next": next_steps,
            "input": {
                "device": str(device),
                "source": str(source),
                "mode": effective_mode,
                "targets": {
                    key: sorted(value.get("skills", []))
                    for key, value in sorted(targets.items())
                },
                "fault": fault,
                "resume": resume,
            },
            "first_started": now_utc(),
            "last_finished": now_utc(),
        }
        operation, _ = record_operation(state, record)
        if state_text(state) != before_text:
            save_state(device, state)
    else:
        safe = len(conflicts) == 0 and len(failures) == 0
        next_steps = []
        if conflicts:
            next_steps.append("review conflicts then rerun sync --apply")
        if failures:
            next_steps.append("fix failures then rerun sync --apply --resume")
        if safe:
            next_steps.append("run sync --apply to apply this preview")

    safe = len(conflicts) == 0 and len(failures) == 0
    skills_map = {}
    for rel, record in sorted(state.get("installed", {}).items()):
        skill = record.get("skill")
        entry_version = try_skill_version(device / rel)
        row = skills_map.setdefault(skill, {
            "name": skill,
            "source": record.get("source"),
            "source_version": record.get("version"),
            "explicit_only": bool(catalog.get(skill, {}).get("explicit_only", False)),
            "installed_versions": {},
            "targets": [],
        })
        if skill in catalog:
            row["source_version"] = catalog[skill]["version"]
            row["source"] = catalog[skill]["source"]
        row["installed_versions"][rel] = entry_version
        row["targets"].append({
            "target": rel,
            "target_root": rel.rsplit("/", 1)[0] if "/" in rel else "",
            "state": "in_sync" if entry_version == record.get("version") else "needs_sync",
            "version": entry_version,
            "source_version": row["source_version"],
        })
    skills = [skills_map[name] for name in sorted(skills_map)]
    payload = {
        "schema": SCHEMA,
        "command": "sync",
        "ok": safe,
        "preview": not apply,
        "mode": "apply" if apply else "preview",
        "offline": False,
        "state": ("ok" if safe else "attention") if apply else "preview",
        "device": device.name,
        "device_path": str(device),
        "source": str(source),
        "actions": actions,
        "conflicts": conflicts,
        "failures": failures,
        "changed": changed,
        "skills": skills,
        "last_success": state.get("last_success"),
        "last_known": state.get("last_known"),
        "operation_id": operation_id,
        "operation": operation,
        "correlation_id": correlation_id,
        "next": next_steps if apply else [],
    }
    if not apply:
        if conflicts:
            payload["next"].append("review conflicts then rerun sync --apply")
        if failures:
            payload["next"].append("fix failures then rerun sync --apply --resume")
        if safe:
            payload["next"].append("run sync --apply to apply this preview")
    return payload, 0 if safe else 1


def resolve_visible(device, client=None, role=None, project=None, catalog=None, state=None):
    device = Path(device)
    catalog = catalog or {}
    directories = []
    if client:
        directories.append(("client", client, device / "clients" / client / "skills"))
    if role:
        assigned_roles = None
        if state is not None:
            assigned_roles = {
                key.split("/")[1]
                for key in state.get("assignments", {}).get("targets", {})
                if key.startswith("roles/")
            }
        if assigned_roles is None or role in assigned_roles:
            directories.append(("role", role, device / "roles" / role / "skills"))
    if project:
        directories.append(("project", project, device / "projects" / project / "skills"))

    candidates = {}
    for scope, label, directory in directories:
        for entry in iter_entries(directory):
            name = entry.name
            if not valid_slug(name):
                continue
            location = {
                "scope": scope,
                "name": label,
                "path": str(entry),
                "mode": None,
                "version": None,
                "source": None,
            }
            item = {
                "name": name,
                "path": str(entry),
                "version": None,
                "source": None,
                "explicit_only": bool(catalog.get(name, {}).get("explicit_only", False)),
                "locations": [location],
                "valid": False,
                "reason": None,
                # Decided from the entry itself (name, link target, marker), so a
                # PMO skill stays restricted after its source directory is gone.
                "pmo": entry_is_pmo(entry),
            }
            if is_link(entry):
                item["mode"] = "symlink"
                location["mode"] = "symlink"
                link_target = read_link_target(entry)
                location["source"] = str(link_target)
                if not entry.exists():
                    item["reason"] = "broken_link"
                    candidates.setdefault(name, []).append(item)
                    continue
                meta = None
                try:
                    meta = read_frontmatter(entry / "SKILL.md")
                except (OSError, UnicodeError, ValueError):
                    meta = None
                version = try_skill_version(entry)
                if version is None or meta is None or meta["name"] != name:
                    item["reason"] = "invalid_entry"
                    candidates.setdefault(name, []).append(item)
                    continue
                item["version"] = version
                item["source"] = str(link_target.resolve())
                item["explicit_only"] = bool(
                    catalog.get(name, {}).get("explicit_only", meta["explicit_only"])
                )
                item["valid"] = True
                location["version"] = version
                location["source"] = item["source"]
            elif (entry / "SKILL.md").is_file():
                meta = None
                try:
                    meta = read_frontmatter(entry / "SKILL.md")
                except (OSError, UnicodeError, ValueError):
                    meta = None
                version = try_skill_version(entry)
                if version is None or meta is None or meta["name"] != name:
                    item["reason"] = "invalid_entry"
                    candidates.setdefault(name, []).append(item)
                    continue
                marker = entry / MARKER_NAME
                marker_source = None
                if marker.is_file() and not is_link(marker):
                    try:
                        marker_source = marker.read_text(encoding="utf-8").strip()
                    except (OSError, UnicodeError):
                        marker_source = None
                item["mode"] = "copy" if marker_source else "local"
                location["mode"] = item["mode"]
                item["version"] = version
                if marker_source:
                    try:
                        source_path = Path(marker_source).resolve()
                    except OSError:
                        source_path = Path(marker_source)
                    item["source"] = str(source_path)
                else:
                    item["source"] = str(entry.resolve())
                item["explicit_only"] = bool(
                    catalog.get(name, {}).get("explicit_only", meta["explicit_only"])
                )
                item["valid"] = True
                location["version"] = version
                location["source"] = item["source"]
            else:
                item["reason"] = "missing_skill_file"
            candidates.setdefault(name, []).append(item)

    resolved = {}
    for name in sorted(candidates):
        items = candidates[name]
        valid = [item for item in items if item["valid"]]
        if is_pmo_skill(name) or catalog.get(name, {}).get("pmo") or any(item["pmo"] for item in items):
            resolved[name] = {
                "name": name,
                "status": "restricted",
                "reason": "pmo_restricted",
                "version": None,
                "source": None,
                "explicit_only": False,
                "locations": [loc for item in items for loc in item["locations"]],
            }
            continue
        if not valid:
            first = items[0]
            resolved[name] = {
                "name": name,
                "status": "invalid",
                "reason": first.get("reason") or "invalid_entry",
                "version": None,
                "source": None,
                "explicit_only": False,
                "locations": [loc for item in items for loc in item["locations"]],
            }
            continue
        versions = {item["version"] for item in valid}
        sources = {norm_path(item["source"]) for item in valid}
        locations = [loc for item in valid for loc in item["locations"]]
        if len(versions) == 1 and len(sources) == 1:
            resolved[name] = {
                "name": name,
                "status": "effective",
                "version": valid[0]["version"],
                "source": valid[0]["source"],
                "explicit_only": bool(
                    catalog.get(name, {}).get("explicit_only", valid[0]["explicit_only"])
                ),
                "locations": locations,
            }
        else:
            resolved[name] = {
                "name": name,
                "status": "conflict",
                "reason": "duplicate_conflict",
                "version": None,
                "source": None,
                "explicit_only": bool(
                    catalog.get(name, {}).get("explicit_only", valid[0]["explicit_only"])
                ),
                "locations": locations,
                "versions": sorted(v for v in versions if v),
            }
    return resolved


def skill_exists_on_device(device, name):
    device = Path(device)
    for scope in ("clients", "roles", "projects"):
        base = device / scope
        if not base.is_dir():
            continue
        for child in base.iterdir():
            if not child.is_dir():
                continue
            candidate = child / "skills" / name
            if candidate.exists() or is_link(candidate):
                return True
    return False


def pending_reloads(state, device, catalog=None):
    pending = []
    for session_id in sorted(state.get("sessions", {})):
        session = state["sessions"][session_id]
        resolved = resolve_visible(
            device,
            client=session.get("client"),
            role=session.get("role"),
            project=session.get("project"),
            catalog=catalog,
            state=state,
        )
        for skill, loaded in sorted(session.get("skills", {}).items()):
            current = resolved.get(skill)
            if not current or current.get("status") != "effective":
                continue
            if current.get("version") != loaded.get("version"):
                source_version = (
                    catalog[skill]["version"]
                    if catalog and skill in catalog
                    else current.get("version")
                )
                pending.append({
                    "session": session_id,
                    "skill": skill,
                    "loaded_version": loaded.get("version"),
                    "distributed_version": current.get("version"),
                    "source_version": source_version,
                    "reload_required": True,
                })
    return pending


def execute_status(device_arg, source_arg, args):
    device = Path(device_arg).resolve()
    source = Path(source_arg).resolve()
    offline = bool(getattr(args, "offline", False))
    operation_filter = getattr(args, "operation_id", None)
    state = load_state(device)
    if state is None:
        if operation_filter:
            raise CliError(
                f"operation not found: {operation_filter}",
                code=2,
                reason="operation_not_found",
            )
        payload = {
            "schema": SCHEMA,
            "command": "status",
            "ok": True,
            "offline": offline,
            "connected": False,
            "state": "not_connected",
            "mode": None,
            "device": device.name,
            "device_path": str(device),
            "source": str(source),
            "targets": [],
            "skills": [],
            "conflicts": [],
            "failures": [],
            "pending_reload": [],
            "operations": [],
            "last_success": None,
            "last_known": None,
            "next": ["run connect --apply or run to connect this device"],
        }
        return payload, 0

    operations = state.get("operations", [])
    operation = None
    if operation_filter:
        for candidate in operations:
            if candidate.get("id") == operation_filter:
                operation = candidate
                break
        if operation is None:
            raise CliError(
                f"operation not found: {operation_filter}",
                code=2,
                reason="operation_not_found",
            )

    conflicts = []
    failures = []
    targets_payload = []
    skills_map = {}
    unrelated = []

    if offline:
        for key in sorted(state.get("assignments", {}).get("targets", {})):
            info = state["assignments"]["targets"][key]
            targets_payload.append({
                "key": key,
                "path": str(device / key),
                "scope": info.get("scope"),
                "name": info.get("name"),
                "skills": sorted(info.get("skills", [])),
            })
        for rel, record in sorted(state.get("installed", {}).items()):
            skill = record.get("skill")
            entry_version = try_skill_version(device / rel)
            row = skills_map.setdefault(skill, {
                "name": skill,
                "source": record.get("source"),
                "source_version": record.get("version"),
                "explicit_only": False,
                "state": "in_sync",
                "installed_versions": {},
                "scopes": [],
                "targets": [],
            })
            state_name = "in_sync" if entry_version == record.get("version") else "local_modified"
            if state_name == "local_modified":
                conflicts.append({
                    "target": rel,
                    "skill": skill,
                    "reason": "local_modified",
                    "preserved": True,
                })
            row["installed_versions"][rel] = entry_version
            row["targets"].append({
                "target": rel,
                "target_root": rel.rsplit("/", 1)[0] if "/" in rel else "",
                "state": state_name,
                "version": entry_version,
                "source_version": record.get("version"),
            })
        for row in skills_map.values():
            states = [t["state"] for t in row["targets"]]
            row["state"] = "conflict" if "local_modified" in states else "in_sync"
        skills = [skills_map[name] for name in sorted(skills_map)]
        pending = pending_reloads(state, device, catalog=None)
        next_steps = ["reconnect and run sync --apply to align with the authoritative source"]
        payload = {
            "schema": SCHEMA,
            "command": "status",
            "ok": len(conflicts) == 0,
            "offline": True,
            "connected": True,
            "state": "offline",
            "mode": state.get("mode"),
            "device": device.name,
            "device_path": str(device),
            "source": str(source),
            "targets": targets_payload,
            "skills": skills,
            "conflicts": conflicts,
            "failures": failures,
            "pending_reload": pending,
            "operations": operations,
            "last_success": state.get("last_success"),
            "last_known": state.get("last_known"),
            "unrelated": unrelated,
            "next": next_steps,
        }
        if operation is not None:
            payload["operation"] = operation
        return payload, 0 if not conflicts else 1

    catalog, problems = load_source_catalog(source)
    legacy = load_legacy_map(source)
    for key in sorted(state.get("assignments", {}).get("targets", {})):
        info = state["assignments"]["targets"][key]
        scope = info.get("scope") or key.split("/")[0].rstrip("s")
        name = info.get("name") or (key.split("/")[1] if "/" in key else "")
        desired = list(info.get("skills", []))
        desired_set = set(desired)
        targets_payload.append({
            "key": key,
            "path": str(device / key),
            "scope": scope,
            "name": name,
            "skills": sorted(desired),
        })
        for skill in sorted(desired):
            rel = f"{key}/{skill}"
            if skill not in catalog:
                failures.append({
                    "target": rel,
                    "skill": skill,
                    "reason": "source_missing",
                    "details": {"source_issues": problems},
                    "last_success_version": (state.get("installed", {}).get(rel) or {}).get("version"),
                })
                row = skills_map.setdefault(skill, {
                    "name": skill,
                    "source": None,
                    "source_version": None,
                    "explicit_only": False,
                    "state": "missing",
                    "installed_versions": {},
                    "scopes": [],
                    "targets": [],
                })
                row["targets"].append({
                    "target": rel,
                    "target_root": key,
                    "state": "missing",
                    "version": try_skill_version(device / rel),
                    "source_version": None,
                })
                continue
            src = catalog[skill]
            status_name, einfo = entry_status(
                device,
                device / rel,
                rel,
                skill,
                src,
                state.get("installed", {}).get(rel),
            )
            mapping = {
                "managed_current": "in_sync",
                "symlink_current": "in_sync",
                "managed_stale": "update_available",
                "symlink_mismatch": "update_available",
                "unmanaged_identical": "duplicate_unmanaged",
                "managed_modified": "local_modified",
                "unmanaged_modified": "local_modified",
                "foreign_source": "foreign_source",
                "managed_foreign_source": "foreign_source",
                "broken_link": "broken_link",
                "unmanaged_file": "existing_file",
                "managed_invalid": "invalid_entry",
                "invalid_managed": "invalid_entry",
                "unmanaged_invalid": "invalid_entry",
            }
            state_name = "not_installed" if status_name == "absent" else mapping.get(status_name, "conflict")
            if status_name == "absent":
                failures.append({
                    "target": rel,
                    "skill": skill,
                    "reason": "not_installed",
                    "details": {"source_version": src["version"]},
                    "last_success_version": (state.get("installed", {}).get(rel) or {}).get("version"),
                })
            elif state_name in (
                "local_modified",
                "foreign_source",
                "broken_link",
                "existing_file",
                "invalid_entry",
                "conflict",
            ):
                conflict = {
                    "target": rel,
                    "skill": skill,
                    "reason": (
                        state_name if state_name in ("local_modified", "foreign_source", "broken_link", "existing_file", "invalid_entry")
                        else conflict_reason(status_name)
                    ),
                    "preserved": True,
                }
                if einfo.get("diff") is not None:
                    conflict["diff"] = einfo["diff"]
                conflicts.append(conflict)
            row = skills_map.setdefault(skill, {
                "name": skill,
                "source": src["source"],
                "source_version": src["version"],
                "explicit_only": src["explicit_only"],
                "state": "in_sync",
                "installed_versions": {},
                "scopes": [],
                "targets": [],
            })
            row["installed_versions"][rel] = einfo.get("installed_version")
            row["targets"].append({
                "target": rel,
                "target_root": key,
                "state": state_name,
                "version": einfo.get("installed_version"),
                "source_version": src["version"],
            })
        for entry in iter_entries(device / key):
            entry_name = entry.name
            if entry_name in desired_set:
                continue
            rel = f"{key}/{entry_name}"
            if entry_name in catalog:
                unrelated.append({
                    "target": rel,
                    "skill": entry_name,
                    "reason": "outside_assigned_scope",
                })
                continue
            if entry_name in legacy and legacy[entry_name] in catalog:
                new_name = legacy[entry_name]
                src = catalog[new_name]
                version = try_skill_version(entry)
                if version is None:
                    conflicts.append({
                        "target": rel,
                        "skill": new_name,
                        "reason": "invalid_entry",
                        "preserved": True,
                    })
                elif version != src["version"]:
                    conflicts.append({
                        "target": rel,
                        "skill": new_name,
                        "reason": "legacy_modified",
                        "preserved": True,
                        "diff": diff_entry(entry, src["abs"]),
                    })
                else:
                    row = skills_map.setdefault(new_name, {
                        "name": new_name,
                        "source": src["source"],
                        "source_version": src["version"],
                        "explicit_only": src["explicit_only"],
                        "state": "cleanup_available",
                        "installed_versions": {},
                        "scopes": [],
                        "targets": [],
                    })
                    row["targets"].append({
                        "target": rel,
                        "target_root": key,
                        "state": "legacy_duplicate",
                        "version": version,
                        "source_version": src["version"],
                    })
                continue
            if scope == "project":
                private = project_private_info(entry)
                if private:
                    row = skills_map.setdefault(entry_name, {
                        "name": entry_name,
                        "source": "project-private",
                        "source_version": private["version"],
                        "explicit_only": private["explicit_only"],
                        "state": "private",
                        "installed_versions": {},
                        "scopes": [],
                        "targets": [],
                    })
                    row["installed_versions"][rel] = private["version"]
                    scope_label = f"project:{name}"
                    if scope_label not in row["scopes"]:
                        row["scopes"].append(scope_label)
                    row["targets"].append({
                        "target": rel,
                        "target_root": key,
                        "state": "project_private",
                        "version": private["version"],
                        "source_version": private["version"],
                    })
                    continue
            unrelated.append({
                "target": rel,
                "skill": entry_name,
                "reason": "no_source_skill",
            })

    for row in skills_map.values():
        states = [t["state"] for t in row["targets"]]
        if any(s in ("local_modified", "foreign_source", "broken_link", "existing_file", "invalid_entry", "conflict") for s in states):
            row["state"] = "conflict"
        elif row["source"] == "project-private":
            row["state"] = "private"
        elif "missing" in states or not states:
            row["state"] = "missing"
        elif "update_available" in states:
            row["state"] = "update_available"
        elif any(s in ("duplicate_unmanaged", "legacy_duplicate") for s in states):
            row["state"] = "cleanup_available"
        else:
            row["state"] = "in_sync"

    skills = [skills_map[name] for name in sorted(skills_map)]
    pending = pending_reloads(state, device, catalog=catalog)
    next_steps = []
    if conflicts:
        next_steps.append("resolve conflicts (preserved local changes) then rerun sync --apply")
    if failures:
        next_steps.append("fix failures then rerun sync --apply --resume")
    if pending:
        next_steps.append("reload clients or open a new session for pending reload entries")
    if any(row["state"] in ("update_available", "cleanup_available") for row in skills):
        next_steps.append("run sync --apply to update or clean up managed entries")
    if not next_steps:
        next_steps.append("no action needed")
    overall = "attention" if conflicts or failures else "ok"
    payload = {
        "schema": SCHEMA,
        "command": "status",
        "ok": not conflicts and not failures,
        "offline": False,
        "connected": True,
        "state": overall,
        "mode": state.get("mode"),
        "device": device.name,
        "device_path": str(device),
        "source": str(source),
        "targets": targets_payload,
        "skills": skills,
        "conflicts": conflicts,
        "failures": failures,
        "pending_reload": pending,
        "operations": operations,
        "last_success": state.get("last_success"),
        "last_known": state.get("last_known"),
        "unrelated": unrelated,
        "next": next_steps,
    }
    if operation is not None:
        payload["operation"] = operation
    return payload, 0 if overall == "ok" else 1


def pmo_blocked_payload(device, source, context, requested, catalog, visible_list, session_id, session_opened):
    return {
        "schema": SCHEMA,
        "command": "load",
        "ok": False,
        "device": device.name,
        "device_path": str(device),
        "source": str(source),
        "context": context,
        "skill": requested,
        "state": "blocked",
        "source_version": catalog.get(requested, {}).get("version"),
        "distributed_version": None,
        "loaded_version": None,
        "reload_required": False,
        "explicit_only": bool(catalog.get(requested, {}).get("explicit_only", False)),
        "verified": False,
        "reason": "pmo_restricted",
        "visible": visible_list,
        "session": session_id,
        "session_opened": session_opened,
        "next": ["PMO-only skills use their own distribution channel; see docs/install.md"],
    }, 3


def execute_load(device_arg, source_arg, args):
    device = Path(device_arg).resolve()
    source = Path(source_arg).resolve()
    client = args.client
    if client not in CLIENTS:
        raise CliError(
            f"unknown client '{client}'; expected one of: {', '.join(CLIENTS)}",
            code=2,
            reason="invalid_client",
        )
    role = getattr(args, "role", None)
    project = getattr(args, "project", None)
    if role is not None and not valid_slug(role):
        raise CliError(f"invalid role '{role}'", code=2, reason="invalid_role")
    if project is not None and not valid_slug(project):
        raise CliError(f"invalid project '{project}'", code=2, reason="invalid_project")
    requested = getattr(args, "skill", None)
    if requested is not None and not valid_slug(requested):
        raise CliError(f"invalid skill '{requested}'", code=2, reason="invalid_skill")
    session_id = getattr(args, "session", None)
    open_session_id = getattr(args, "open_session", None)
    explicit = bool(getattr(args, "explicit", False))
    if session_id is not None and open_session_id is not None:
        raise CliError("--session and --open-session are mutually exclusive", code=2, reason="invalid_input")

    catalog, problems = load_source_catalog(source)
    state = load_state(device)
    resolved = resolve_visible(device, client, role, project, catalog, state)
    session_opened = False

    # A refused request leaves no trace: the session is recorded only when the
    # named skill passes every check below (absent, restricted, conflict,
    # invalid and explicit-only requests are all refusals).
    requested_entry = resolved.get(requested) if requested is not None else None
    requested_refused = requested is not None and (
        requested_entry is None
        or requested_entry.get("status") in ("restricted", "conflict", "invalid")
        or bool(requested_entry.get("explicit_only") and not explicit)
    )
    if open_session_id is not None:
        if not valid_slug(open_session_id):
            raise CliError(f"invalid session id '{open_session_id}'", code=2, reason="invalid_session")
        if state is None:
            raise CliError(
                "device is not connected; run connect --apply or run first",
                code=2,
                reason="not_connected",
            )
    if open_session_id is not None and not requested_refused:
        snapshot_skills = {}
        for name, entry in resolved.items():
            if entry.get("status") == "effective":
                snapshot_skills[name] = {
                    "version": entry.get("version"),
                    "source": entry.get("source"),
                    "explicit_only": entry.get("explicit_only", False),
                    "locations": [loc["path"] for loc in entry.get("locations", [])],
                }
        sessions = state.setdefault("sessions", {})
        sessions[open_session_id] = {
            "client": client,
            "role": role,
            "project": project,
            "opened_at": now_utc(),
            "skills": snapshot_skills,
            "explicit_only_policy": "explicit invocation required for marked skills",
        }
        save_state(device, state)
        session_opened = True
        if session_id is None:
            session_id = open_session_id

    session_record = None
    if session_id is not None and state is not None:
        session_record = state.get("sessions", {}).get(session_id)

    visible_list = []
    for name in sorted(resolved):
        entry = resolved[name]
        visible_list.append({
            "name": name,
            "state": entry.get("status"),
            "reason": entry.get("reason"),
            "version": entry.get("version"),
            "source": entry.get("source"),
            "explicit_only": entry.get("explicit_only", False),
            "locations": entry.get("locations", []),
        })

    context = {"client": client, "role": role, "project": project}
    next_steps = []
    if requested is None:
        conflicts = [entry for entry in resolved.values() if entry.get("status") != "effective"]
        next_steps.extend(
            f"remove {entry['name']} through the PMO distribution channel"
            for entry in resolved.values() if entry.get("status") == "restricted"
        )
        payload = {
            "schema": SCHEMA,
            "command": "load",
            "ok": not conflicts,
            "device": device.name,
            "device_path": str(device),
            "source": str(source),
            "context": context,
            "skill": None,
            "state": "ok" if not conflicts else "conflict",
            "source_version": None,
            "distributed_version": None,
            "loaded_version": None,
            "reload_required": False,
            "explicit_only": False,
            "verified": False,
            "reason": None if not conflicts else "duplicate_or_invalid_entries",
            "visible": visible_list,
            "session": session_id,
            "session_opened": session_opened,
            "next": next_steps,
        }
        return payload, 0 if not conflicts else 1

    entry = resolved.get(requested)
    if entry is None:
        in_catalog = requested in catalog
        if is_pmo_skill(requested) or catalog.get(requested, {}).get("pmo"):
            return pmo_blocked_payload(
                device, source, context, requested, catalog, visible_list, session_id, session_opened
            )
        authorized_elsewhere = in_catalog or skill_exists_on_device(device, requested)
        reason = "not_authorized" if authorized_elsewhere else "unknown_skill"
        payload = {
            "schema": SCHEMA,
            "command": "load",
            "ok": False,
            "device": device.name,
            "device_path": str(device),
            "source": str(source),
            "context": context,
            "skill": requested,
            "state": "blocked",
            "source_version": catalog.get(requested, {}).get("version"),
            "distributed_version": None,
            "loaded_version": None,
            "reload_required": False,
            "explicit_only": bool(catalog.get(requested, {}).get("explicit_only", False)),
            "verified": session_record is not None,
            "reason": reason,
            "visible": visible_list,
            "session": session_id,
            "session_opened": session_opened,
            "next": [f"connect or assign '{requested}' for this client/role/project scope"],
        }
        return payload, 3

    if entry.get("status") == "restricted":
        return pmo_blocked_payload(
            device, source, context, requested, catalog, visible_list, session_id, session_opened
        )
    if entry.get("status") in ("conflict", "invalid"):
        payload = {
            "schema": SCHEMA,
            "command": "load",
            "ok": False,
            "device": device.name,
            "device_path": str(device),
            "source": str(source),
            "context": context,
            "skill": requested,
            "state": "conflict",
            "source_version": catalog.get(requested, {}).get("version"),
            "distributed_version": entry.get("version"),
            "loaded_version": None,
            "reload_required": False,
            "explicit_only": entry.get("explicit_only", False),
            "verified": False,
            "reason": entry.get("reason") or "duplicate_or_invalid_entries",
            "visible": visible_list,
            "session": session_id,
            "session_opened": session_opened,
            "next": ["resolve duplicate or invalid entries with sync --apply before loading"],
        }
        return payload, 1

    explicit_only = bool(entry.get("explicit_only", False))
    distributed_version = entry.get("version")
    source_version = (
        catalog[requested]["version"]
        if requested in catalog
        else distributed_version
    )
    if explicit_only and not explicit:
        payload = {
            "schema": SCHEMA,
            "command": "load",
            "ok": False,
            "device": device.name,
            "device_path": str(device),
            "source": str(source),
            "context": context,
            "skill": requested,
            "state": "blocked",
            "source_version": source_version,
            "distributed_version": distributed_version,
            "loaded_version": None,
            "reload_required": False,
            "explicit_only": True,
            "verified": session_record is not None,
            "reason": "explicit_only",
            "visible": visible_list,
            "session": session_id,
            "session_opened": session_opened,
            "next": ["invoke this skill explicitly with --explicit"],
        }
        return payload, 4

    verified = True
    reload_required = False
    reason = None
    exit_code = 0
    loaded_version = distributed_version

    if session_id is not None:
        if session_record is None:
            state_name = "unknown"
            loaded_version = None
            verified = False
            reason = "session_not_recorded"
            next_steps.append("open a new session with --open-session to record loaded versions")
        else:
            recorded = session_record.get("skills", {}).get(requested)
            if recorded is None:
                state_name = "pending_reload"
                loaded_version = None
                reload_required = True
                reason = "not_loaded_in_session"
                exit_code = 5
                next_steps.append("reload the client or open a new session to load this skill")
            else:
                loaded_version = recorded.get("version")
                if loaded_version != distributed_version:
                    state_name = "pending_reload"
                    reload_required = True
                    reason = "version_changed"
                    exit_code = 5
                    next_steps.append("reload the client or open a new session to load the updated version")
                else:
                    state_name = "effective"
    else:
        if distributed_version != source_version:
            state_name = "out_of_date"
            reason = "source_ahead"
            exit_code = 5
            next_steps.append("run sync --apply to distribute the authoritative version")
        else:
            state_name = "effective"

    payload = {
        "schema": SCHEMA,
        "command": "load",
        "ok": state_name == "effective",
        "device": device.name,
        "device_path": str(device),
        "source": str(source),
        "context": context,
        "skill": requested,
        "state": state_name,
        "source_version": source_version,
        "distributed_version": distributed_version,
        "loaded_version": loaded_version,
        "reload_required": reload_required,
        "explicit_only": explicit_only,
        "verified": verified,
        "reason": reason,
        "visible": visible_list,
        "session": session_id,
        "session_opened": session_opened,
        "next": next_steps,
    }
    return payload, exit_code


def execute_run(source_arg, args, correlation_id):
    preview = bool(getattr(args, "preview", False))
    connect_payload, connect_code = execute_connect(
        args.device, args.source, args, apply=not preview, correlation_id=correlation_id
    )
    stages = {"connect": connect_payload}
    if preview:
        if load_state(args.device) is not None:
            sync_payload, sync_code = execute_sync(
                args.device, args.source, args, apply=False, correlation_id=correlation_id
            )
        else:
            sync_payload = {
                "schema": SCHEMA,
                "command": "sync",
                "ok": True,
                "skipped": True,
                "preview": True,
                "mode": "preview",
                "state": "not_connected",
                "device": Path(args.device).resolve().name,
                "actions": [],
                "conflicts": [],
                "failures": [],
                "changed": False,
                "next": [],
            }
            sync_code = 0
    else:
        sync_payload, sync_code = execute_sync(
            args.device,
            args.source,
            args,
            apply=True,
            correlation_id=correlation_id,
        )
    stages["sync"] = sync_payload
    status_payload, status_code = execute_status(args.device, args.source, args)
    stages["status"] = status_payload
    combined_conflicts = list(connect_payload.get("conflicts", [])) + list(
        sync_payload.get("conflicts", [])
    )
    combined_failures = list(connect_payload.get("failures", [])) + list(
        sync_payload.get("failures", [])
    )
    safe = (
        connect_code == 0
        and sync_code == 0
        and not combined_conflicts
        and not combined_failures
    )
    next_steps = []
    for stage in (connect_payload, sync_payload, status_payload):
        for item in stage.get("next", []):
            if item not in next_steps and item != "no action needed":
                next_steps.append(item)
    payload = {
        "schema": SCHEMA,
        "command": "run",
        "ok": safe,
        "preview": preview,
        "state": (
            "preview"
            if preview
            else ("ok" if (status_payload.get("state") == "ok" and safe) else "attention")
        ),
        "device": Path(args.device).resolve().name,
        "device_path": str(Path(args.device).resolve()),
        "source": str(Path(args.source).resolve()),
        "correlation_id": correlation_id,
        "stages": stages,
        "conflicts": combined_conflicts,
        "failures": combined_failures,
        "changed": bool(connect_payload.get("changed") or sync_payload.get("changed")),
        "next": next_steps,
    }
    exit_code = 0 if (safe and status_code == 0) else 1
    return payload, exit_code


def format_human(payload):
    lines = [
        f"command: {payload.get('command')}",
        f"device: {payload.get('device')}",
        f"state: {payload.get('state')}",
    ]
    if payload.get("mode"):
        lines.append(f"mode: {payload['mode']}")
    command = payload.get("command")
    if command in ("connect", "sync"):
        lines.append(f"changed: {str(bool(payload.get('changed'))).lower()}")
        shown = 0
        for action in payload.get("actions", []):
            if action.get("action") in ("noop", "project_private", "unrelated"):
                continue
            lines.append(
                f"action: {action.get('action')} {action.get('target', '')} "
                f"({action.get('skill', '')})"
            )
            shown += 1
            if shown >= 40:
                break
        for conflict in payload.get("conflicts", []):
            lines.append(
                f"conflict: {conflict.get('target')} {conflict.get('reason')} (preserved)"
            )
        for failure in payload.get("failures", []):
            lines.append(
                f"failure: {failure.get('target')} {failure.get('reason')}"
            )
    elif command == "status":
        lines.append(f"connected: {str(bool(payload.get('connected'))).lower()}")
        skills = payload.get("skills", [])
        lines.append(f"skills: {len(skills)}")
        for row in skills:
            lines.append(f"skill: {row.get('name')} ({row.get('state')})")
        for conflict in payload.get("conflicts", []):
            lines.append(
                f"conflict: {conflict.get('target')} {conflict.get('reason')} (preserved)"
            )
        for failure in payload.get("failures", []):
            lines.append(f"failure: {failure.get('target')} {failure.get('reason')}")
        for row in payload.get("pending_reload", []):
            lines.append(
                f"pending_reload: {row.get('session')} {row.get('skill')} "
                f"{row.get('loaded_version')} -> {row.get('distributed_version')}"
            )
    elif command == "load":
        lines.append(f"skill: {payload.get('skill')}")
        if payload.get("reason"):
            lines.append(f"reason: {payload['reason']}")
        if payload.get("distributed_version"):
            lines.append(f"distributed_version: {payload['distributed_version']}")
        if payload.get("loaded_version"):
            lines.append(f"loaded_version: {payload['loaded_version']}")
        for row in payload.get("visible", []):
            lines.append(f"visible: {row.get('name')} ({row.get('state')})")
    elif command == "run":
        lines.append(f"correlation_id: {payload.get('correlation_id')}")
        for stage in ("connect", "sync", "status"):
            sub = payload.get("stages", {}).get(stage, {})
            lines.append(
                f"stage.{stage}: {sub.get('state')} "
                f"changed={str(bool(sub.get('changed'))).lower()}"
            )
        for conflict in payload.get("conflicts", []):
            lines.append(f"conflict: {conflict.get('target')} {conflict.get('reason')}")
        for failure in payload.get("failures", []):
            lines.append(f"failure: {failure.get('target')} {failure.get('reason')}")
    for item in payload.get("next", []) or []:
        lines.append(f"next: {item}")
    return "\n".join(lines)


def emit_payload(payload, as_json):
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    else:
        print(format_human(payload))


def emit_error(command, error, as_json):
    payload = {
        "schema": SCHEMA,
        "command": command,
        "ok": False,
        "error": error.message,
        "reason": error.reason,
        "details": error.details,
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    else:
        print(f"error: {error.message}", file=sys.stderr)


def add_common_options(parser):
    parser.add_argument("--device", required=True, type=Path, help="explicit device/root directory")
    parser.add_argument("--source", type=Path, default=REPO_ROOT, help="authoritative skills repository root")
    parser.add_argument("--json", action="store_true", help="print stable machine-readable JSON")


def add_connect_options(parser):
    parser.add_argument("--client", dest="clients", action="append", default=[], help="client target (agents, claude, codex, trae); repeatable")
    parser.add_argument("--global", dest="global_skills", action="append", default=[], help="shared skill assigned to selected clients")
    parser.add_argument("--role", dest="roles", action="append", default=[], help="role profile to assign; repeatable")
    parser.add_argument("--project", dest="projects", action="append", default=[], help="project-private scope; repeatable")
    parser.add_argument("--project-skill", dest="project_skills", action="append", default=[], help="shared skill assigned to selected projects")
    parser.add_argument("--mode", choices=("auto", "copy", "symlink"), default="auto", help="distribution mode")
    parser.add_argument("--revoke-role", dest="revoke_roles", action="append", default=[], help="remove role assignment and its managed entries")
    parser.add_argument("--retire-skill", dest="retire_skill", default=None, help="skill to retire after replacement verification")
    parser.add_argument("--replacement", dest="replacement", default=None, help="replacement skill for --retire-skill")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="skills-cli",
        description="Connect, synchronize and inspect project skills from one authoritative source.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    connect = subparsers.add_parser("connect", help="preview or apply client/role/project skill assignments")
    add_common_options(connect)
    add_connect_options(connect)
    connect.add_argument("--apply", action="store_true", help="write changes; default is a zero-write preview")

    sync = subparsers.add_parser("sync", help="preview or apply updates from the authoritative source")
    add_common_options(sync)
    sync.add_argument("--offline", action="store_true", help="report last-known state without network/source access")
    sync.add_argument("--apply", action="store_true", help="write changes; default is a zero-write preview")
    sync.add_argument("--fault", choices=("interrupted", "fingerprint"), default=None, help="simulate a transfer or fingerprint failure")
    sync.add_argument("--resume", action="store_true", help="continue the latest failed/partial sync operation")

    status = subparsers.add_parser("status", help="read-only status of device, roles, skills and operations")
    add_common_options(status)
    status.add_argument("--offline", action="store_true", help="report last-known state without reading the authoritative source")
    status.add_argument("--operation-id", dest="operation_id", default=None, help="query one recorded operation")

    load = subparsers.add_parser("load", help="resolve visible skills and simulate or record session loads")
    add_common_options(load)
    load.add_argument("--client", required=True, help="client scope to resolve")
    load.add_argument("--role", default=None, help="role scope to resolve")
    load.add_argument("--project", default=None, help="project scope to resolve")
    load.add_argument("--skill", default=None, help="specific skill to check")
    load.add_argument("--session", default=None, help="use a recorded session snapshot")
    load.add_argument("--open-session", dest="open_session", default=None, help="record a new session snapshot")
    load.add_argument("--explicit", action="store_true", help="allow explicit-only skills")

    run = subparsers.add_parser("run", help="one-command connect -> sync -> status loop")
    add_common_options(run)
    add_connect_options(run)
    run.add_argument("--offline", action="store_true", help="run status/sync in offline mode")
    run.add_argument("--preview", action="store_true", help="preview connect/sync without writing")
    run.add_argument("--fault", choices=("interrupted", "fingerprint"), default=None, help="simulate a transfer or fingerprint failure")
    run.add_argument("--resume", action="store_true", help="continue the latest failed/partial sync operation")

    return parser


def main(argv=None):
    configure_standard_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command
    as_json = bool(getattr(args, "json", False))
    try:
        if command == "connect":
            payload, code = execute_connect(
                args.device, args.source, args, apply=bool(args.apply)
            )
        elif command == "sync":
            payload, code = execute_sync(
                args.device, args.source, args, apply=bool(args.apply)
            )
        elif command == "status":
            payload, code = execute_status(args.device, args.source, args)
        elif command == "load":
            payload, code = execute_load(args.device, args.source, args)
        elif command == "run":
            correlation_id = "run-" + uuid.uuid4().hex[:12]
            payload, code = execute_run(args.source, args, correlation_id)
        else:
            raise CliError(f"unknown command: {command}", code=2, reason="invalid_command")
    except CliError as error:
        emit_error(command, error, as_json)
        return error.code
    except OSError as error:
        cli_error = CliError(
            f"filesystem operation failed: {error}",
            code=1,
            reason="filesystem_error",
            details={"message": str(error)},
        )
        emit_error(command, cli_error, as_json)
        return cli_error.code
    emit_payload(payload, as_json)
    return code


if __name__ == "__main__":
    sys.exit(main())
