#!/usr/bin/env bash

SESSION_DEFAULT_LEASE_SECONDS="${SESSION_DEFAULT_LEASE_SECONDS:-21600}"
SESSION_PAUSED_LEASE_SECONDS="${SESSION_PAUSED_LEASE_SECONDS:-604800}"

agent_context_root() {
  if [ -n "${AGENT_CONTEXT_HOME:-}" ]; then
    printf '%s\n' "$AGENT_CONTEXT_HOME"
    return 0
  fi
  python3 -c 'from pathlib import Path; print(Path.home() / ".agents")'
}

resolve_project_slug() {
  local cwd="$1"
  local top
  if top="$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null)"; then
    basename "$top"
  else
    basename "$cwd"
  fi
}

normalize_field() {
  printf '%s' "${1:-}" | tr '\n' ' ' | sed 's/[[:space:]]\+/ /g; s/^ //; s/ $//'
}

read_field() {
  local file="$1"
  local key="$2"
  if [ ! -f "$file" ]; then
    return 0
  fi
  sed -n "s/^- ${key}: *//p" "$file" 2>/dev/null | head -n 1
}

current_epoch() {
  date '+%s'
}

format_timestamp() {
  local epoch="${1:-$(current_epoch)}"
  if date -d "@$epoch" '+%Y-%m-%d %H:%M:%S %Z' >/dev/null 2>&1; then
    date -d "@$epoch" '+%Y-%m-%d %H:%M:%S %Z'
  else
    date -r "$epoch" '+%Y-%m-%d %H:%M:%S %Z'
  fi
}

is_non_negative_integer() {
  case "${1:-}" in
    ''|*[!0-9]*)
      return 1
      ;;
    *)
      return 0
      ;;
  esac
}

is_positive_integer() {
  if ! is_non_negative_integer "$1"; then
    return 1
  fi
  [ "${1:-0}" -gt 0 ]
}

default_lease_seconds_for_status() {
  case "${1:-in_progress}" in
    paused)
      printf '%s' "$SESSION_PAUSED_LEASE_SECONDS"
      ;;
    *)
      printf '%s' "$SESSION_DEFAULT_LEASE_SECONDS"
      ;;
  esac
}

session_mtime_epoch() {
  if stat -c '%Y' "$1" >/dev/null 2>&1; then
    stat -c '%Y' "$1"
  else
    stat -f '%m' "$1"
  fi
}

write_session_file() {
  local file="$1"
  local session_id="$2"
  local task="$3"
  local scope="$4"
  local status="$5"
  local conflicts="$6"
  local next_step="$7"
  local created_at_epoch="$8"
  local updated_at_epoch="$9"
  local lease_seconds="${10}"
  local expires_at_epoch="${11}"

  cat >"$file" <<EOF
# Active Session

- session_id: $session_id
- task: $task
- scope: $scope
- status: $status
- conflicts: $conflicts
- next_step: $next_step
- created_at_epoch: $created_at_epoch
- created_at: $(format_timestamp "$created_at_epoch")
- updated_at_epoch: $updated_at_epoch
- updated_at: $(format_timestamp "$updated_at_epoch")
- lease_seconds: $lease_seconds
- expires_at_epoch: $expires_at_epoch
- expires_at: $(format_timestamp "$expires_at_epoch")
EOF
}

move_stale_session_file() {
  local source_file="$1"
  local target_file="$2"
  local reason="$3"
  local cleaned_at_epoch="$4"
  local tmp_file

  if [ ! -f "$source_file" ]; then
    return 0
  fi

  mkdir -p "$(dirname "$target_file")"
  tmp_file="$(mktemp)"
  {
    # Concurrent reapers may have already moved the same stale session file.
    if ! cat "$source_file" 2>/dev/null; then
      rm -f "$tmp_file"
      return 0
    fi
    printf '%s\n' "- stale_reason: $reason"
    printf '%s\n' "- cleaned_at_epoch: $cleaned_at_epoch"
    printf '%s\n' "- cleaned_at: $(format_timestamp "$cleaned_at_epoch")"
  } >"$tmp_file"
  mv "$tmp_file" "$target_file"
  rm -f "$source_file"
}
