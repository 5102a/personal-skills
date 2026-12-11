---
name: safe-git-fast-forward-sync
description: Safely update a repository's main branch while preserving dirty work until explicit discard authorization.
argument-hint: "[repo path] [branch]"
disable-model-invocation: true
allowed-tools: Read, Grep, Bash
---

# Safe Git fast-forward synchronization

## When to use

Use for requests such as “拉最新 master/main” or “切到最新主分支”. It covers branch inspection and fast-forward updates. It does not authorize discarding, stashing, cleaning, resetting, or overwriting user changes.

## Do Not Use When

- The request requires merging a feature branch, rebasing commits, or rewriting history (use `single-commit-rebase` or normal merge/rebase flows).
- The user wants to resolve non-fast-forward divergence or explicitly discard uncommitted changes without preserving dirty state.

## Inputs and context

1. Resolve the intended repository, target branch, and upstream.
2. Inspect `git status --short --branch`, current branch, linked worktrees if relevant, and `git remote -v`.

## Procedure

1. Report any staged, unstaged, and untracked paths before any destructive action.
2. Fetch the target: `git fetch origin` for the default branch.
3. Check divergence with `git rev-list --left-right --count HEAD...origin/<branch>`.
4. Update only through `git merge --ff-only origin/<branch>` (add `--no-autostash` when preserving a dirty worktree matters).
5. If Git reports an overwrite conflict, stop and show the affected paths. Proceed with `git restore`, file deletion, or other cleanup only after the user explicitly authorizes the exact discard scope.
6. Verify `git status --short --branch`, `git rev-list --left-right --count HEAD...origin/<branch>`, and the final commit or remote tracking state.

## Efficiency plan

- Collect status, branch, remotes, and ahead/behind before explaining options; this avoids speculative recovery.
- Reuse the fetched remote state for both divergence and merge checks.
- Stop immediately on dirty-worktree overwrite protection or a non-fast-forward result; do not try alternative destructive commands.

## Pitfalls and fixes

- `Your local changes ... would be overwritten by merge` -> expected protection; inventory and ask for explicit instruction, not `reset --hard` or automatic stash.
- `git pull --ff-only` is blocked by local configuration -> after confirming the target and fast-forward intent, use `git fetch origin` then `git merge --ff-only origin/<branch>`.

## Verification checklist

- Target branch was confirmed rather than guessed.
- Any local changes were preserved, or their exact discard had explicit user authorization.
- Ahead/behind is `0 0` for a synchronized branch.
- Final status and commit state were reported.
