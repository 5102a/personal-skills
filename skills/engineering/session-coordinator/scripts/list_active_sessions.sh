#!/usr/bin/env bash

set -euo pipefail
SCRIPT_DIR="${BASH_SOURCE[0]%/*}"
[[ "$SCRIPT_DIR" != "${BASH_SOURCE[0]}" ]] || SCRIPT_DIR=.
source "$SCRIPT_DIR/session_common.sh"

mode=list
case "${1:-}" in
  --read-only) mode=read-only; shift ;;
  --help|-h) printf 'Usage: bash list_active_sessions.sh [--read-only] [project [workdir]]\n'; exit 0 ;;
  --) shift ;;
  --*) printf 'unknown option: %s\n' "$1" >&2; exit 1 ;;
esac
if (( $# > 2 )); then
  printf 'Expected [project [workdir]]\n' >&2
  exit 1
fi
PROJECT_SLUG="${1:-}"
if [[ -z "$PROJECT_SLUG" ]]; then
  PROJECT_SLUG="$(resolve_project_slug "${2:-$PWD}")"
fi
validate_path_component project "$PROJECT_SLUG"
scan_sessions "$AGENT_CONTEXT_ROOT/project-context/$PROJECT_SLUG" "$mode"
