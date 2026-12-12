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

1. Verify that the current worktree is on the requested local branch. If it is on another branch or detached, stop before merging. Use the worktree already on the requested branch, or switch only when the target and switch are authorized and local work can safely remain isolated there. Report staged, unstaged, and untracked paths before updating.
2. Confirm the remote and remote branch from the local branch upstream or the user’s explicit target. Fetch that remote and stop on failure, even if an older tracking ref still exists. Verify that the requested branch was fetched and use the resulting SHA for subsequent checks and merge.
3. Check divergence with `git rev-list --left-right --count "HEAD...$upstream_sha"`.
4. Update only through `git merge --ff-only --no-autostash "$upstream_sha"` to override any configured autostash.
5. If Git reports an overwrite conflict, stop and show the affected paths. Proceed with `git restore`, file deletion, or other cleanup only after the user explicitly authorizes the exact discard scope.
6. Verify `git status --short --branch`, `git rev-list --left-right --count "HEAD...$upstream_sha"`, and the final commit or remote tracking state.

## Efficiency plan

- Collect status, branch, remotes, and ahead/behind before explaining options; this avoids speculative recovery.
- Reuse the fetched remote state for both divergence and merge checks.
- Stop immediately on dirty-worktree overwrite protection or a non-fast-forward result; do not try alternative destructive commands.

## Pitfalls and fixes

- `Your local changes ... would be overwritten by merge` -> expected protection; inventory and ask for explicit instruction, not `reset --hard` or automatic stash.
- `git pull --ff-only` is blocked by local configuration -> after confirming the target and fast-forward intent, fetch the confirmed remote successfully, record the requested branch SHA, then `git merge --ff-only --no-autostash "$upstream_sha"`.

## Verification checklist

- Target branch was confirmed rather than guessed.
- Any local changes were preserved, or their exact discard had explicit user authorization.
- Ahead/behind is `0 0` for a synchronized branch.
- Final status and commit state were reported.
