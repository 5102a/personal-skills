# Custom Skill Creation Gates

## Inversion Gate

Before creating or modifying a skill, identify:

- target users and trigger phrases
- whether the skill is context-neutral or intentionally context-bound
- where the skill should live: global skill root, project-local skill root, or another explicit location
- whether it should be single skill or layered family
- expected input and output artifacts
- operations that mutate files, external systems, services, data stores, or git state
- whether repeatable execution should be scripted
- any concrete context the target skill truly requires, such as a repository, product, service, host, API, dataset, team convention, or historical incident

Ask the user only when missing information affects scope, risk, cost, or placement. Otherwise inspect existing files and choose a conservative design.

## Stage Gates

- `scope`: use/do-not-use boundaries are clear
- `design`: layer model and directory structure are selected
- `assets`: templates are present for stable output
- `references`: rules are separated from trigger logic
- `scripts`: repeatable execution is script-backed
- `validation`: frontmatter, layout, and anti-pattern checks pass

## Confirmation Gates

Require explicit confirmation before:

- deleting an existing skill
- replacing a global skill
- moving context-bound logic into a global or context-neutral skill
- adding scripts that mutate external services or git state
- baking concrete repository, product, service, host, team, or incident facts into a generic skill

## Final Check

Run `scripts/validate_skill.py <skill-dir>` and summarize failures before claiming completion.
