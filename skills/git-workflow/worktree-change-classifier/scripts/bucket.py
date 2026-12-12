"""Classify exact repo-relative paths. Never modify the index or worktree."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def status(repo):
    raw = subprocess.check_output(
        ["git", "--no-optional-locks", "status", "--porcelain=v1", "-z",
         "--untracked-files=all", "--no-renames", "--ignore-submodules=none"],
        cwd=repo, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    entries = {}
    for record in raw.split(b"\0"):
        if record:
            path = os.fsdecode(record[3:])
            entries.setdefault(path, []).append(record[:2].decode("ascii"))
    return entries


def unsafe_paths(repo, entries):
    """Literal Git pathspecs can still expand to descendants."""
    parents = set()
    for path in entries:
        parent = path.rpartition("/")[0]
        while parent:
            parents.add(os.path.normcase(parent))
            parent = parent.rpartition("/")[0]
    blocked = set()
    for path in entries:
        target = repo / path
        if (path.endswith("/") or os.path.normcase(path) in parents
                or (not target.is_symlink() and target.is_dir())):
            blocked.add(path)
    return blocked


def state(xy):
    if xy == "??":
        return "new"
    if "U" in xy or xy in ("AA", "DD"):
        return "conflict"
    if xy[0] != " ":
        return "staged" if xy[1] == " " else "mixed"
    return "unstaged"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo")
    for group in ("ship", "other", "exclude"):
        parser.add_argument("--" + group, action="append", default=[], metavar="PATH")
    parser.add_argument("--ship0", action="store_true", help="emit approved unstaged paths as NUL records")
    args = parser.parse_args()
    repo = Path(args.repo).resolve()
    prefix = subprocess.check_output(
        ["git", "--no-optional-locks", "rev-parse", "--show-prefix"],
        cwd=repo, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if prefix.rstrip(b"\r\n"):
        parser.error("REPO must be the worktree root")
    entries = status(repo)
    unsafe = unsafe_paths(repo, entries)
    owners = {}
    for group in ("ship", "other", "exclude"):
        for path in getattr(args, group):
            if path not in entries or path in owners:
                parser.error(f"absent or duplicate path: {path!r}")
            owners[path] = group

    rows = []
    candidates = []
    blocked = False
    for path, codes in sorted(entries.items()):
        group = owners.get(path, "review")
        xy = codes[0] if len(codes) == 1 else codes
        # A staged deletion and new untracked file may share the exact same path.
        kind = state(xy) if len(codes) == 1 else "mixed"
        rows.append(dict(path=path, xy=xy, state=kind, bucket=group, path_conflict=path in unsafe))
        if (group == "review" or kind in ("conflict", "mixed")
                or (kind == "staged" and group != "ship") or path in unsafe):
            blocked = True
        elif group == "ship" and kind != "staged":
            candidates.append(os.fsencode(path) + b"\0")

    if not args.ship0:
        print(json.dumps(dict(blocked=blocked, entries=rows)))
    elif blocked or entries != status(repo) or unsafe_paths(repo, entries):
        parser.error("blocked or changed status, review JSON before exporting")
    else:
        sys.stdout.buffer.write(b"".join(candidates))


if __name__ == "__main__":
    main()
