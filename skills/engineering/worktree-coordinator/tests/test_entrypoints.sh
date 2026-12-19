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

# Regression: a broken WindowsApps-style python3 stub (exit 49) or non-Python-3
# shim earlier on PATH must fall back to a working Python 3 interpreter.
fakebin="$fixture/fakebin"
mkdir -p "$fakebin"
cat > "$fakebin/python3" <<'EOF'
#!/usr/bin/env bash
echo "Python was not found" >&2
exit 49
EOF
chmod +x "$fakebin/python3"
stub_status="$(PATH="$fakebin:$PATH" bash "$scripts/agent-collab-status")"
[[ "$stub_status" == *"active_sessions: 0"* || "$stub_status" == *"sessions:"* || -n "$stub_status" ]]
PATH="$fakebin:$PATH" bash "$scripts/agent-collab-claim" --session-id fallback-owner "file with spaces.txt"
fallback_owned="$(PATH="$fakebin:$PATH" bash "$scripts/agent-collab-test-preflight" --session-id fallback-owner)"
[[ "$fallback_owned" == *"attribution: owned-or-clean"* ]]
PATH="$fakebin:$PATH" bash "$scripts/agent-collab-release" --session-id fallback-owner

# Regression: when no working Python 3 exists on PATH, fail cleanly with 127 (not 49).
missing_rc=0
PATH="$fakebin" bash "$scripts/agent-collab-status" >/dev/null 2>&1 || missing_rc=$?
[[ "$missing_rc" == 127 ]]
