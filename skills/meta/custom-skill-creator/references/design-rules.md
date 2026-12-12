# Custom Skill Design Rules

## Layering

Use a single skill for narrow tasks. Use a skill family when the target includes reusable layers:

- L1 atom: one indivisible action.
- L2 flow: a small closed loop composed from atoms.
- L3 goal: routes a user goal through flows.

Dependency direction:

- L3 uses L2.
- L2 uses L1.
- L1 uses scripts, tools, source files, or APIs.

## Progressive Disclosure

Keep `SKILL.md` short. It should tell the agent when to use the skill, what not to do, how to route, and what to load next.

Load references only when needed:

- `contracts`: when composing or enforcing boundaries
- `state-model`: when deciding what to skip or run
- `pipeline-gates`: before multi-step, costly, mutating, or ambiguous tasks
- `output-format`: before final response
- target-specific facts: only when the target skill intentionally depends on a concrete context

## Instruction Audit

Check what the client actually loads on every request, on selection, and on demand. Report recurring cost separately from occasional reads. Use text length as a proxy only when token counts are unavailable.

- For each suspect instruction, name a decision or failure it affects. Keep essential routing and safety boundaries visible before action. Move rare details behind a specific cue and a working link.
- In isolated copies, remove or relocate one rule at a time. Compare the same task, near miss, and failure case with and without it. Check decisions, side effects, and extra lookups. Keep safeguards even if a small sample never exercises them.
- Start fresh sessions without author hints. Test explicit invocation for execution and unnamed requests for automatic selection separately. Verify the loaded version and whether the agent finds needed references in time. Report unsupported or unobserved paths as unverified.

## Execution Split

Use scripts for repeatable or fragile operations. `SKILL.md` should point to scripts and explain how to interpret output.

Prefer:

- `scripts/check_*.py` for read-only checks
- `scripts/verify_*.py` for validation
- `scripts/*_apply.sh` or explicit `--apply` for mutating shell actions

## Output Stability

Stable user-facing formats belong in `assets/templates/`.

Expression style and required sections belong in `references/output-format.md`.

## Anti-Patterns

- Giant `SKILL.md` with command manuals.
- Project-specific details inside a generic skill.
- Generic skill placed in a context-bound location while claiming context-neutral scope.
- L3 goal directly executing atom details.
- Asking the user for information that is cheap and safe to inspect.
- Running mutating or costly steps before clarification.
- Mentioning a concrete repository, company, product, service, host, dataset, release flow, or prior incident in a generic skill's default rules.
- Reusing a target skill's background assumptions in the creator skill's own templates or validation rules.

## Context Neutrality

Generic skills should describe capability shape, decision rules, validation, and output contracts. They may support context-bound target skills, but they must not assume a default repository, organization, product, service, host, dataset, or workflow.

When a target skill needs concrete context:

- Put stable context in that target skill or its `references/`.
- Mark the context as an explicit dependency.
- Keep reusable scaffolding and validation scripts free of those facts.
