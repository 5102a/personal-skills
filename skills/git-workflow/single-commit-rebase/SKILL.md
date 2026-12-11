---
name: single-commit-rebase
description: Rebase a requested feature patch onto a target branch as exactly one commit. Use when the user says “rebase” or asks to preserve only a patch/commit and push safely.
argument-hint: "[target-branch] [optional commit]"
disable-model-invocation: true
allowed-tools: Bash, Read, Grep
---

# Single-commit rebase

## When to use

Use for a user-requested rebase that should leave the current requirement as one commit on a fresh target baseline. The default user meaning is `stash -> reset/update baseline -> stash pop`, not replaying each historical commit. If the user names exactly one commit to preserve, use `rebase --onto` for that patch. Do not use this to merge an MR or to discard unrelated work.

## Inputs and first read-only checks

1. Confirm the intended target branch, source branch, whether the user means the whole requirement or one named commit, and whether the branch is already pushed.
2. Inspect before mutation: `git status --short`, `git branch --show-current`, `git log --oneline --decorate -n 20`, `git fetch origin`, target and remote SHAs, and the exact requirement diff.
3. In a shared worktree, identify unrelated dirty/staged changes first. Work in an isolated worktree if the target branch cannot be safely switched in place.
4. Create a local backup ref before rewriting history.

## Procedure

1. For one named commit `$1` onto `$0`, transplant only its patch:

   ```sh
   git rebase --onto origin/$0 $1^ $1
   ```

2. For all current requirement changes as a single commit, stash the requirement changes (including untracked files only when verified in scope), reset/switch to the current target baseline, then pop once and resolve the combined conflict set. Stage only the requirement and create one commit.
3. If the explicit rebase leaves detached HEAD, move the intended feature ref to HEAD and switch back to it before validation.
4. Validate before push:

   ```sh
   git rev-list --count origin/$0..HEAD
   git range-diff origin/$0...<backup-ref> origin/$0...HEAD
   git diff --check origin/$0...HEAD
   git patch-id --stable
   ```

   The commit count must be `1`; compare stable patch IDs or the raw diff when preserving a known patch.
5. Re-run focused tests, lint/build, and repository-required checks that are actually available on the target baseline. For a missing harness script, retrieve only a reviewed wrapper from a known-good commit rather than adding unrelated files.
6. If the remote branch must be rewritten, push with a precise expected old SHA:

   ```sh
   git push --force-with-lease=refs/heads/<branch>:<old-sha> origin HEAD:refs/heads/<branch>
   ```

7. Read back the remote target/source SHA, commit count, diff/file count, CI state, and MR target. Stop after push/readback unless the user explicitly requests merging.

## Efficiency plan

- Cache target SHA, old remote SHA, backup ref, patch ID, and validation commands in the task notes; do not rediscover them after conflicts.
- Resolve conflicts once through stash/reset/pop when consolidating a requirement; do not fall back to commit-by-commit rebase unless the user requests preserved history.
- Judge divergence relative to the requested target baseline, not an obsolete upstream feature tip.

## Pitfalls and fixes

- Repeated conflicts during conventional rebase -> use the user-default stash/reset/pop method to concentrate conflicts once.
- `ahead/behind` suddenly looks large after changing the base -> compare `origin/<target>..HEAD`; history divergence against the old base is expected.
- Missing repository-local wrapper on release -> execute a reviewed version from `git show <known-good-commit>:<path>`; do not expand the patch with unrelated tooling.
- A force push without an exact lease -> stop and obtain the current remote SHA first; never use a broad force push.

## Verification checklist

- [ ] Target baseline and patch scope were read back before mutation.
- [ ] Requirement is exactly one commit over the requested target.
- [ ] Patch equivalence/diff scope and whitespace checks pass.
- [ ] Focused validation completed or any unavailable target-baseline tooling is explicitly reported.
- [ ] Remote push used exact `--force-with-lease` and was read back.
- [ ] MR/CI state is reported accurately; no merge is claimed without an explicit merge action.
