#!/usr/bin/env bash
set -euo pipefail
scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")/../scripts" && pwd)"
temp_root="$(cd "${TMPDIR:-/tmp}" && pwd -P)"
temp_dir="$(mktemp -d "$temp_root/session-test.XXXXXXXX")"
[[ "$(cd "$temp_dir" && pwd -P)" == "$temp_root"/session-test.* ]]
trap 'rm -rf -- "$temp_dir"' EXIT
while IFS= read -r variable; do
  unset "$variable"
done < <(compgen -v GIT_)
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
export AGENT_CONTEXT_HOME="$temp_dir/context"
git init -q "$temp_dir/repo"
git -C "$temp_dir/repo" -c user.name=Fixture -c user.email=test@example.invalid -c commit.gpgsign=false commit --allow-empty -qm initial
git -C "$temp_dir/repo" worktree add -qb fixture "$temp_dir/linked"
bash "$scripts/upsert_active_session.sh" --workdir "$temp_dir/repo" --task "fixture task" --session-id trial
listing="$(bash "$scripts/list_active_sessions.sh" "" "$temp_dir/linked")"
[[ "$listing" == *"task: fixture task"* ]] || { echo "linked worktree cannot see session" >&2; exit 1; }
bash "$scripts/finish_active_session.sh" --workdir "$temp_dir/linked" --status paused --session-id trial
listing="$(bash "$scripts/list_active_sessions.sh" "" "$temp_dir/repo")"
[[ "$listing" == *"status: paused"* ]]
bash "$scripts/finish_active_session.sh" --workdir "$temp_dir/linked" --session-id trial
listing="$(bash "$scripts/list_active_sessions.sh" "" "$temp_dir/repo")"
[[ "$listing" == *"status: empty"* ]]
printf 'keep\n' > "$AGENT_CONTEXT_HOME/project-context/outside.md"
if bash "$scripts/upsert_active_session.sh" --project repo --session-id ../../outside --task overwrite; then
  echo "out-of-scope session ID was accepted" >&2
  exit 1
fi
[[ "$(cat "$AGENT_CONTEXT_HOME/project-context/outside.md")" == keep ]]
if bash "$scripts/reap_stale_sessions.sh" --project ../outside --dry-run; then
  echo "out-of-scope project was accepted" >&2
  exit 1
fi
active="$AGENT_CONTEXT_HOME/project-context/repo/active-sessions"
stale="$AGENT_CONTEXT_HOME/project-context/repo/stale-sessions"
printf '%s\n' '- session_id: expired' '- expires_at_epoch: 1' > "$active/expired.md"
bash "$scripts/reap_stale_sessions.sh" --project repo --dry-run --quiet
[[ -f "$active/expired.md" && ! -e "$stale/expired.md" ]]
bash "$scripts/reap_stale_sessions.sh" --project repo --quiet
[[ ! -e "$active/expired.md" && -f "$stale/expired.md" ]]

# Wait for a writer to reach the replacement record, then interrupt its write.
before="$(cat "$stale/expired.md")"
cp "$stale/expired.md" "$active/interrupted.md"
(
  source "$scripts/session_common.sh"
  cat() { printf 'partial\n'; return 1; }
  if write_session_file "$active/interrupted.md" interrupted task scope in_progress none next 1 1 1 2; then
    echo "interrupted write reported success" >&2
    exit 1
  fi
)
[[ "$(cat "$active/interrupted.md")" == "$before" ]]

before="$(cat "$stale/expired.md")"
printf '%s\n' '- session_id: expired' '- task: newer lease' '- expires_at_epoch: 1' > "$active/expired.md"
bash "$scripts/reap_stale_sessions.sh" --project repo --quiet
[[ "$(cat "$stale/expired.md")" == "$before" ]]
archives=("$stale"/expired.*.md)
[[ "$(cat "${archives[0]}")" == *"task: newer lease"* ]]

printf '%s\n' '- session_id: race' '- expires_at_epoch: 1' > "$active/race.md"
(
  source "$scripts/session_common.sh"
  revision="$(cksum <"$active/race.md")"
  mv() {
    if [[ "$*" == *race.md.claimed* ]]; then
      printf '%s\n' '- session_id: race' '- task: renewed' '- expires_at_epoch: 9999999999' > "$active/race.md"
    fi
    command mv "$@"
  }
  result=0
  move_stale_session_file "$active/race.md" "$stale/race.md" lease_expired 1 "$revision" || result=$?
  [[ "$result" == 3 ]]
)
[[ -f "$active/race.md" && "$(cat "$active/race.md")" == *"task: renewed"* ]]
