#!/usr/bin/env bash
set -euo pipefail

# Symlink skills from skills/<category>/<skill-name>/ into flat local Agent skill directories.
# Usage:
#   ./scripts/install.sh                                  # install all skills to ~/.agents/skills
#   ./scripts/install.sh --list                           # list available categories and skills
#   ./scripts/install.sh --targets agents,claude,codex    # install all to multiple clients
#   ./scripts/install.sh --category git-workflow,writing  # install only selected categories
#   ./scripts/install.sh grill yagni-ladder               # install only named skills

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILLS_DIR="$REPO_ROOT/skills"
TARGETS="agents"
CATEGORIES=""
LIST_ONLY=0
SELECTED=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --targets)
      TARGETS="$2"
      shift 2
      ;;
    --category)
      CATEGORIES="$2"
      shift 2
      ;;
    --list)
      LIST_ONLY=1
      shift
      ;;
    -h|--help)
      sed -n '3,10p' "$0"
      exit 0
      ;;
    *)
      SELECTED+=("$1")
      shift
      ;;
  esac
done

# Discover all skills under skills/<category>/<skill-name>/SKILL.md
ALL_PATHS=()
for cat_dir in "$SKILLS_DIR"/*/; do
  [[ -d "$cat_dir" ]] || continue
  cat_name="$(basename "$cat_dir")"
  for skill_dir in "$cat_dir"*/; do
    [[ -f "${skill_dir}SKILL.md" ]] || continue
    skill_name="$(basename "$skill_dir")"
    ALL_PATHS+=("${cat_name}/${skill_name}")
  done
done

if [[ "$LIST_ONLY" -eq 1 ]]; then
  for item in "${ALL_PATHS[@]}"; do
    echo "$item"
  done
  exit 0
fi

MATCHED=()
if [[ ${#SELECTED[@]} -gt 0 ]]; then
  for want in "${SELECTED[@]}"; do
    found=0
    for item in "${ALL_PATHS[@]}"; do
      sname="${item#*/}"
      if [[ "$sname" == "$want" || "$item" == "$want" ]]; then
        MATCHED+=("$item")
        found=1
        break
      fi
    done
    if [[ "$found" -eq 0 ]]; then
      echo "Skip unknown skill: $want" >&2
    fi
  done
elif [[ -n "$CATEGORIES" ]]; then
  IFS=',' read -ra CAT_LIST <<< "$CATEGORIES"
  for item in "${ALL_PATHS[@]}"; do
    cname="${item%%/*}"
    for want_cat in "${CAT_LIST[@]}"; do
      if [[ "$cname" == "$want_cat" ]]; then
        MATCHED+=("$item")
        break
      fi
    done
  done
else
  MATCHED=("${ALL_PATHS[@]}")
fi

IFS=',' read -ra TARGET_LIST <<< "$TARGETS"

resolve_target_dir() {
  case "$1" in
    agents) echo "$HOME/.agents/skills" ;;
    claude) echo "$HOME/.claude/skills" ;;
    codex)  echo "$HOME/.codex/skills" ;;
    trae)   echo "$HOME/.trae/skills" ;;
    *)
      echo "Unknown target: $1 (expected: agents, claude, codex, trae)" >&2
      exit 1
      ;;
  esac
}

for target in "${TARGET_LIST[@]}"; do
  dest_root="$(resolve_target_dir "$target")"
  mkdir -p "$dest_root"
  for item in "${MATCHED[@]}"; do
    sname="${item#*/}"
    src="$SKILLS_DIR/$item"
    ln -sfn "$src" "$dest_root/$sname"
    echo "Linked $item -> $dest_root/$sname"
  done
done
