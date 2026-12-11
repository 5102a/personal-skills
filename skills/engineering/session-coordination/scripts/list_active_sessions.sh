#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REAPER_SCRIPT="$SCRIPT_DIR/reap_stale_sessions.sh"
COMMON_SCRIPT="$SCRIPT_DIR/session_common.sh"

if [ -f "$COMMON_SCRIPT" ]; then
  # 复用同一套字段解析和租约规则，兼容旧格式会话文件。
  source "$COMMON_SCRIPT"
else
  resolve_project_slug() {
    local cwd="$1"
    local top
    if top="$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null)"; then
      basename "$top"
    else
      basename "$cwd"
    fi
  }

  read_field() {
    local file="$1"
    local key="$2"
    sed -n "s/^- ${key}: *//p" "$file" | head -n 1
  }

  agent_context_root() {
    if [ -n "${AGENT_CONTEXT_HOME:-}" ]; then
      printf '%s\n' "$AGENT_CONTEXT_HOME"
      return 0
    fi
    python3 -c 'from pathlib import Path; print(Path.home() / ".agents")'
  }
fi

AGENT_CONTEXT_ROOT="$(agent_context_root)"
PROJECT_SLUG="${1:-}"
WORKDIR_INPUT="${2:-$PWD}"

if [ -z "$PROJECT_SLUG" ]; then
  PROJECT_SLUG="$(resolve_project_slug "$WORKDIR_INPUT")"
fi

if [ -x "$REAPER_SCRIPT" ]; then
  "$REAPER_SCRIPT" --project "$PROJECT_SLUG" --workdir "$WORKDIR_INPUT" --quiet
fi

ACTIVE_DIR="$AGENT_CONTEXT_ROOT/project-context/$PROJECT_SLUG/active-sessions"

printf 'project_slug: %s\n' "$PROJECT_SLUG"
printf 'active_dir: %s\n' "$ACTIVE_DIR"

if [ ! -d "$ACTIVE_DIR" ]; then
  printf 'status: empty\n'
  printf 'message: 当前没有已登记的活跃会话目录\n'
  exit 0
fi

shopt -s nullglob
files=("$ACTIVE_DIR"/*.md)
shopt -u nullglob

if [ "${#files[@]}" -eq 0 ]; then
  printf 'status: empty\n'
  printf 'message: 当前没有已登记的活跃会话\n'
  exit 0
fi

printf 'status: ok\n'
printf 'count: %s\n' "${#files[@]}"

for file in "${files[@]}"; do
  expires_at="$(read_field "$file" "expires_at")"
  if [ -z "$expires_at" ] && [ -f "$COMMON_SCRIPT" ]; then
    status_value="$(normalize_field "$(read_field "$file" "status")")"
    lease_seconds="$(normalize_field "$(read_field "$file" "lease_seconds")")"
    updated_at_epoch="$(normalize_field "$(read_field "$file" "updated_at_epoch")")"

    if ! is_positive_integer "$lease_seconds"; then
      lease_seconds="$(default_lease_seconds_for_status "$status_value")"
    fi
    if is_non_negative_integer "$updated_at_epoch"; then
      expires_at="$(format_timestamp "$((updated_at_epoch + lease_seconds))")"
    else
      expires_at="$(format_timestamp "$(( $(session_mtime_epoch "$file") + lease_seconds ))")"
    fi
  fi

  printf '\n[%s]\n' "$(basename "$file")"
  printf 'session_id: %s\n' "$(read_field "$file" "session_id")"
  printf 'task: %s\n' "$(read_field "$file" "task")"
  printf 'scope: %s\n' "$(read_field "$file" "scope")"
  printf 'status: %s\n' "$(read_field "$file" "status")"
  printf 'conflicts: %s\n' "$(read_field "$file" "conflicts")"
  printf 'next_step: %s\n' "$(read_field "$file" "next_step")"
  printf 'updated_at: %s\n' "$(read_field "$file" "updated_at")"
  printf 'expires_at: %s\n' "$expires_at"
done
