---
name: single-commit-rebase
description: Rebase a requested feature patch onto a target branch as exactly one commit. Use only when the user explicitly requests one commit, squashing to one commit, or transplanting exactly one named commit.
argument-hint: "[target-branch] [optional commit]"
disable-model-invocation: true
allowed-tools: Bash, Read, Grep
---

# Single-commit rebase

## When to use

Use when the requested result is exactly one commit on a new target baseline. A generic rebase request preserves the existing commit structure unless the user explicitly requests consolidation. Preserve the combined committed feature diff by default. If the user names one commit, preserve only that commit’s patch. Do not use this to merge an MR or to discard unrelated work.

## Inputs and first read-only checks

1. Confirm the intended target branch, source branch, whether the user means the whole requirement or one named commit, and whether the branch is already pushed.
2. Inspect before mutation: `git status --short`, `git branch --show-current`, `git log --oneline --decorate -n 20`, `git fetch origin`, target and remote SHAs, and the exact requirement diff.
3. Inventory dirty and staged changes. Stop before rewriting a dirty source branch. An explicitly authorized dirty patch can be prepared separately, with unrelated changes kept in place.

## Procedure

1. Record the exact source and target SHAs and create a local backup ref at the source SHA. For the full feature, find its common base with the target using `git merge-base` and review the resulting diff. For a named non-merge commit, use its parent and the commit itself as the diff endpoints.
2. Save the reviewed combined patch outside the repository. In a clean temporary worktree on a new branch at the agreed target SHA, apply it and resolve any conflicts before creating one commit.

   ```sh
   git diff --binary --full-index "$patch_base" "$patch_tip" > "$patch_file"
   git apply --3way --index "$patch_file"
   git diff --cached --check
   git commit -m "$message"
   ```

   Generate the patch in the source repository and run the apply and commit commands in the temporary worktree. Stop if generating or applying the patch fails. An empty patch also stops before committing.
3. Validate in the temporary worktree:

   ```sh
   git rev-list --count "$target_sha"..HEAD
   git diff --check "$target_sha"..HEAD
   git diff --binary "$target_sha" HEAD | git patch-id --stable
   ```

   The commit count must be `1`; compare stable patch IDs or the raw diff when preserving a known patch.
4. Re-run focused tests, lint/build, and repository-required checks that are actually available on the target baseline. For a missing harness script, retrieve only a reviewed wrapper from a known-good commit rather than adding unrelated files.
5. Record the validated commit as `verified_new_sha`. After all validation passes and rewriting the feature branch is authorized, move the intended feature branch only if its tip still matches the backup and its worktree is clean. An unchecked-out branch can be updated with an expected-old-SHA check using `git update-ref`. For a checked-out branch, run `git reset --keep <verified-new-sha>` from its own worktree after rechecking its state. Read back the feature ref and backup ref. Verify they point to the validated commit and original source commit, respectively.
6. Push only when requested. If the remote branch must be rewritten, use a precise expected old SHA:

   ```sh
   git push --force-with-lease=refs/heads/<branch>:<old-sha> origin "$verified_new_sha:refs/heads/<branch>"
   ```

7. After an authorized push, read back the remote target/source SHA, commit count, diff/file count, CI state, and MR target. Stop after push/readback unless the user explicitly requests merging.

## Efficiency plan

- Cache target SHA, old remote SHA, backup ref, patch ID, and validation commands in the task notes; do not rediscover them after conflicts.
- Apply the reviewed combined patch once when consolidating a requirement.
- Judge divergence relative to the requested target baseline, not an obsolete upstream feature tip.

## Pitfalls and fixes

- Conflict applying the combined patch -> resolve it in the temporary worktree, then recheck the complete diff against the reviewed requirement.
- `ahead/behind` suddenly looks large after changing the base -> compare `origin/<target>..HEAD`; history divergence against the old base is expected.
- Missing repository-local wrapper on release -> execute a reviewed version from `git show <known-good-commit>:<path>`; do not expand the patch with unrelated tooling.
- A force push without an exact lease -> stop and obtain the current remote SHA first; never use a broad force push.

## Verification checklist

- [ ] Target baseline and patch scope were read back before mutation.
- [ ] Requirement is exactly one commit over the requested target.
- [ ] Patch equivalence/diff scope and whitespace checks pass.
- [ ] Focused validation completed or any unavailable target-baseline tooling is explicitly reported.
- [ ] If authorized and requested, remote push used exact `--force-with-lease` and was read back.
- [ ] MR/CI state is reported accurately; no merge is claimed without an explicit merge action.
