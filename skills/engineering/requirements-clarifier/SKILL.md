---
name: requirements-clarifier
description: 实现前压测需求或方案、质疑假设、澄清未决取舍。已定结论写文档另选。
---

# 需求澄清

## Outcome

Turn ambiguity into the smallest set of real user decisions. Inspect cheap facts,
reuse explicit prior decisions, recommend safe defaults, and stop asking once no
unresolved choice can change the outcome.

Do not write files or implement during clarification-only work. Enter documentation mode
only when the user explicitly asks to create or update documentation and has
confirmed the decisions that affect it.

## Choose the lightest mode

Choose the lightest mode below. Read [mode-policy.md](references/mode-policy.md)
for ambiguous classifications or a Deep review.

- Use **Fast** for zero or one low-risk root decision with clear evidence. Do
  not create a subagent.
- Use **Standard** for two to five same-layer decisions or moderate ambiguity.
  Resolve them locally unless a Deep trigger appears.
- Use **Deep** only for conflicting evidence, cross-domain terminology,
  migration, permissions, sensitive data, materially different UX, high
  rollback cost, or more than five dependent decisions. Use at most one fresh
  challenge subagent.

Honor an explicit request for strict one-by-one alignment, but never infer that
preference from a short acknowledgment such as “好的”.

## Run the alignment

1. State the object, desired observable outcome, and meaningful non-goals.
2. Inspect only the code, docs, configuration, logs, prior decisions, or runtime
   state needed to resolve the current ambiguity.
3. Build a dependency-ordered decision matrix. For every item, distinguish:
   verified fact, explicit prior decision, reversible default, recommendation,
   missing context, or evidence conflict.
4. Pre-confirm facts, prior decisions, and reversible low-risk defaults. Never
   convert them into approval questions.
5. If Deep mode applies, read
   [challenge-protocol.md](references/challenge-protocol.md) and use its bounded
   challenge only when delegation is available and authorized. Otherwise
   test the strongest contrary case locally and mark the review as local.
   Fast and Standard do not pay this cost by default.
6. When questions remain, use [output-contract.md](references/output-contract.md). Show only the
   unresolved decisions that can change product behavior, user experience,
   permissions, data, compatibility, cost, rollback, or acceptance.
7. After approval, summarize the shared understanding once. Do not ask for a
   second approval of the same content.

Use the zero-decision exit when the evidence and existing authority already
determine the outcome: state that no user decision remains and whether the next
requested action is safe to begin.

## Embedded use

When another workflow invokes this skill, remain a semantic helper rather than a
second orchestrator:

- Return the decision matrix to the caller responsible for user communication.
- Do not create a second state store, ledger, ticket, requirement, or approval
  channel.
- Respect the caller's mutation and authority boundaries.
- Reuse decisions already confirmed by the caller; do not ask them again.
- Let the caller decide whether to continue after alignment.

## Challenge only material uncertainty

Challenge fuzzy outcomes, overloaded terms, hidden state transitions,
ownership, failure and recovery behavior, compatibility, permissions, data,
observability, rollback, and unverifiable acceptance criteria.

Do not expand clarification into a general architecture review. Do not enumerate
implementation choices that do not change an observable result. Analogy may
suggest a question but never proves a decision.

### Resolve overloaded terms

Check the relevant domain's existing `GLOSSARY.md`, `CONTEXT.md`, or equivalent
against actual usage. If one name has several meanings, qualify each by its
domain and owner. Test each definition with an example and a close counterexample.
For example, billing may treat a captured payment as complete and exclude a
card authorization. Fulfillment may still require delivery. Identify which event
each side sends or accepts across that boundary. Ask only if the distinction changes an unresolved decision.

## Documentation mode

If documentation was explicitly requested, first name the exact files and wait
until all material decisions affecting them are confirmed. Write only the
requested artifacts:

- reuse the existing glossary or context file for confirmed domain language;
- keep behavior and acceptance in the relevant Spec;
- create an ADR only for a hard-to-reverse, surprising tradeoff;
- do not create scratch ledgers, duplicate plans, tickets, or changelogs.

## Stop rules

Stop and return the compact review when the next action would mutate files or
external state, when the decision matrix is complete, or when remaining
uncertainty genuinely requires user intent.

Silence is not approval. A subagent agreement is not approval. Already confirmed
behavior is not a new decision.

## Do Not Use When

- The request is a clear, localized, reversible task with no material ambiguity.
- The user already answered every material decision and asked to implement directly.
- The task is purely factual Q&A or read-only lookup with no design tradeoffs.

## Verification before returning

- Verified facts, prior decisions, and reversible defaults are not turned into questions.
- Every remaining question materially changes observable behavior, risk, cost, or acceptance.
- No files or external state were mutated during clarification-only work.
