# Frontend Performance Optimization Report

## Status

- Result: `<success | budget_exhausted | blocked | already_meets_goal>`
- Best commit: `<sha>`
- Environment: `<local-prod | staging | canary | prod>`
- Browser / viewport / network: `<fingerprint>`

## Goals

| Metric / path | Goal | Baseline | Final | Samples | Verdict |
|---|---:|---:|---:|---:|---|
| `<metric>` | `<target>` | `<value>` | `<value>` | `<N, median/P75>` | `<pass/fail>` |

## Iterations

| Round | Bottleneck and evidence | Change | Gain | Commit | Verdict |
|---:|---|---|---:|---|---|
| `<n>` | `<evidence>` | `<change>` | `<delta>` | `<sha>` | `<kept/reverted>` |

## Gates

- Functional: `<pass/fail + evidence>`
- Performance: `<pass/fail + evidence>`
- Build/type/unit: `<pass/fail + commands>`
- Initial/async chunk and lazy boundary diff: `<pass/fail>`
- Dark mode/i18n/telemetry/CORS: `<pass/fail/not applicable>`

## Remaining Risk

- `<unverified item or remaining opportunity>`

## Rollback

- `git revert <sha>`

## State

Attach or include the final `state.json`; do not replace measured values with estimates.
