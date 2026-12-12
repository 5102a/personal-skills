# Bounded Challenge Protocol

Use this protocol only in Deep mode. Follow the host’s permission and model
limits. When delegation is unavailable, use the checks below locally without
claiming an independent review.

## Brief

Give at most one fresh subagent a task-local brief containing:

- desired outcome and non-goals;
- verified facts with source references;
- explicit user decisions and current recommendations;
- dependency-ordered unresolved questions;
- material risks and missing context.

Do not pass the full conversation, intended final answer, or unrelated project
history. The subagent must not write files, implement, contact the user, or
declare approval.

## Challenge output

Ask for:

1. a missing-boundary or wrong-problem check;
2. failure, recovery, compatibility, and acceptance challenges relevant to the
   stated risk;
3. one provisional answer per unresolved item;
4. evidence, confidence, and the condition that would invalidate each answer;
5. separation of facts from inferred user intent.

## Bound

Use at most one revision pass, and only when new evidence or a concrete
objection could change the decision matrix. Do not hold a multi-agent vote, do
not busy-poll, and do not extend the exchange merely to increase confidence.

The main agent resolves evidence-backed disagreements. Surface only the choices
that still require user intent.
