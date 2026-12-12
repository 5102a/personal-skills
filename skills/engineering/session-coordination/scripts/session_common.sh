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
  local common_dir
  local top
  if common_dir="$(git -C "$cwd" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" && [ "$(basename "$common_dir")" = ".git" ]; then
    basename "$(dirname "$common_dir")"
  elif top="$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null)"; then
    basename "$top"
  else
    basename "$cwd"
  fi
}

validate_path_component() {
  case "$2" in
    ''|.|..|*/*|*\\*|*:*|*$'\n'*|*$'\r'*)
      printf 'error: %s must be a single path component\n' "$1" >&2
      return 1
      ;;
  esac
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

  local tmp_file
  # Prepare the complete record before replacing the previous version.
  tmp_file="$(mktemp "${file}.XXXXXXXX")" || return
  if ! cat >"$tmp_file" <<EOF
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
  then
    rm -f "$tmp_file"
    return 1
  fi
  if ! mv -f "$tmp_file" "$file"; then
    rm -f "$tmp_file"
    return 1
  fi
}

move_stale_session_file() {
  local source_file="$1"
  local target_file="$2"
  local reason="$3"
  local cleaned_at_epoch="$4"
  local expected="$5"
  local claimed_file tmp_file

  mkdir -p "$(dirname "$target_file")" || return 1
  claimed_file="$(mktemp "${source_file}.claimed.XXXXXXXX")" || return 1
  if ! mv -f "$source_file" "$claimed_file" 2>/dev/null; then
    rm -f "$claimed_file"
    [ ! -e "$source_file" ] && return 3
    return 1
  fi

  # A renewed record must survive a cleanup decision made against its old contents.
  if [ "$(cksum <"$claimed_file")" != "$expected" ]; then
    if ln "$claimed_file" "$source_file" 2>/dev/null; then
      rm -f "$claimed_file"
      return 3
    fi
    printf 'Session changed during cleanup. Preserved record: %s\n' "$claimed_file" >&2
    return 1
  fi

  if tmp_file="$(mktemp "${target_file%.md}.XXXXXXXX")"; then
    if [ -e "$target_file" ] || [ -L "$target_file" ]; then
      target_file="$tmp_file.md"
    fi
    if {
      cat "$claimed_file" &&
      printf '%s\n' "- stale_reason: $reason" "- cleaned_at_epoch: $cleaned_at_epoch" "- cleaned_at: $(format_timestamp "$cleaned_at_epoch")"
    } >"$tmp_file" && mv "$tmp_file" "$target_file"; then
      rm -f "$claimed_file"
      return
    fi
    rm -f "$tmp_file"
  fi

  if ln "$claimed_file" "$source_file" 2>/dev/null; then
    rm -f "$claimed_file"
  else
    printf 'Archive failed. Preserved record: %s\n' "$claimed_file" >&2
  fi
  return 1
}
