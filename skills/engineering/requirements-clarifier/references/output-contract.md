# Requirements Clarification Output Contract

Lead with the recommended outcome in plain language. Include at most three
essential known boundaries when they help the user decide.

## Evidence and readiness

Tie each key conclusion to a verifiable record and timestamp. Separate verified
scope from gaps, including any missing authority to act. A settled requirement
can still leave execution on hold.

For capability decisions, agree on accuracy and rework thresholds for the core
task. Passing synthetic calibration leaves performance on real cases unknown.
Defer cosmetic and packaging work until both thresholds hold on representative
real cases. Report what was measured and which cases remain untested.

## Zero-decision exit

When verified facts, prior decisions, and safe reversible defaults determine the
result, do not ask for confirmation. State:

- the aligned outcome;
- the one or two boundaries that matter;
- whether the requested next action is safe to begin.

## Decision batch

Present up to five independent decisions from the same dependency layer in one
batch. Use strict one-by-one presentation only when the user explicitly asks
for it or when one answer invalidates every downstream option.

For each genuine decision:

```md
1. **A｜<decision>**
   - 建议：<recommended answer>。
   - 影响：<observable result or hard tradeoff>。
   - 可选：<recommended option> / <real alternative> / 补充上下文。
```

Do not ask for confirmation of verified facts, explicit prior decisions,
established constraints, or reversible implementation defaults. Do not expose
file paths, schemas, commands, or low-level mechanisms unless they change the
choice.

End a non-empty batch with one action:

```md
请一次性决定本批事项：回复“按建议继续”，或只修改对应项，例如 `A 改为……`。
```

If the user changes one item, return only that item and affected downstream
decisions. Never repeat unaffected cards. Silence is never approval.

After approval, provide one short shared-understanding summary: outcome,
boundaries, acceptance, remaining risk, and whether execution may start. Do not
ask the user to approve the summary again.
