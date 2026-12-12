#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="${BASH_SOURCE[0]%/*}"
[[ "$SCRIPT_DIR" != "${BASH_SOURCE[0]}" ]] || SCRIPT_DIR=.
source "$SCRIPT_DIR/session_common.sh"
TASK=""
SCOPE=""
STATUS="in_progress"
CONFLICTS=""
NEXT_STEP=""
LEASE_SECONDS="${SESSION_LEASE_SECONDS:-}"
PROJECT_SLUG="${PROJECT_SLUG:-}"
WORKDIR_INPUT="${WORKDIR_INPUT:-$PWD}"
SESSION_ID="${AGENT_SESSION_ID:-${SESSION_ID:-${CODEX_THREAD_ID:-}}}"

usage() {
  cat <<'EOF'
用法：
  bash upsert_active_session.sh --task "一句话任务" --scope "改动范围" [选项]

选项：
  --task        当前会话任务摘要
  --scope       当前会话涉及的模块、文件或目录
  --status      会话状态，默认 in_progress
  --conflicts   风险或潜在冲突说明
  --next-step   下一步动作
  --lease-seconds 会话租约秒数，默认 in_progress 6 小时、paused 7 天
  --project     指定 project-slug
  --workdir     指定工作目录，用于推导 project-slug
  --session-id  指定会话 ID，默认读取 AGENT_SESSION_ID
  -h, --help    显示帮助
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --task)
      TASK="${2:-}"
      shift 2
      ;;
    --scope)
      SCOPE="${2:-}"
      shift 2
      ;;
    --status)
      STATUS="${2:-}"
      shift 2
      ;;
    --conflicts)
      CONFLICTS="${2:-}"
      shift 2
      ;;
    --next-step)
      NEXT_STEP="${2:-}"
      shift 2
      ;;
    --lease-seconds)
      LEASE_SECONDS="${2:-}"
      shift 2
      ;;
    --project)
      PROJECT_SLUG="${2:-}"
      shift 2
      ;;
    --workdir)
      WORKDIR_INPUT="${2:-}"
      shift 2
      ;;
    --session-id)
      SESSION_ID="${2:-}"
      shift 2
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

normalize_field TASK "$TASK"
normalize_field SCOPE "$SCOPE"
normalize_field STATUS "$STATUS"
normalize_field CONFLICTS "$CONFLICTS"
normalize_field NEXT_STEP "$NEXT_STEP"

if [ -z "$SESSION_ID" ]; then
  printf 'error: session_id is required, provide --session-id or AGENT_SESSION_ID\n' >&2
  exit 1
fi

if [ -z "$TASK" ]; then
  printf 'error: --task is required\n' >&2
  exit 1
fi

if [ -z "$SCOPE" ]; then
  SCOPE="$WORKDIR_INPUT"
fi

if [ -z "$STATUS" ]; then
  STATUS="in_progress"
fi

if [ -z "$LEASE_SECONDS" ]; then
  LEASE_SECONDS="$(default_lease_seconds_for_status "$STATUS")"
fi

if [ -z "$CONFLICTS" ]; then
  CONFLICTS="暂无"
fi

if [ -z "$NEXT_STEP" ]; then
  NEXT_STEP="继续当前任务"
fi

if [ -z "$PROJECT_SLUG" ]; then
  PROJECT_SLUG="$(resolve_project_slug "$WORKDIR_INPUT")"
fi

if ! is_positive_integer "$LEASE_SECONDS"; then
  printf 'error: --lease-seconds must be a positive integer\n' >&2
  exit 1
fi

validate_path_component project "$PROJECT_SLUG"
validate_path_component session_id "$SESSION_ID"

ACTIVE_DIR="$AGENT_CONTEXT_ROOT/project-context/$PROJECT_SLUG/active-sessions"
SESSION_FILE="$ACTIVE_DIR/$SESSION_ID.md"

[[ -d "$ACTIVE_DIR" ]] || mkdir -p "$ACTIVE_DIR"
lock_session "$SESSION_FILE"
scan_sessions "${ACTIVE_DIR%/*}" quiet

set_current_epoch
CREATED_AT_EPOCH=""
if [[ -f "$SESSION_FILE" ]]; then
  read_session "$SESSION_FILE"
  CREATED_AT_EPOCH="$record_created_at_epoch"
fi
if ! is_non_negative_integer "$CREATED_AT_EPOCH"; then
  CREATED_AT_EPOCH="$NOW_EPOCH"
fi

EXPIRES_AT_EPOCH="$((NOW_EPOCH + 10#$LEASE_SECONDS))"
write_session_file \
  "$SESSION_FILE" \
  "$SESSION_ID" \
  "$TASK" \
  "$SCOPE" \
  "$STATUS" \
  "$CONFLICTS" \
  "$NEXT_STEP" \
  "$CREATED_AT_EPOCH" \
  "$NOW_EPOCH" \
  "$LEASE_SECONDS" \
  "$EXPIRES_AT_EPOCH"

printf 'project_slug: %s\n' "$PROJECT_SLUG"
printf 'active_dir: %s\n' "$ACTIVE_DIR"
printf 'session_file: %s\n' "$SESSION_FILE"
printf 'status: ok\n'
printf 'message: 已写入当前会话状态\n'
