#!/usr/bin/env python3
"""Read a fixed set of local SDLC signals. Never execute the target project or issue a verdict."""

import argparse
import json
import os
from pathlib import Path
import stat
import sys

# Support python -I so that the target repository is never used as an import path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from observations import MAX_BYTES, parse_snapshot


DOCS = {
    "readme": ("README", "README.md", "README.rst", "README.txt"),
    "contributing": ("CONTRIBUTING", "CONTRIBUTING.md", "CONTRIBUTING.rst"),
    "security": ("SECURITY.md", "SECURITY.rst"),
    "conduct": ("CODE_OF_CONDUCT.md", "CODE_OF_CONDUCT.rst"),
    "governance": ("GOVERNANCE.md", "MAINTAINERS.md"),
    "support": ("SUPPORT.md",),
    "changes": ("CHANGELOG.md", "CHANGELOG.rst", "CHANGES.md", "RELEASES.md"),
}
SIGNALS = {
    key: tuple(folder + file for folder in ("", ".github/", "docs/") for file in files)
    for key, files in DOCS.items()
}
SIGNALS.update({
    "license": ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING", "COPYING.md", "COPYING.txt"),
    "owners": (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS", ".gitlab/CODEOWNERS"),
    "issue_template": (".github/ISSUE_TEMPLATE.md", "ISSUE_TEMPLATE.md", "docs/ISSUE_TEMPLATE.md"),
    "pr_template": (".github/PULL_REQUEST_TEMPLATE.md", "PULL_REQUEST_TEMPLATE.md",
                    "docs/PULL_REQUEST_TEMPLATE.md", ".github/pull_request_template.md"),
    "ci": (".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml", ".circleci/config.yml",
           "bitbucket-pipelines.yml", ".travis.yml", "cloudbuild.yaml"),
    "manifests": ("pyproject.toml", "requirements.txt", "setup.py", "package.json", "Cargo.toml",
                  "go.mod", "pom.xml", "build.gradle", "build.gradle.kts", "Gemfile",
                  "composer.json", "CMakeLists.txt", "Dockerfile", "Makefile"),
    "workspace_hints": ("pnpm-workspace.yaml", "go.work", "lerna.json", "nx.json", "rush.json"),
})
FOLDERS = {
    ".github/workflows": ("ci", (".yml", ".yaml")),
    ".gitea/workflows": ("ci", (".yml", ".yaml")),
    ".github/ISSUE_TEMPLATE": ("issue_template", (".md", ".yml", ".yaml")),
    ".github/PULL_REQUEST_TEMPLATE": ("pr_template", (".md",)),
    ".gitlab/issue_templates": ("issue_template", (".md",)),
    ".gitlab/merge_request_templates": ("pr_template", (".md",)),
}
MAX_ENTRIES = 256


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0)
                                              & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def local_path(path, directory):
    path = Path(path).absolute()
    if os.name == "nt" and path.anchor.startswith("\\\\"):
        raise ValueError("use a local path")
    for parent in reversed(path.parents):
        if linked(parent.lstat()):
            raise ValueError("linked ancestor in input path")
    info = path.lstat()
    check = stat.S_ISDIR if directory else stat.S_ISREG
    if linked(info) or not check(info.st_mode):
        raise ValueError("expected a local directory" if directory else "expected a local snapshot file")
    return path


