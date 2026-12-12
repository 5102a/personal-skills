---
name: safe-git-fast-forward-sync
description: 仅在明确要求 Git 快进同步时使用。保护暂存、未暂存和未跟踪改动，分叉即停。
argument-hint: "[repo path] [branch]"
disable-model-invocation: true
allowed-tools: Read, Grep, Bash
---

# Safe Git fast-forward synchronization

## Boundary

Use only when explicitly invoked for a fast-forward. Preserve staged, unstaged and untracked work. A rebase, squash, merge of divergent histories, branch switch or discard needs separate instructions. For advice or commands only, stop before execution.

## Inspect and confirm

Work in the requested repository. Check `git --no-optional-locks status --short --branch --untracked-files=all`, `git branch --show-current`, linked worktrees and configured remotes. Report local changes. Stop on an operation in progress, detached HEAD or a different branch. Never guess a branch or remote.

Set `branch` to the verified local name. For its configured upstream, read the remote name and full source ref in order. Check both results before continuing. If the user specified a different target, verify that exact pair instead. Stop for ambiguous or missing values.

```sh
git config --get "branch.$branch.remote"
git config --get "branch.$branch.merge"
```

## Fetch and compare

Only for an authorized update, use the confirmed remote and one full `refs/heads/...` source ref. Prevent concurrent fetches in this worktree. Run one command at a time and stop on any failure. Never use a stale tracking ref after a failed fetch.

```sh
git fetch --no-tags --no-recurse-submodules -- "$remote" "$merge_ref"
git rev-parse --verify 'FETCH_HEAD^{commit}'
```

Record that single commit ID as `upstream_sha`. Keep it fixed through verification.

```sh
git rev-list --left-right --count "HEAD...$upstream_sha"
```

The first count is local-only. If positive, report ahead or diverged and stop. For `0 0`, report already synchronized. Only for zero local and positive upstream counts, recheck branch, HEAD and dirty state. Stop on changes. Compare incoming paths with the local status inventory, including ignored files from the second command. Check file/directory collisions as well as equal paths.

```sh
git diff --name-only --no-renames -z HEAD "$upstream_sha"
git ls-files --others -z
```
If any would be overwritten, identify the paths and stop before merging.

## Fast-forward and verify

```sh
git merge --ff-only --no-autostash --no-overwrite-ignore "$upstream_sha"
```

On refusal, report the affected paths and preserve all work. Never retry via stash, restore, reset, clean or push. On success, repeat the status and count checks. Verify HEAD equals the recorded SHA, counts are `0 0` and local work is intact. Report the branch, fetched ref, SHA, counts and remaining changes.
