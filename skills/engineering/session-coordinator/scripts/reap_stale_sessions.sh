#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="${BASH_SOURCE[0]%/*}"
[[ "$SCRIPT_DIR" != "${BASH_SOURCE[0]}" ]] || SCRIPT_DIR=.
source "$SCRIPT_DIR/session_common.sh"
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

mode=reap
if [[ "$QUIET" == 1 ]]; then mode=quiet; fi
if [[ "$ALL_PROJECTS" == 1 ]]; then
  shopt -s dotglob
  for project_dir in "$AGENT_CONTEXT_ROOT"/project-context/*; do
    [[ -d "$project_dir" && ! -L "$project_dir" && "${project_dir##*/}" != templates ]] || continue
    scan_sessions "$project_dir" "$mode" "$GRACE_SECONDS" "$DRY_RUN"
    if [[ "$QUIET" == 0 ]]; then printf "\n"; fi
  done
else
  scan_sessions "$AGENT_CONTEXT_ROOT/project-context/$PROJECT_SLUG" "$mode" "$GRACE_SECONDS" "$DRY_RUN"
fi
