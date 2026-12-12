#!/usr/bin/env bash

SESSION_DEFAULT_LEASE_SECONDS="${SESSION_DEFAULT_LEASE_SECONDS:-21600}"
SESSION_PAUSED_LEASE_SECONDS="${SESSION_PAUSED_LEASE_SECONDS:-604800}"

# Git Bash, macOS and Linux all supply a shell home directory. Respect the
# explicit override before consulting it. No interpreter is needed for lookup.
AGENT_CONTEXT_ROOT="${AGENT_CONTEXT_HOME:-${HOME:?HOME or AGENT_CONTEXT_HOME is required}/.agents}"

resolve_project_slug() {
  local cwd="$1" common_dir top
  if common_dir="$(git -C "$cwd" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" && [[ "${common_dir##*/}" == .git ]]; then
    top="${common_dir%/*}"
  elif ! top="$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null)"; then
    top="$cwd"
  fi
  while [[ "$top" == */ && "$top" != / ]]; do top="${top%/}"; done
  printf '%s\n' "${top##*/}"
}

validate_path_component() {
  case "$2" in
    ''|.|..|*/*|*\\*|*:*|*$'\n'*|*$'\r'*)
      printf 'error: %s must be a single path component\n' "$1" >&2
      return 1
      ;;
  esac
}

# Bash 3.2-compatible. Keep the first occurrence of each known key and never
# evaluate field values as shell syntax. Use a single open file per snapshot.
read_session() {
  local file="$1" line key value seen=" "
  record_session_id= record_task= record_scope= record_status=
  record_conflicts= record_next_step= record_created_at_epoch=
  record_updated_at= record_updated_at_epoch= record_lease_seconds=
  record_expires_at= record_expires_at_epoch=
  [[ -f "$file" && ! -L "$file" ]] || return 1
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ "$line" == '- '*:* ]] || continue
    key="${line%%:*}"
    key="${key#- }"
    case "$key" in
      session_id|task|scope|status|conflicts|next_step|created_at_epoch|updated_at|updated_at_epoch|lease_seconds|expires_at|expires_at_epoch) ;;
      *) continue ;;
    esac
    [[ "$seen" != *" $key "* ]] || continue
    seen+="$key "
    value="${line#*:}"
    value="${value%$'\r'}"
    case "$key" in
      *_epoch|lease_seconds|status)
        value="${value#"${value%%[![:space:]]*}"}"
        value="${value%"${value##*[![:space:]]}"}"
        ;;
    esac
    printf -v "record_$key" '%s' "${value#"${value%%[! ]*}"}"
  done <"$file"
}

# Collapse whitespace without starting tr and sed for every argument.
normalize_field() {
  local IFS=$' \t\n\r\v\f' word result=""
  local -a words
  read -r -a words <<< "${2//$'\n'/ }"
  for word in "${words[@]+"${words[@]}"}"; do
    result+="${result:+ }$word"
  done
  printf -v "$1" '%s' "$result"
}

set_current_epoch() {
  if [[ -n "${EPOCHSECONDS:-}" && "${BASH_VERSINFO[0]}" -ge 5 ]]; then
    NOW_EPOCH="$EPOCHSECONDS"
  else
    NOW_EPOCH="$(date '+%s')"
  fi
}

format_timestamp() {
  local epoch="$2" formatted
  if (( BASH_VERSINFO[0] > 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] >= 2) )); then
    printf -v "$1" '%(%Y-%m-%d %H:%M:%S %Z)T' "$((10#$epoch))"
  else
    formatted="$(date -r "$epoch" '+%Y-%m-%d %H:%M:%S %Z' 2>/dev/null ||
      date -d "@$epoch" '+%Y-%m-%d %H:%M:%S %Z')" || return 1
    printf -v "$1" '%s' "$formatted"
  fi
}

is_non_negative_integer() {
  [[ ${#1} -le 18 ]] || return 1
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
  stat -c '%Y' "$1" 2>/dev/null || stat -f '%m' "$1"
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

  local tmp_file created_at updated_at expires_at
  format_timestamp created_at "$created_at_epoch" || return 1
  format_timestamp updated_at "$updated_at_epoch" || return 1
  format_timestamp expires_at "$expires_at_epoch" || return 1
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
- created_at: $created_at
- updated_at_epoch: $updated_at_epoch
- updated_at: $updated_at
- lease_seconds: $lease_seconds
- expires_at_epoch: $expires_at_epoch
- expires_at: $expires_at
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
  local claimed_file tmp_file cleaned_at
  format_timestamp cleaned_at "$cleaned_at_epoch" || return 1

  mkdir -p "${target_file%/*}" || return 1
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
      printf '%s\n' "- stale_reason: $reason" "- cleaned_at_epoch: $cleaned_at_epoch" "- cleaned_at: $cleaned_at"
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

# Serialize update and finish of the same ID. Never steal an existing lock.
lock_session() {
  local lock="$1.lock"
  if ! mkdir "$lock" 2>/dev/null; then
    printf 'Cannot lock session, check for a concurrent writer: %s\n' "$lock" >&2
    return 1
  fi
  SESSION_LOCK="$lock"
  trap 'rmdir "$SESSION_LOCK"' EXIT
}

session_expiry() {
  local file="$1" lease="$record_lease_seconds" updated="$record_updated_at_epoch"
  if is_non_negative_integer "$record_expires_at_epoch"; then
    expiry=$((10#$record_expires_at_epoch))
    return
  fi
  if ! is_positive_integer "$lease"; then
    lease="$(default_lease_seconds_for_status "$record_status")"
    is_positive_integer "$lease" || { printf 'Invalid default lease\n' >&2; return 1; }
  fi
  if ! is_non_negative_integer "$updated"; then
    updated="$(session_mtime_epoch "$file")" || return 1
  fi
  expiry=$((10#$updated + 10#$lease))
}

scan_sessions() {
  local project="$1" mode="$2" grace="${3:-0}" dry_run="${4:-0}"
  local active="$project/active-sessions" stale="$project/stale-sessions"
  local file expiry revision result action row count=0
  local -a files rows=()
  if [[ "$mode" == list || "$mode" == read-only || "$mode" == reap ]]; then
    printf 'project_slug: %s\nactive_dir: %s\n' "${project##*/}" "$active"
    if [[ "$mode" == reap ]]; then
      printf 'stale_dir: %s\n' "$stale"
    fi
  fi
  shopt -s nullglob
  files=("$active"/*.md)
  shopt -u nullglob
  if [[ "${#files[@]}" == 0 ]]; then
    if [[ "$mode" != quiet ]]; then
      printf 'status: empty\n'
      if [[ ! -d "$active" ]]; then
        printf 'message: 当前没有已登记的活跃会话目录\n'
      else
        printf 'message: 当前没有已登记的活跃会话\n'
      fi
    fi
    return 0
  fi

  set_current_epoch
  for file in "${files[@]}"; do
    if ! read_session "$file"; then
      [[ ! -e "$file" ]] && continue
      printf 'Cannot read session: %s\n' "$file" >&2
      return 1
    fi
    session_expiry "$file"
    if (( NOW_EPOCH >= expiry + 10#$grace )); then
      [[ "$mode" != read-only ]] || continue
      action=would_move_to_stale
      if [[ "$dry_run" == 0 ]]; then
        # Only stale candidates pay for a checksum. Re-read after taking it:
        # renewal before the checksum must not authorize moving the new lease.
        revision="$(cksum 2>/dev/null <"$file")" || { [[ ! -e "$file" ]] && continue; return 1; }
        if ! read_session "$file"; then
          [[ ! -e "$file" ]] && continue
          return 1
        fi
        session_expiry "$file"
        if (( NOW_EPOCH >= expiry + 10#$grace )); then
          result=0
          move_stale_session_file "$file" "$stale/${file##*/}" lease_expired "$NOW_EPOCH" "$revision" || result=$?
          if [[ "$result" == 3 ]]; then
            # A renewal restored by the checksum guard still belongs in this
            # listing. Do not retry the archive or count it as a successful move.
            [[ "$mode" == list ]] || continue
            if ! read_session "$file"; then
              [[ ! -e "$file" ]] && continue
              return 1
            fi
            session_expiry "$file"
            (( NOW_EPOCH < expiry + 10#$grace )) || continue
          else
            [[ "$result" == 0 ]] || return "$result"
            action=moved_to_stale
          fi
        fi
      fi
      if (( NOW_EPOCH >= expiry + 10#$grace )); then
        count=$((count + 1))
        if [[ "$mode" == reap ]]; then
          format_timestamp record_expires_at "$expiry"
          printf '\n[%s]\nsession_id: %s\nstatus: %s\nexpires_at: %s\naction: %s\n' \
            "${file##*/}" "$record_session_id" "${record_status:-unknown}" "$record_expires_at" "$action"
        fi
        continue
      fi
    fi
    if [[ "$mode" == list || "$mode" == read-only ]]; then
      if [[ -z "$record_expires_at" ]]; then
        format_timestamp record_expires_at "$expiry"
      fi
      printf -v row '\n[%s]\nsession_id: %s\ntask: %s\nscope: %s\nstatus: %s\nconflicts: %s\nnext_step: %s\nupdated_at: %s\nexpires_at: %s\n' \
        "${file##*/}" "$record_session_id" "$record_task" "$record_scope" "$record_status" \
        "$record_conflicts" "$record_next_step" "$record_updated_at" "$record_expires_at"
      rows+=("$row")
    fi
  done
  case "$mode" in
    list|read-only)
      if [[ "${#rows[@]}" == 0 ]]; then
        printf 'status: empty\nmessage: 当前没有已登记的活跃会话\n'
      else
        printf 'status: ok\ncount: %s\n' "${#rows[@]}"
        printf '%s' "${rows[@]}"
      fi ;;
    reap) printf '\nreaped_count: %s\n' "$count" ;;
  esac
}
