#!/usr/bin/env bash
set -euo pipefail

scripts="$(cd "$(dirname "$0")/../scripts" && pwd)"
temp_root="$(cd "${TMPDIR:-/tmp}" && pwd -P)"
fixture="$(mktemp -d "$temp_root/claim-check.XXXXXXXX")"
[[ "$(cd "$fixture" && pwd -P)" == "$temp_root"/claim-check.* ]]
trap 'rm -rf -- "$fixture"' EXIT
while IFS= read -r key; do unset "$key"; done < <(compgen -v GIT_)
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
export AGENT_CONTEXT_HOME="$fixture/context"
git init -q "$fixture/repo"
cd "$fixture/repo"
printf 'original\n' > 'file with spaces.txt'
bash "$scripts/agent-collab-claim" --session-id owner "file with spaces.txt"
result=0
bash "$scripts/agent-collab-claim" --session-id other "file with spaces.txt" || result=$?
[[ "$result" == 2 ]]
status="$(bash "$scripts/agent-collab-status")"
[[ "$status" == *owner* && "$status" == *"file with spaces.txt"* ]]
owned="$(bash "$scripts/agent-collab-test-preflight" --session-id owner)"
[[ "$owned" == *"attribution: owned-or-clean"* ]]
mixed="$(bash "$scripts/agent-collab-test-preflight" --session-id other)"
[[ "$mixed" == *"attribution: mixed-worktree"* ]]
bash "$scripts/agent-collab-release" --session-id owner
bash "$scripts/agent-collab-claim" --session-id other "file with spaces.txt"
bash "$scripts/agent-collab-release" --session-id other
[[ "$(<"file with spaces.txt")" == original ]]
