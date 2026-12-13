# Working on personal-skills

Follow [CONTRIBUTING](CONTRIBUTING.md) for branch names, changes and PR evidence.
The [project contract](.harness/skills.json) pins four directory versions for coordination, engineering controls, quality assurance and evaluation. Use the relevant guidance when available. A matching version proves file identity only. Record the actual source and version read, or mark loading unknown.

- Before writing, check active work, ownership, branch, base commit and the working tree. Hand off the owner, scope, current revision, evidence and next check. Recheck after a decision or version changes.
- With Python and PyYAML, run `python -I -B scripts/skill_contracts.py impact .` for the pin comparison. No client installation is needed. For admission, run `python -B scripts/gate.py --strict --jobs 2 --timings` and the [full repository checks](docs/admission-gate.md). Keep controls separate from Skill edits.
- Verify the current PR's `gate` and `CI Complete`, effective requirements and independent review. Optional automated feedback cannot replace required checks or review.
- After missed selection, repeated work, an incorrect decision or a failed check, record a minimal redacted example, expected and observed outcomes, cause or uncertainty, and a retest condition. Use [evaluation guidance](docs/skill-evals.md). Keep sensitive evidence local and preserve earlier results.
