# personal-skills

**English** · [简体中文](README.zh-CN.md)

22 reusable agent skills for software engineering, team coordination, frontend QA, Git, and writing. Start with one skill and check what your client actually loads. Many skill descriptions and instructions are in Chinese.

[Try one skill](#try-one-skill) · [Choose a workflow](#choose-a-workflow) · [All 22 skills](#skill-catalog) · [Check an installation](#check-an-installation) · [Report a problem](#contributing-and-security)

**Manual invocation only.** `fast-forward-synchronizer` and `single-commit-rebaser` can change Git state. If you cannot verify that your client disables automatic invocation for these skills, keep both outside its discovery paths and read them by path when needed. Installing a skill grants no permission to change a repository, publish, or send data.

## Try one skill

Use Git and Bash. To try the installer without touching your client, use an isolated home directory. Clone into a new directory, review the checkout, and run the remaining commands from the repository root. The listing should show 22 `category/name` entries. The preview does not write to the client directory or test symlink permissions.

```bash
git clone https://github.com/5102a/personal-skills.git
cd personal-skills
git rev-parse HEAD
bash scripts/install.sh --list
bash scripts/install.sh --dry-run --targets agents open-source-maintainer
```

`.gitattributes` checks out `*.sh` with LF, so the default `core.autocrlf` setting works and `-c core.autocrlf=false` is no longer required. A Windows clone made before that attribute landed keeps its CRLF working tree; clone again, or run `git rm --cached -r . && git reset --hard`, to apply it.

Record the commit printed by `git rev-parse HEAD`. To pin a version, replace `<commit>` in `git switch --detach <commit>` with the reviewed SHA in a clean, dedicated clone before installing. Keep the checkout in place. A symlink follows edits to its source. On another machine, check out the same commit and install locally.

The next step creates a directory symlink under `~/.agents/skills`. Confirm that your client scans this directory. If you see `[preserve]` or `Skip unknown skill`, stop and check the name and ownership, even if the command exits successfully. On Windows, see [Copy without symlinks](#copy-without-symlinks).

```bash
bash scripts/install.sh --targets agents open-source-maintainer
test -L "$HOME/.agents/skills/open-source-maintainer" && test "$HOME/.agents/skills/open-source-maintainer" -ef skills/engineering/open-source-maintainer
```

A final exit code of 0 confirms that Bash sees the expected link. Repeating the install should print `[skip]`. Next, [check the client](#check-the-client).

### Remove the link

Before moving or deleting the checkout, preview removal from its original location. Check every proposed removal before running the second command.

```bash
bash scripts/install.sh --dry-run --uninstall --targets agents open-source-maintainer
bash scripts/install.sh --uninstall --targets agents open-source-maintainer
```

Look for `Unlinked` or a reason the entry was kept. Only links whose literal targets match the selected sources are removed. Ordinary files, directories, unrelated links, and the source stay in place. For a broken link, inspect it with `readlink` and confirm ownership before acting.

### Copy without symlinks

Native Windows directory symlinks require permission. Git Bash can report `Operation not permitted` after a successful preview. A link visible only to Git Bash may be invisible to a native client. Use one copy or one link per skill.

This PowerShell example uses Git and Python 3.12 for Codex. Confirm the destination first. The copy stops if that directory already exists. Adjust the path for other clients.

```powershell
$skillRoot = Join-Path $HOME '.agents'
$dest = Join-Path $skillRoot 'skills/open-source-maintainer'
python -I -B -c "import shutil,sys; shutil.copytree('skills/engineering/open-source-maintainer',sys.argv[1])" "$dest"
if ($LASTEXITCODE -ne 0) { throw "Copy failed. Check the destination." }
git --no-pager diff --no-index --quiet --no-ext-diff --no-textconv -- skills/engineering/open-source-maintainer "$dest"
if ($LASTEXITCODE -ne 0) { throw "Copy verification failed." }
python -I -B "$dest/scripts/assess.py" .
```

The last command runs a read-only assessment. In this repository the JSON field `local.incomplete` should be empty. A copy does not track changes and the symlink installer cannot remove it. If copying stops halfway or verification fails, inspect the differences. Move only your own copy outside the scan path, then copy again from a clean checkout and verify it before discarding any backup. To disable a copy, move it outside the scan path.

### Check the client

Rescan or start a new session. Check the source path and confirm that exactly one `open-source-maintainer` is enabled. After removal, rescan and check that the entry is gone. If the client combines project and user sources, inspect its list in the actual working directory. File checks alone cannot show which skill was loaded or whether it ran automatically.

The installer maps `agents`, `claude`, `codex`, and `trae` to `~/.agents/skills`, `~/.claude/skills`, `~/.codex/skills`, and `~/.trae/skills`. Check the client’s scan paths and invocation policy before choosing a target. [Client notes and recovery instructions (Chinese)](docs/install.md#客户端差异)

For a managed update, pin the reviewed commit and verify the whole package. In a fresh session, check the active path, then test an explicit request and an unnamed request separately. Keep the previous copy outside the scan path until the new one works. [Upgrade and verification (Chinese)](docs/install.md#验收一次升级)

For repeatable connect, role isolation, offline catch-up, conflict recovery and retirement, use the project CLI in [connect and sync (Chinese)](docs/connect-sync.md).

## Choose a workflow

| Task | Start with | When to switch |
| --- | --- | --- |
| Resolve a requirement | `requirements-clarifier` | Use `technical-proposal-writer` for an RFC or implementation plan once decisions are settled. |
| Investigate a mismatch | `design-reviewer` | Use `bug-diagnostician` for intermittent failures or competing explanations. |
| Implement a testable behavior | `test-first-developer` | Use `complexity-reviewer` to decide whether an abstraction is warranted. |
| Coordinate concurrent work | `session-coordinator` | Use `worktree-coordinator` before editing in a shared worktree. |
| Plan an Orca dispatch with AgentOS | `agent-dispatch-coordinator` | For an existing handoff, use `session-coordinator`. Assigned workers skip routing. |
| Build a quality assurance process in stages | `quality-assurance-coordinator` | Use `engineering-controls-auditor` for repository controls or `test-first-developer` for a single behavior. |
| Reduce recurring rework | `engineering-controls-auditor` | Use `skill-evaluator` for a reproducible skill failure. Use `custom-skill-creator` only after identifying a gap that spans projects. |

Use the [canonical names (naming guide in Chinese)](docs/skill-naming.md#一眼看懂职责) below for installation, verification, and explicit invocation.

## Skill catalog

The five categories describe where skills live. [Profiles](#check-an-installation) group them by role and can span categories. Linked instructions may be in Chinese.

### 1. `engineering/` — Engineering and coordination
| Skill | Purpose | Resources |
| --- | --- | --- |
| [`requirements-clarifier`](skills/engineering/requirements-clarifier/SKILL.md) | Challenge assumptions before implementation with a Fast, Standard, or Deep review. | `references/`, `assets/`, `scripts/` |
| [`bug-diagnostician`](skills/engineering/bug-diagnostician/SKILL.md) | Compare possible causes of intermittent failures and performance regressions. | `SKILL.md` |
| [`test-first-developer`](skills/engineering/test-first-developer/SKILL.md) | Use TDD to test, implement, and refactor one observable behavior at a time. | `SKILL.md` |
| [`complexity-reviewer`](skills/engineering/complexity-reviewer/SKILL.md) | Apply a seven-step checklist to find the simplest change that meets the need. | `SKILL.md` |
| [`semantic-decision-optimizer`](skills/engineering/semantic-decision-optimizer/SKILL.md) | Evaluate low-risk decisions, check multi-skill routes and replay classification thresholds offline. | [System One MCP](skills/engineering/semantic-decision-optimizer/references/system-one.md) · [Replay (Chinese)](skills/engineering/semantic-decision-optimizer/references/evaluation.md) · [Multi-skill routing (Chinese)](skills/engineering/semantic-decision-optimizer/references/routing.md) · [Strategy selection (Chinese)](skills/engineering/semantic-decision-optimizer/references/strategies.md) · [Paired ablation (Chinese)](skills/engineering/semantic-decision-optimizer/references/ablation.md) · [Tolerance and Top-K (Chinese)](skills/engineering/semantic-decision-optimizer/references/tolerance.md) |
| [`design-reviewer`](skills/engineering/design-reviewer/SKILL.md) | Compare a design with the implementation and verify changes when authorized. | `SKILL.md` |
| [`worktree-coordinator`](skills/engineering/worktree-coordinator/SKILL.md) | Check overlapping file, line, or symbol claims in a shared worktree. | `scripts/`, `tests/` |
| [`session-coordinator`](skills/engineering/session-coordinator/SKILL.md) | Find the existing project session and distinguish a handoff from completed work. | [Handoff checks](skills/engineering/session-coordinator/references/handoff.md) (Chinese) · `scripts/`, `tests/` |
| [`agent-dispatch-coordinator`](skills/engineering/agent-dispatch-coordinator/SKILL.md) | Check eligibility and model settings, draft a task, and verify the returned work before recording results. | [Dispatch guide (Chinese)](skills/engineering/agent-dispatch-coordinator/references/dispatch.md) · [Task template](skills/engineering/agent-dispatch-coordinator/assets/templates/spec.md) · [Receipt](skills/engineering/agent-dispatch-coordinator/assets/templates/receipt.md) |
| [`open-source-maintainer`](skills/engineering/open-source-maintainer/SKILL.md) | Assess readiness for public release and review documentation, governance, CI, and maintenance. | `SKILL.md` + [Assessment guide (Chinese)](skills/engineering/open-source-maintainer/references/project-assessment.md) |
| [`quality-assurance-coordinator`](skills/engineering/quality-assurance-coordinator/SKILL.md) | Pilot a check for one risk. Measure extra wait and usable results before making it mandatory. | [Principles](skills/engineering/quality-assurance-coordinator/references/quality-model.md) · [Examples](skills/engineering/quality-assurance-coordinator/references/examples.md) · [Coverage](skills/engineering/quality-assurance-coordinator/references/coverage.md) · [PR quality gates](skills/engineering/quality-assurance-coordinator/references/pr-gates.md) (Chinese) · [Run analysis](skills/engineering/quality-assurance-coordinator/references/pr-runs.md) |
| [`engineering-controls-auditor`](skills/engineering/engineering-controls-auditor/SKILL.md) | Audit engineering controls, prioritize gaps, and verify improvements with targeted checks. | `references/`, `assets/` |

### 2. `frontend-qa/` — Frontend quality and performance
| Skill | Purpose | Resources |
| --- | --- | --- |
| [`js-ts-reviewer`](skills/frontend-qa/js-ts-reviewer/SKILL.md) | Review JavaScript and TypeScript types, external inputs, async code, and coupling. | `SKILL.md` |
| [`web-performance-optimizer`](skills/frontend-qa/web-performance-optimizer/SKILL.md) | Measure web performance, isolate a change, and compare the results. | `scripts/`, `references/`, `assets/`, `tests/` |
| [`ui-screenshot-comparator`](skills/frontend-qa/ui-screenshot-comparator/SKILL.md) | Locate visual differences in two screenshots of the same UI state. | `scripts/`, `references/`, `assets/`, `tests/` |

### 3. `git-workflow/` — Git workflows
| Skill | Purpose | Resources |
| --- | --- | --- |
| [`single-commit-rebaser`](skills/git-workflow/single-commit-rebaser/SKILL.md) | Rebase a single commit with a local backup ref and safeguards for uncommitted work. **Manual only.** | `SKILL.md` |
| [`fast-forward-synchronizer`](skills/git-workflow/fast-forward-synchronizer/SKILL.md) | Fast-forward from the configured upstream while preserving local edits. **Manual only.** | `tests/` |
| [`worktree-change-classifier`](skills/git-workflow/worktree-change-classifier/SKILL.md) | Classify staged, conflicting, and uncertain changes read-only. Optionally export NUL-delimited paths. | `scripts/`, `tests/` |

### 4. `writing/` — Writing
| Skill | Purpose | Resources |
| --- | --- | --- |
| [`technical-proposal-writer`](skills/writing/technical-proposal-writer/SKILL.md) | Write and review technical designs, RFCs, ADRs, and implementation plans. | `references/` |
| [`workplace-writer`](skills/writing/workplace-writer/SKILL.md) | Draft concise updates and review comments without sending them. | `SKILL.md` |

### 5. `meta/` — Skill creation and evaluation
| Skill | Purpose | Resources |
| --- | --- | --- |
| [`custom-skill-creator`](skills/meta/custom-skill-creator/SKILL.md) | Turn repeatable processes into portable skills with focused instructions and supporting files. | `references/`, `assets/`, `scripts/`, `requirements.txt` |
| [`skill-evaluator`](skills/meta/skill-evaluator/SKILL.md) | Compare skill versions on matched tasks. Track corrections, rework, cost and recurrence in later use. | [Observations and follow-up](skills/meta/skill-evaluator/references/observations.md) (Chinese) · `scripts/`, `tests/` |

For a missed trigger, false positive, or action beyond scope, use [skill-evaluator (Chinese)](skills/meta/skill-evaluator/SKILL.md) to define the evaluation criteria before comparing versions. Keep evidence local and redact examples before sharing.

## Other installation options

Choose one example. Run with `--dry-run` first. The full catalog and the Git category include the two manual skills. Multiple scan paths can expose duplicates.

```bash
# Link all skills into ~/.agents/skills (flat layout)
./scripts/install.sh

# Link selected categories for multiple clients
./scripts/install.sh --targets agents,claude,codex --category engineering,git-workflow

# Link only the named skills
./scripts/install.sh --targets agents,codex requirements-clarifier complexity-reviewer js-ts-reviewer
```

## Check an installation

For the read-only Python checks, use Python 3.12 and PyYAML 6.0.3 in a virtual environment. Use `python` in place of `python3` if needed. The first command installs a dependency in the active environment.

```bash
python3 -m pip install PyYAML==6.0.3
python3 -B scripts/skill_profiles.py --skill open-source-maintainer --installed "$HOME/.agents/skills"
```

Expect `count` to be 1 with a `version` fingerprint. A missing skill or a version mismatch returns 2. The fingerprint excludes hidden files, cache directories such as `__pycache__`, logs, and symlinks inside the skill. Check the commit, line endings, and local changes before replacing anything. After an interrupted installation, inspect each target and retry only the missing entries.

The [profile list](scripts/skill_profiles.py) includes `personal` (two skills), `engineering`, `coordination`, `frontend`, `governance`, `maintainer`, and `manual-git` (explicit invocation only). The first command lists the skills in two profiles. Run the second only for a directory intended to contain exactly the two `personal` skills from this catalog.

```bash
python3 -B scripts/skill_profiles.py --profile personal --profile engineering
python3 -B scripts/skill_profiles.py --profile personal --installed ~/.agents/skills --exact
```

Repeat either `--skill` or `--profile` to combine selections. Do not mix the two. Omit both to list all skills. `--exact` also rejects extra entries from this catalog, including aliases and copies under previous names. For a **full** installation, `python3 -B scripts/skill_eval.py --installed ~/.agents/skills` compares all 22 versions and prints a routing exercise. These checks leave the installation unchanged.

### Check project skill versions

[Project guidance](AGENTS.md) links to the four pinned skills. Compare local contracts offline with Python 3.12 and PyYAML. No client installation is needed. From a clean Git checkout, export the full catalog to a new file or use `skill-versions.json` from the `skill-versions` artifact of a successful main push. Match its `source_commit` to the trusted run before use.

```bash
python -I -B scripts/skill_contracts.py manifest > skill-versions.json
python -I -B scripts/skill_contracts.py impact .
python -I -B scripts/skill_contracts.py impact --manifest skill-versions.json . .harness/skills.json
```

Pass one or more project roots or contract files. The last example checks this project twice by different routes. Results use 1-based input positions. `aligned` means matching pins, not client loading. For `changed`, review `add`, `update` or `missing_source` before repinning. Restore a `missing_contract` or fix an `invalid` one. Exit 0 means all aligned, 1 means follow-up and 2 means a source or usage error. No downstream code runs or files change.

## Repository layout

```text
personal-skills/
├── README.md
├── README.zh-CN.md
├── docs/
│   ├── skill-naming.md           # Naming conventions
│   ├── install.md                # Pinned installs and recovery
│   ├── admission-gate.md         # Admission requirements
│   ├── control-partition.md      # Protected paths and risk levels
│   ├── connect-sync.md           # Connect, sync and status CLI
│   ├── skill-evals.md            # Behavioral evaluation
│   ├── skills-dedup.md           # Offline ADMIT-02 dedup and reuse kernel
│   ├── skills-learn.md           # Offline experience admission kernel
│   ├── skills-lifecycle.md       # Offline lifecycle governance kernel
│   ├── skills-token-budget.md    # Skill token budget measurements and thresholds
│   └── skills-routing.md         # Routing snapshots, blind scoring and fault localization
├── scripts/
│   ├── skill_eval.py             # Blind selection and version checks
│   ├── skills_routing.py         # Offline routing snapshots, scoring and fault localization
│   ├── skill_profiles.py         # Profiles and installation checks
│   ├── benchmark.py              # Paired CLI benchmarks
│   ├── skills_dedup.py           # Offline ADMIT-02 dedup and reuse kernel
│   ├── skills_lifecycle.py       # Offline lifecycle governance CLI
│   ├── gate.py                   # Skill quality checks
│   ├── meta_gate.py              # PR governance checks
│   ├── skills_cli.py             # Project connect, sync and status CLI
│   ├── skills_learn.py           # Offline experience capture, routing and admission
│   ├── skills_token_budget.py    # Read-only token budget measurements (KR2.2)
│   └── install.sh                # Link all skills, a category, or a selection
├── tests/                       # Gate and installer regression tests
├── .github/workflows/
│   └── skill-gate.yml            # CI workflow
└── skills/
    └── <category>/
        └── <skill-name>/
            ├── SKILL.md          # Required metadata and instructions
            ├── references/       # Optional guides and checklists
            ├── scripts/          # Optional scripts and tests
            └── assets/           # Optional templates and assets
```

## Quality checks

Use Bash, Python 3.12, and Node.js 22. In a clean virtual environment with a trusted checkout, run the following from the repository root.

```bash
python3 -m pip install PyYAML==6.0.3 -r skills/frontend-qa/ui-screenshot-comparator/requirements.lock.txt
python3 -B scripts/gate.py --strict --jobs 2 --timings
```

The strict gate checks structure, sensitive patterns, script syntax, CLI smoke tests, and Python and Node.js tests inside skills. CI records timings with two workers. Repository tests, installer tests, and skill Bash tests run separately. For a PR, check the diff with the **base revision** of the meta-gate before running candidate code, and verify the merge preview. [Local setup (Chinese)](docs/admission-gate.md#三本地运行门禁) · [Base check (Chinese)](docs/admission-gate.md#pr-基线复验) · [Tested revision (Chinese)](docs/admission-gate.md#核对实际测试版本) · [Full checks (Chinese)](docs/admission-gate.md#完整质量检查)

For private patterns, add one regular expression per line to the ignored file `.gate-denylist.local.txt` at the repository root. The gate reads it locally.

The offline [experience admission kernel (Chinese)](docs/skills-learn.md) (`scripts/skills_learn.py`) covers synthetic capture, deduplication, general/project routing, handoff, five-criterion admission, marker redaction and export scanning. Run its regression tests with `python -B -m unittest discover -s tests -p 'test_skills_learn.py'`. It reads only explicit manifests and never scans real sessions, clients or installations; real-session acceptance remains open.

## Evaluate behavior

[Evaluation and benchmarks (Chinese)](docs/skill-evals.md) cover blind selection, comparisons without a skill and with two versions, and paired CLI runs. Test in isolation. Score selection, observed loading, and actual behavior separately. Mark unobserved results as unknown.

[Routing snapshots and fault localization (Chinese)](docs/skills-routing.md) describes the offline snapshot manifest, fail-closed blind scoring thresholds, LOOP-01 fault classes and the idempotent false-trigger regression ledger.

- Use `list_active_sessions.sh --read-only` to inspect sessions without reclaiming expired entries.
- Use `bucket.py REPO` for read-only classification. Uncertain paths remain pending review.
- Use `--summary` with the screenshot comparator for a short result and full report fingerprint. The tool still writes the full set of artifacts.
- For authorized task records, use `evidence.py stats --paired-only`. Exclude defect replays from real-task counts.
- Use `scripts/skills_dedup.py` offline on synthetic manifests for synonym merge, same-name scope separation and existing-step extension; see [dedup and reuse (Chinese)](docs/skills-dedup.md).
- [Lifecycle governance (Chinese)](docs/skills-lifecycle.md) covers offline candidate regression blocking, isolated comparisons, distribution status, recurrence handling, and retirement decisions with synthetic data.
- [Skill token budget (Chinese)](docs/skills-token-budget.md) measures resident descriptions, SKILL.md and references with pinned offline tiktoken encodings; `--check` enforces the primary `o200k_base` resident limit and reports `cl100k_base` beside it without mixing encodings.

## Platform notes

Use Python 3.12 for the [locked screenshot dependencies](skills/frontend-qa/ui-screenshot-comparator/requirements.lock.txt). The pinned SciPy version requires at least 3.12. The table describes tool support, not a CI run on every platform.

| Platform | Quality gate (`scripts/gate.py`) | Symlinks (`scripts/install.sh`) | `ui-screenshot-comparator` | `web-performance-optimizer` | `worktree-coordinator` / `session-coordinator` |
| --- | --- | --- | --- | --- | --- |
| **macOS** | Supported | Supported | Supported (Python 3.11+) | Supported (Node 18+ & Playwright) | Supported |
| **Linux** | Supported | Supported | Supported (Python 3.11+) | Supported (Node 18+ & Playwright) | Supported |
| **Windows (WSL)** | Supported | Supported | Supported | Supported | Supported |
| **Native Windows** | Python gate and Git Bash for shell checks | Requires permission or [use a copy](#copy-without-symlinks) | Supported | Supported | Python `msvcrt` locks for claims, Git Bash for sessions |

## Contributing and security

- Start with the [issues](https://github.com/5102a/personal-skills/issues) and [pull requests](https://github.com/5102a/personal-skills/pulls). For a bug, include a sanitized example, the commit, and expected and actual results. See the [contribution guide (Chinese)](CONTRIBUTING.md) and [code of conduct](CODE_OF_CONDUCT.md).
- Scripts run locally with your permissions. Review the code and inputs first. Keep credentials, private paths, internal domains, and raw logs out of public reports.
- Report vulnerabilities and exposed secrets [privately](SECURITY.md). Security support covers the latest `main` only.

## Credits and license

The debugging, test-first, and review workflows draw on [Matt Pocock’s Skills](https://github.com/mattpocock/skills) and [AI Hero’s task guide](https://www.aihero.dev/skills). This project defines its own permissions, quality gates, and acceptance criteria.

Third-party names and trademarks belong to their owners. References describe compatibility or use and imply no endorsement or affiliation.

[MIT License](LICENSE)
