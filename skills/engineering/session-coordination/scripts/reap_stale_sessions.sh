#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$SCRIPT_DIR/session_common.sh"

AGENT_CONTEXT_ROOT="$(agent_context_root)"
PROJECT_SLUG="${PROJECT_SLUG:-}"
WORKDIR_INPUT="${WORKDIR_INPUT:-$PWD}"
DRY_RUN=0
QUIET=0
ALL_PROJECTS=0
GRACE_SECONDS=0

usage() {
  cat <<'EOF'
用法：
  bash reap_stale_sessions.sh [选项]

选项：
  --project       指定 project-slug
  --workdir       指定工作目录，用于推导 project-slug
  --all-projects  扫描所有项目目录
  --grace-seconds 过期后的额外宽限秒数，默认 0
  --dry-run       只打印将被清理的文件，不实际移动
  --quiet         安静模式，只返回退出码
  -h, --help      显示帮助
EOF
}

collect_project_dirs() {
  if [ "$ALL_PROJECTS" -eq 1 ]; then
    if [ -d "$AGENT_CONTEXT_ROOT/project-context" ]; then
      find "$AGENT_CONTEXT_ROOT/project-context" -mindepth 1 -maxdepth 1 -type d ! -name templates | sort
    fi
    return 0
  fi

  printf '%s\n' "$AGENT_CONTEXT_ROOT/project-context/$PROJECT_SLUG"
}

reap_project() {
  local project_dir="$1"
  local project_slug
  local active_dir
  local stale_dir
  local reaped_count=0
  local now_epoch
  local files
  local file

  project_slug="$(basename "$project_dir")"
  active_dir="$project_dir/active-sessions"
  stale_dir="$project_dir/stale-sessions"
  now_epoch="$(current_epoch)"

  if [ ! -d "$active_dir" ]; then
    if [ "$QUIET" -eq 0 ]; then
      printf 'project_slug: %s\n' "$project_slug"
      printf 'active_dir: %s\n' "$active_dir"
      printf 'stale_dir: %s\n' "$stale_dir"
      printf 'status: empty\n'
      printf 'message: 当前没有活跃会话目录\n'
    fi
    return 0
  fi

  shopt -s nullglob
  files=("$active_dir"/*.md)
  shopt -u nullglob

  if [ "${#files[@]}" -eq 0 ]; then
    if [ "$QUIET" -eq 0 ]; then
      printf 'project_slug: %s\n' "$project_slug"
      printf 'active_dir: %s\n' "$active_dir"
      printf 'stale_dir: %s\n' "$stale_dir"
      printf 'status: empty\n'
      printf 'message: 当前没有可清理的活跃会话\n'
    fi
    return 0
  fi

  if [ "$QUIET" -eq 0 ]; then
    printf 'project_slug: %s\n' "$project_slug"
    printf 'active_dir: %s\n' "$active_dir"
    printf 'stale_dir: %s\n' "$stale_dir"
  fi

  for file in "${files[@]}"; do
    local session_id
    local status
    local lease_seconds
    local expires_at_epoch
    local updated_at_epoch
    local fallback_epoch
    local effective_expires_at_epoch
    local stale_file
    local revision move_result

    revision="$(cksum 2>/dev/null <"$file")" || continue

    session_id="$(normalize_field "$(read_field "$file" "session_id")")"
    status="$(normalize_field "$(read_field "$file" "status")")"
    lease_seconds="$(normalize_field "$(read_field "$file" "lease_seconds")")"
    expires_at_epoch="$(normalize_field "$(read_field "$file" "expires_at_epoch")")"
    updated_at_epoch="$(normalize_field "$(read_field "$file" "updated_at_epoch")")"

    if ! is_positive_integer "$lease_seconds"; then
      lease_seconds="$(default_lease_seconds_for_status "$status")"
    fi

    if is_non_negative_integer "$expires_at_epoch"; then
      effective_expires_at_epoch="$expires_at_epoch"
    else
      if is_non_negative_integer "$updated_at_epoch"; then
        fallback_epoch="$updated_at_epoch"
      else
        fallback_epoch="$(session_mtime_epoch "$file")"
      fi
      effective_expires_at_epoch="$((fallback_epoch + lease_seconds))"
    fi

    if [ "$now_epoch" -lt "$((effective_expires_at_epoch + GRACE_SECONDS))" ]; then
      continue
    fi

    stale_file="$stale_dir/$(basename "$file")"

    if [ "$DRY_RUN" -eq 0 ]; then
      move_result=0
      move_stale_session_file "$file" "$stale_file" "lease_expired" "$now_epoch" "$revision" || move_result=$?
      [ "$move_result" -ne 3 ] || continue
      [ "$move_result" -eq 0 ] || return "$move_result"
    fi

    reaped_count="$((reaped_count + 1))"
    if [ "$QUIET" -eq 0 ]; then
      printf '\n[%s]\n' "$(basename "$file")"
      printf 'session_id: %s\n' "$session_id"
      printf 'status: %s\n' "${status:-unknown}"
      printf 'expires_at: %s\n' "$(format_timestamp "$effective_expires_at_epoch")"
      printf 'action: %s\n' "$([ "$DRY_RUN" -eq 1 ] && printf 'would_move_to_stale' || printf 'moved_to_stale')"
    fi
  done

  if [ "$QUIET" -eq 0 ]; then
    printf '\nreaped_count: %s\n' "$reaped_count"
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    --project)
      PROJECT_SLUG="${2:-}"
      shift 2
      ;;
    --workdir)
      WORKDIR_INPUT="${2:-}"
      shift 2
      ;;
    --all-projects)
      ALL_PROJECTS=1
      shift
      ;;
    --grace-seconds)
      GRACE_SECONDS="${2:-}"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --quiet)
      QUIET=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf 'unknown argument: %s\n' "$1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if ! is_non_negative_integer "$GRACE_SECONDS"; then
  printf 'error: --grace-seconds must be a non-negative integer\n' >&2
  exit 1
fi

if [ "$ALL_PROJECTS" -eq 0 ]; then
  if [ -z "$PROJECT_SLUG" ]; then
    PROJECT_SLUG="$(resolve_project_slug "$WORKDIR_INPUT")"
  fi
  validate_path_component project "$PROJECT_SLUG"
fi

while IFS= read -r project_dir; do
  [ -n "$project_dir" ] || continue
  reap_project "$project_dir"
  if [ "$QUIET" -eq 0 ] && [ "$ALL_PROJECTS" -eq 1 ]; then
    printf '\n'
  fi
done < <(collect_project_dirs)
