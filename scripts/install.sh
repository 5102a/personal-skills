#!/usr/bin/env bash
set -euo pipefail

# Symlink skills from skills/<category>/<skill-name>/ into flat local Agent skill directories.
# Usage:
#   ./scripts/install.sh                                      # install all skills to ~/.agents/skills
#   ./scripts/install.sh --list                               # list available categories and skills
#   ./scripts/install.sh --dry-run                            # preview link/unlink actions without modifying disk
#   ./scripts/install.sh --uninstall                          # remove symlinks pointing into this repository only
#   ./scripts/install.sh --targets agents,claude,codex        # install/uninstall for multiple clients
#   ./scripts/install.sh --category git-workflow,writing      # filter by categories
#   ./scripts/install.sh requirements-clarifier complexity-reviewer                   # filter by skill names

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILLS_DIR="$REPO_ROOT/skills"
TARGETS="agents"
CATEGORIES=""
LIST_ONLY=0
DRY_RUN=0
UNINSTALL=0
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
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --uninstall)
      UNINSTALL=1
      shift
      ;;
    -h|--help)
      sed -n '3,12p' "$0"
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
  cat_name="${cat_dir%/}"
  cat_name="${cat_name##*/}"
  for skill_dir in "$cat_dir"*/; do
    [[ -f "${skill_dir}SKILL.md" ]] || continue
    skill_name="${skill_dir%/}"
    skill_name="${skill_name##*/}"
    ALL_PATHS+=("${cat_name}/${skill_name}")
  done
done

if [[ "$LIST_ONLY" -eq 1 ]]; then
  for item in "${ALL_PATHS[@]}"; do
    echo "$item"
  done
  exit 0
fi

# Resolve legacy selectors only to a discovered skill in the same category.
LEGACY=()
while IFS=$'\t' read -r category old current; do
  current="${current%$'\r'}"
  for part in "$category" "$old" "$current"; do
    [[ "$part" =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]] || exit 1
  done
  LEGACY+=("$category/$old:$category/$current")
done < "$REPO_ROOT/scripts/skill-names.tsv"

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
      for pair in "${LEGACY[@]}"; do
        former="${pair%:*}"
        [[ "$want" == "$former" || "$want" == "${former#*/}" ]] || continue
        for item in "${ALL_PATHS[@]}"; do
          if [[ "$item" == "${pair#*:}" ]]; then
            MATCHED+=("$item")
            echo "Renamed: $former -> $item" >&2
            found=1
            break
          fi
        done
      done
    fi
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

# Only an explicit uninstall may drop old links. The same literal
# target check below protects unrelated and external symlinks.
if [[ "$UNINSTALL" -eq 1 ]]; then
  for item in "${MATCHED[@]}"; do
    for pair in "${LEGACY[@]}"; do
      if [[ "${pair#*:}" == "$item" ]]; then
        MATCHED+=("${pair%:*}")
      fi
    done
  done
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

# Resolve the entire request before touching even the first client.
if [[ -z "$TARGETS" || "$TARGETS" == ,* || "$TARGETS" == *, || "$TARGETS" == *,,* || "$TARGETS" == *$'\n'* ]]; then
  echo "Expected non-empty comma-separated client targets" >&2
  exit 1
fi
DESTINATIONS=()
for target in "${TARGET_LIST[@]}"; do
  directory="$(resolve_target_dir "$target")"
  DESTINATIONS+=("$directory")
done

# Git Bash's default ln can copy the source when it cannot create a symlink.
if [[ ( "$OSTYPE" == cygwin || "$OSTYPE" == msys* ) && " ${MSYS-} " != *" winsymlinks:sys "* ]]; then
  export MSYS=winsymlinks:nativestrict
fi

for dest_root in "${DESTINATIONS[@]}"; do
  if [[ "$UNINSTALL" -eq 1 ]]; then
    if [[ ! -d "$dest_root" ]]; then
      echo "[skip] target directory does not exist: $dest_root"
      continue
    fi
    for item in "${MATCHED[@]}"; do
      sname="${item#*/}"
      dest="$dest_root/$sname"
      expected_src="$SKILLS_DIR/$item"
      if [[ -L "$dest" ]]; then
        current_target="$(readlink "$dest" || true)"
        if [[ "$current_target" == "$expected_src" ]]; then
          if [[ "$DRY_RUN" -eq 1 ]]; then
            echo "[dry-run] Would unlink $dest (currently -> $current_target)"
          else
            rm "$dest"
            echo "Unlinked $dest (was -> $current_target)"
          fi
        else
          echo "[preserve] $dest does not point to the selected skill (-> $current_target); back up or remove manually if intended." >&2
        fi
      elif [[ -e "$dest" ]]; then
        echo "[preserve] $dest is not a symlink (regular file/directory); back up or remove manually if intended." >&2
      else
        echo "[skip] not installed: $dest"
      fi
    done
    continue
  fi

  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] Ensure directory $dest_root"
  else
    mkdir -p "$dest_root"
  fi

  for item in "${MATCHED[@]}"; do
    sname="${item#*/}"
    src="$SKILLS_DIR/$item"
    dest="$dest_root/$sname"
    if [[ -e "$dest" && ! -L "$dest" ]]; then
      echo "[preserve] $dest already exists and is not a symlink; back it up (e.g. mv \"$dest\" \"${dest}.bak\") before re-running." >&2
      continue
    fi
    if [[ -L "$dest" ]]; then
      prev_target="$(readlink "$dest" || true)"
      if [[ "$prev_target" != "$src" ]]; then
        echo "[preserve] $dest already points to $prev_target; back it up or remove it before re-running." >&2
      else
        echo "[skip] already linked: $dest"
      fi
      continue
    fi
    if [[ "$DRY_RUN" -eq 1 ]]; then
      echo "[dry-run] Would link $item -> $dest"
    else
      ln -sn "$src" "$dest"
      echo "Linked $item -> $dest"
    fi
  done
done
