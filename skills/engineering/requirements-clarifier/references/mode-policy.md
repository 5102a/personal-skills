# Requirements Clarification Mode Policy

Select the lowest-cost mode that can safely resolve the ambiguity. Mode is an
internal routing decision; do not ask the user to choose it unless they
explicitly request a particular review style.

## Authority in every mode

The requester or decision maker can correct work in progress, freeze dispatch,
or revoke authority at any time. Apply the change immediately. Stop affected
actions on revocation and retain the original instruction and its withdrawal
for audit. A freeze blocks new assignments.

Before relying on memory, check three things:

- **Source** — distinguish the decision maker's words from another person's
  request or a model inference.
- **Scope** — match the project and the specific item, even for identical names.
- **Time** — check the effective version against later corrections and withdrawals.

History, preferences, earlier chats and inferences never grant fresh permission.
If a condition is ambiguous, pause the affected action for a human decision.
For example, a past preference to share drafts and a suggestion to “include
the usual group” do not authorize sending this draft to inferred recipients.

## Fast

Use when there are zero or one root decisions and none of the Deep triggers
apply. Typical cases are a clear requirement with one missing boundary, a
single reversible design choice, or a request whose facts already determine the
answer.

Do not spawn a subagent. Inspect scoped evidence, recommend the answer, and use
the zero-decision exit when no user choice remains.

## Standard

Use for two to five independent decisions in the same dependency layer, or for
moderate ambiguity that can be resolved from scoped facts and explicit user
priorities. Build one compact decision batch. Do not serialize independent
items into separate turns.

Standard remains main-agent-only by default. Escalate to Deep instead of adding
ad hoc review agents when a Deep trigger appears.

## Deep

Use when any of these is true:

- current evidence or prior decisions conflict;
- terminology crosses real domain or ownership boundaries;
- migration, compatibility, permissions, identity, sensitive data, or
  production recovery is affected;
- options produce materially different user experience or high rollback cost;
- more than five decisions remain and their dependencies cannot be safely
  collapsed;
- one Standard review failed to converge because new material uncertainty was
  exposed.

When authorized and available, use at most one fresh subagent for an independent challenge. A second agent is
not another vote and is not needed. Follow the bounded protocol in
`challenge-protocol.md`.

## Mode transitions

- Downgrade immediately when evidence eliminates the risk trigger.
- Upgrade only when a newly observed fact satisfies a Deep trigger.
- Never repeat the full review after a partial user correction; recompute only
  the changed decision and its downstream dependents.
- An explicit strict one-by-one request controls presentation, not evidence
  gathering or agent count.

## Interaction budget

- **Fast**: zero-decision exit or one question turn.
- **Standard**: one decision batch; after a partial correction, return only the
  changed item and invalidated dependents.
- **Deep**: at most two dependency-ordered decision batches and one bounded
  challenge revision.

Exceed the default budget only when new evidence exposes a material decision
that was not knowable earlier. State that reason instead of silently reopening
the whole review.
