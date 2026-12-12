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

# Read-only inspection skips expired records without touching either directory.
inspect="$AGENT_CONTEXT_HOME/project-context/check"
mkdir -p "$inspect/active-sessions"
printf '%s\n' '- session_id: stale' '- expires_at_epoch: 1' > "$inspect/active-sessions/stale.md"
printf '%s\r\n' '- session_id: current' '- task:   first: * \ path' '- task: duplicate' \
  '- status: paused' '- updated_at_epoch: 9999999999' '- lease_seconds: 008' > "$inspect/active-sessions/current.md"
printf '%s' '- next_step: no newline' >> "$inspect/active-sessions/current.md"
listing="$(bash "$scripts/list_active_sessions.sh" --read-only check)"
[[ "$listing" == *"count: 1"* && "$listing" != *'stale.md'* ]]
[[ "$listing" == *'task: first: * \ path'* && "$listing" != *duplicate* ]]
[[ "$listing" == *'next_step: no newline'* && "$listing" == *'expires_at: '* ]]
[[ -f "$inspect/active-sessions/stale.md" && ! -e "$inspect/stale-sessions" ]]
listing="$(bash "$scripts/list_active_sessions.sh" --read-only missing)"
[[ "$listing" == *"status: empty"* && ! -e "$AGENT_CONTEXT_HOME/project-context/missing" ]]
listing="$(bash "$scripts/reap_stale_sessions.sh" --project check --grace-seconds 9999999999)"
[[ "$listing" == *'reaped_count: 0'* && -f "$inspect/active-sessions/stale.md" ]]
listing="$(bash "$scripts/list_active_sessions.sh" check)"
[[ "$listing" == *"count: 1"* && -f "$inspect/stale-sessions/stale.md" ]]
[[ ! -e "$inspect/active-sessions/stale.md" ]]

# Even a failed attempt to finish or replace a busy session must preserve it.
mkdir "$inspect/active-sessions/current.md.lock"
before="$(cat "$inspect/active-sessions/current.md")"
if bash "$scripts/finish_active_session.sh" --project check --session-id current; then
  echo "finished session held by another writer" >&2
  exit 1
fi
if bash "$scripts/upsert_active_session.sh" --project check --session-id current --task change; then
  echo "overwrote session held by another writer" >&2
  exit 1
fi
[[ -d "$inspect/active-sessions/current.md.lock" && "$(cat "$inspect/active-sessions/current.md")" == "$before" ]]
rmdir "$inspect/active-sessions/current.md.lock"

# A lease renewed after parsing but before checksumming must remain visible.
printf '%s\n' '- expires_at_epoch: 1' > "$inspect/active-sessions/window.md"
(
  source "$scripts/session_common.sh"
  cksum() {
    printf '%s\n' '- session_id: fresh' '- expires_at_epoch: 9999999999' > "$inspect/active-sessions/window.md"
    command cksum <"$inspect/active-sessions/window.md"
  }
  scan_sessions "$inspect" list > "$temp_dir/view"
)
[[ "$(<"$temp_dir/view")" == *'session_id: fresh'* ]]
[[ -f "$inspect/active-sessions/window.md" && ! -e "$inspect/stale-sessions/window.md" ]]

# A writer can renew after the recheck, just before the archive claim.
late="$inspect/active-sessions/late.md"
printf '%s\n' '- session_id: late' '- expires_at_epoch: 1' > "$late"
(
  source "$scripts/session_common.sh"
  mv() {
    if [[ "$*" == *late.md.claimed* ]]; then
      printf '%s\n' '- session_id: late' '- task: late renewal' '- expires_at_epoch: 9999999999' > "$late"
    fi
    command mv "$@"
  }
  scan_sessions "$inspect" list > "$temp_dir/late-view"
)
[[ -f "$late" && ! -e "$inspect/stale-sessions/late.md" ]]
[[ "$(<"$temp_dir/late-view")" == *'task: late renewal'* ]] || { echo 'lost renewed session in list' >&2; exit 1; }

# A tab left by an older writer is still field whitespace, not a missing lease.
printf '%s\n' '- updated_at_epoch: 1' $'- expires_at_epoch:\t2999999999\t' > "$inspect/active-sessions/tab.md"
listing="$(bash "$scripts/reap_stale_sessions.sh" --project check --dry-run)"
[[ "$listing" == *'reaped_count: 0'* ]] || { echo 'misread tab-prefixed expiry' >&2; exit 1; }

# A regular active record needs no field-extraction processes or checksums.
(
  unset AGENT_CONTEXT_HOME
  export HOME="$temp_dir/home"
  mkdir -p "$HOME/.agents/project-context/fast/active-sessions"
  printf '%s\n' '- task: visible' '- expires_at_epoch: 9999999999' '- expires_at: future' \
    > "$HOME/.agents/project-context/fast/active-sessions/fast.md"
  if (( BASH_VERSINFO[0] >= 5 )); then
    PATH="$temp_dir/no-tools"
  fi
  set -- fast
  source "$scripts/list_active_sessions.sh" > "$temp_dir/fast"
  [[ "$(<"$temp_dir/fast")" == *'task: visible'* ]]
)
