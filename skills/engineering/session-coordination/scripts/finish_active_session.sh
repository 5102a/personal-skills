#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "$SCRIPT_DIR/session_common.sh"

AGENT_CONTEXT_ROOT="$(agent_context_root)"
STATUS="closed"
NEXT_STEP=""
LEASE_SECONDS=""
PROJECT_SLUG="${PROJECT_SLUG:-}"
WORKDIR_INPUT="${WORKDIR_INPUT:-$PWD}"
SESSION_ID="${AGENT_SESSION_ID:-${SESSION_ID:-${CODEX_THREAD_ID:-}}}"
KEEP_FILE=0

usage() {
  cat <<'EOF'
用法：
  bash finish_active_session.sh [选项]

选项：
  --status      结束状态，默认 closed；可选 paused；completed 会兼容映射为 closed
  --next-step   暂停或关闭前的收尾说明
  --keep-file   即使是 closed 也保留文件并写回状态
  --lease-seconds 保留文件时的租约秒数，默认 paused 7 天
  --project     指定 project-slug
  --workdir     指定工作目录，用于推导 project-slug
  --session-id  指定会话 ID，默认读取 AGENT_SESSION_ID
  -h, --help    显示帮助
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --status)
      STATUS="${2:-}"
      shift 2
      ;;
    --next-step)
      NEXT_STEP="${2:-}"
      shift 2
      ;;
    --keep-file)
      KEEP_FILE=1
      shift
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

STATUS="$(normalize_field "$STATUS")"
NEXT_STEP="$(normalize_field "$NEXT_STEP")"

if [ "$STATUS" = "completed" ]; then
  STATUS="closed"
fi

if [ -z "$SESSION_ID" ]; then
  printf 'error: session_id is required, provide --session-id or AGENT_SESSION_ID\n' >&2
  exit 1
fi

case "$STATUS" in
  closed|paused)
    ;;
  *)
    printf 'error: --status must be closed or paused\n' >&2
    exit 1
    ;;
esac

if [ -z "$PROJECT_SLUG" ]; then
  PROJECT_SLUG="$(resolve_project_slug "$WORKDIR_INPUT")"
fi

validate_path_component project "$PROJECT_SLUG"
validate_path_component session_id "$SESSION_ID"

ACTIVE_DIR="$AGENT_CONTEXT_ROOT/project-context/$PROJECT_SLUG/active-sessions"
SESSION_FILE="$ACTIVE_DIR/$SESSION_ID.md"
"$SCRIPT_DIR/reap_stale_sessions.sh" --project "$PROJECT_SLUG" --workdir "$WORKDIR_INPUT" --quiet

if [ ! -f "$SESSION_FILE" ]; then
  printf 'project_slug: %s\n' "$PROJECT_SLUG"
  printf 'active_dir: %s\n' "$ACTIVE_DIR"
  printf 'session_file: %s\n' "$SESSION_FILE"
  printf 'status: empty\n'
  printf 'message: 当前会话文件不存在，无需收尾\n'
  exit 0
fi

if [ "$STATUS" = "paused" ] || [ "$KEEP_FILE" -eq 1 ]; then
  TASK="$(normalize_field "$(read_field "$SESSION_FILE" "task")")"
  SCOPE="$(normalize_field "$(read_field "$SESSION_FILE" "scope")")"
  CONFLICTS="$(normalize_field "$(read_field "$SESSION_FILE" "conflicts")")"
  CREATED_AT_EPOCH="$(normalize_field "$(read_field "$SESSION_FILE" "created_at_epoch")")"

  if [ -z "$TASK" ]; then
    TASK="待补充"
  fi
  if [ -z "$SCOPE" ]; then
    SCOPE="$WORKDIR_INPUT"
  fi
  if [ -z "$CONFLICTS" ]; then
    CONFLICTS="暂无"
  fi
  if [ -z "$NEXT_STEP" ]; then
    NEXT_STEP="待恢复时补充"
  fi

  if ! is_non_negative_integer "$CREATED_AT_EPOCH"; then
    CREATED_AT_EPOCH="$(session_mtime_epoch "$SESSION_FILE")"
  fi
  if [ -z "$LEASE_SECONDS" ]; then
    LEASE_SECONDS="$(default_lease_seconds_for_status "$STATUS")"
  fi
  if ! is_positive_integer "$LEASE_SECONDS"; then
    printf 'error: --lease-seconds must be a positive integer\n' >&2
    exit 1
  fi

  NOW_EPOCH="$(current_epoch)"
  EXPIRES_AT_EPOCH="$((NOW_EPOCH + LEASE_SECONDS))"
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
  printf 'message: 已更新当前会话状态为 %s\n' "$STATUS"
  exit 0
fi

rm -f "$SESSION_FILE"

printf 'project_slug: %s\n' "$PROJECT_SLUG"
printf 'active_dir: %s\n' "$ACTIVE_DIR"
printf 'session_file: %s\n' "$SESSION_FILE"
printf 'status: ok\n'
printf 'message: 已移除当前会话文件\n'
