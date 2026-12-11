## Summary

- What changed and why:

## Change Partition & Risk Level

- **Partition** (check all that apply):
  - [ ] Standard Skill / Docs (`skills/**`, `README.md`)
  - [ ] Protected Governance / Gate (`scripts/gate.py`, `scripts/meta_gate.py`, `.github/workflows/**`, `.github/CODEOWNERS`, `docs/admission-gate.md`, `docs/control-partition.md`) — *must be in a separate PR/commit with governance intent*
- **Risk Level**:
  - [ ] Low (docs, single skill text/references)
  - [ ] Medium (skill scripts, tests, dependencies)
  - [ ] High (gate rules, CI workflow, installer symlink behavior)

## Red / Green / Dispute Check

- [ ] **Red / Reproduction**: failure case or motivation documented (if bug fix or contract change)
- [ ] **Green**: local verification executed without adding suppression comments or skipping tests
- [ ] **Dispute**: no gate/test assertions weakened without explicit maintainer discussion

## Verification Receipt

Paste exact commands executed, exit codes, and key output summary:

```text
python3 -B scripts/gate.py
# exit code:
# summary:
```

## Checklist

- [ ] No personal paths, credentials, tokens, or employer-specific internal identifiers
- [ ] `README.md` catalog updated if a skill was added/renamed/removed
- [ ] No untracked cache artifacts (`__pycache__/`, `*.pyc`, `.DS_Store`)
