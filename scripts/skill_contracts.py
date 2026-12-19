#!/usr/bin/env python3
"""Export this checkout's Skill versions or compare local adoption contracts offline."""

import argparse
import io
import json
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys
import tarfile
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skill_profiles
sys.path.pop(0)

REQUIRED = {"session-coordinator", "engineering-controls-auditor", "quality-assurance-coordinator", "skill-evaluator"}
CONTRACT = ".harness/skills.json"


def require(condition):
    if not condition:
        raise ValueError("invalid skill contract or manifest")


def unique_keys(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs))
    return data


def load(file):
    require(file.is_file() and file.stat().st_size <= 1024 * 1024)
    data = json.loads(file.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    require(isinstance(data, dict) and type(data.get("schema")) is int and data["schema"] == 1)
    return data


def is_version(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)


def versions(root):
    return {item["name"]: item["version"] for item in skill_profiles.report(root)["skills"]}


def manifest():
    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=ROOT,
                                       stderr=subprocess.DEVNULL, timeout=15,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    commit = git("rev-parse", "HEAD").strip()
    entries = versions(ROOT)
    require(not git("status", "--porcelain", "--untracked-files=all", "--", "skills"))
    # A clean index can still hide ignored editor backups or assume-unchanged files.
    # Run the same profile algorithm on the pinned Git tree, without copying client state.
    # Disable EOL rewriting so git archive exports exact committed bytes under core.autocrlf=true.
    snapshot = git("-c", "core.autocrlf=false", "-c", "core.eol=lf",
                   "archive", "--format=tar", commit.decode("ascii"), "skills")
    with tempfile.TemporaryDirectory() as directory:
        with tarfile.open(fileobj=io.BytesIO(snapshot)) as archive:
            archive.extractall(directory, members=(m for m in archive if m.isfile()), filter="data")
        require(versions(Path(directory)) == entries)
    require(commit == git("rev-parse", "HEAD").strip())
    return dict(schema=1, source_commit=commit.decode("ascii"),
                skills=[dict(name=k, version=v) for k, v in sorted(entries.items())])


def read_manifest(file):
    data = load(file)
    require(set(data) == {"schema", "source_commit", "skills"})
    sha = data["source_commit"]
    require(isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha) and int(sha, 16))
    require(isinstance(data["skills"], list) and data["skills"])
    entries = {}
    for row in data["skills"]:
        require(isinstance(row, dict) and set(row) == {"name", "version"})
        name = row["name"]
        require(isinstance(name, str) and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name))
        require(name not in entries and is_version(row["version"]))
        entries[name] = row["version"]
    return entries


def is_link(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def project_file(root, relative):
    # Check components before following them, including Windows links and drive-relative paths.
    require(isinstance(relative, str) and not re.search(r"[\\:\x00-\x1f]", relative))
    path = root
    for part in relative.split("/"):
        require(part not in ("", ".", "..") and not part.endswith((" ", "."))
                and not PureWindowsPath(part).is_reserved())
        path /= part
        require(not is_link(path))
        require(path.resolve().is_relative_to(root))
    return path


def entry_text(path):
    require(path.is_file() and path.stat().st_size <= 1024 * 1024)
    text = path.read_text(encoding="utf-8-sig").strip()
    require(text)
    return text


def references_contract(text):
    # Allow inline code, plain paths and Markdown destinations, but not link labels.
    visible = re.sub(r"<!--.*?(?:-->|\Z)", " ", text, flags=re.S)
    visible = re.sub(r"\[[^\]\n]*\]\(", "(", visible)
    return re.search(r"(?<![A-Za-z0-9_./\\-])(?:\./)?\.harness/skills\.json(?![A-Za-z0-9_/\\-]|\.[A-Za-z0-9])", visible)


def compare(target, source, *, local=False):
    """Read local contract files and entry points as data only. Do not echo downstream data."""
    try:
        require(not is_link(target))
        if target.is_dir():
            root, relative = target.resolve(), CONTRACT
        elif target.parent.name == ".harness":
            root, relative = target.parent.parent.resolve(), ".harness/" + target.name
        else:
            root, relative = target.parent.resolve(), target.name
        file = project_file(root, relative)
        if not file.exists():
            return {"status": "missing_contract"}
        data = load(file)
        require(set(data) == {"schema", "skills", "guide", "check"})
        if local:
            require(data["guide"] == "AGENTS.md" and data["check"] == "scripts/gate.py")
        guide = project_file(root, data["guide"])
        text = entry_text(guide)
        if guide.name == "AGENTS.md":
            require(references_contract(text))
        entry_text(project_file(root, data["check"]))
        pins = data["skills"]
        require(isinstance(pins, dict) and pins.keys() <= REQUIRED and all(map(is_version, pins.values())))
        actions = {
            "add": sorted(REQUIRED.intersection(source) - pins.keys()),
            "update": sorted(k for k in pins.keys() & source.keys() if pins[k] != source[k]),
            "missing_source": sorted(REQUIRED - source.keys()),
        }
        todo = {key: names for key, names in actions.items() if names}
        return {"status": "changed" if todo else "aligned", **todo}
    except (ValueError, OSError, RuntimeError):
        return {"status": "invalid"}


def check_local(root):
    try:
        result = compare(root, versions(root), local=True)
    except (OSError, ValueError, RuntimeError, yaml.YAMLError):
        return ["cannot verify source catalog"]
    return [] if result["status"] == "aligned" else [json.dumps(result, sort_keys=True)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("manifest", help="export all Skill versions from a clean Skill tree")
    impact = commands.add_parser("impact", help="compare projects in input order without listing their paths")
    impact.add_argument("projects", nargs="+", type=Path, help="project root or contract file")
    impact.add_argument("--manifest", type=Path, help="use a separately verified manifest instead of local sources")
    args = parser.parse_args()
    try:
        if args.command == "manifest":
            print(json.dumps(manifest()))
            return 0
        source = read_manifest(args.manifest) if args.manifest else versions(ROOT)
        rows = [dict(index=i, **compare(p, source)) for i, p in enumerate(args.projects, 1)]
        print(json.dumps({"projects": rows}))
        return int(any(r["status"] != "aligned" for r in rows))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, tarfile.TarError, yaml.YAMLError):
        print(json.dumps({"error": "invalid source manifest or unavailable clean catalog"}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