def inventory(root):
    """Only list known locations. No file content or arbitrary child names leave the repository."""
    skipped = set()
    signals = {}
    groups = {}

    def inspect_entry(path, directory=False):
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        except OSError:
            skipped.add(path.relative_to(root).as_posix())
            return False
        if linked(info) or not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode):
            skipped.add(path.relative_to(root).as_posix())
            return False
        return True

    def visible(parent):
        if parent not in parents:
            parents[parent] = visible(parent.parent) and inspect_entry(parent, directory=True)
        return parents[parent]

    parents = {root: True}
    for category, candidates in SIGNALS.items():
        found = []
        for relative in candidates:
            path = root / relative
            if visible(path.parent) and inspect_entry(path) and path not in found:
                found.append(path)
        if found:
            signals[category] = [p.relative_to(root).as_posix() for p in found]

    for relative, (category, suffixes) in FOLDERS.items():
        folder = root / relative
        if not visible(folder):
            continue
        n = 0
        try:
            with os.scandir(folder) as entries:
                for i, item in enumerate(entries):
                    if i >= MAX_ENTRIES:
                        skipped.add(relative)
                        break
                    config = category == "issue_template" and item.name in ("config.yml", "config.yaml")
                    if config or not item.name.endswith(suffixes):
                        continue
                    info = item.stat(follow_symlinks=False)
                    if linked(info) or not stat.S_ISREG(info.st_mode):
                        skipped.add(relative)
                        continue
                    n += 1
        except OSError:
            skipped.add(relative)
        if n:
            groups[relative] = n

    seen = set(signals) | {FOLDERS[path][0] for path in groups}
    return {"files": signals, "folder_counts": groups, "incomplete": sorted(skipped),
            "not_observed": sorted(SIGNALS.keys() - seen)}


def follow_up(local, remote):
    """Questions for a maintainer. A missing path is never evidence that a control is absent."""
    notes = []

    def note(code, guide, task):
        notes.append({"code": code, "guide": guide, "verify": task})

    if local["incomplete"]:
        note("limited_inventory", "project-assessment", "检查受限目录、链接与截断范围，缺证保留未知。")
    if "readme" in local["not_observed"]:
        note("entry_unseen", "documentation", "定位用户入口，在隔离环境走通首次使用路径。")
    if "license" in local["not_observed"]:
        note("license_unseen", "licensing", "定位授权原文并核对各分发单元的权利依据。")
    if "workspace_hints" in local["files"]:
        note("workspace", "development", "核对包边界、依赖图及下游验证范围。")
    policy = remote["policy"] if remote else {}
    if any(policy.get(key) is None for key in ("approvals", "required_checks", "owner_review")):
        note("enforcement_unknown", "repository-settings", "核对目标分支实际生效的审批、所有权与必需检查。")
    if policy.get("private_reporting") is not True:
        note("check_reporting", "security", "验证私密报告路径，核对替代渠道和接收人。")
    writers, approvals = policy.get("writers"), policy.get("approvals")
    if writers is not None and approvals is not None and approvals > 0:
        if writers < approvals or (writers == approvals and policy.get("self_approval") is False):
            note("review_capacity", "branching-and-merge", "审批人数可能不足，分别核实本人和外部贡献的可行路径。")
    if policy.get("owner_review") and "owners" in local["not_observed"]:
        note("owners_unseen", "code-review", "核对目标分支的所有权规则、继承范围和可用审查人。")
    if policy.get("required_checks") == 0 or "ci" in local["not_observed"]:
        note("check_coverage", "ci-cd", "核对外部流水线、聚合状态与强制范围。")
    return notes


def assess(repo, snapshot=None, **target):
    root = local_path(repo, directory=True)
    remote = None
    if snapshot is not None:
        with local_path(snapshot, directory=False).open("rb") as stream:
            remote = parse_snapshot(stream.read(MAX_BYTES + 1), target)
    elif any(value is not None for value in target.values()):
        raise ValueError("target identifiers require a snapshot")
    local = inventory(root)
    return {"scope": "bounded local paths and optional supplied observations only",
            "local": local, "snapshot": remote, "follow_up": follow_up(local, remote)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="local repository root")
    parser.add_argument("--snapshot", type=Path, help="sanitized offline JSON; requires all three target fields")
    parser.add_argument("--project", help="expected public identifier, e.g. org/repo")
    parser.add_argument("--branch", help="expected target branch")
    parser.add_argument("--revision", help="expected full lowercase Git object ID")
    args = parser.parse_args(argv)
    try:
        report = assess(**vars(args))
    except OSError:
        parser.error("cannot read local root or snapshot")
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
