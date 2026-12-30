#!/usr/bin/env bash
set -euo pipefail

# Legacy global installer. Orca sessions and Orca/Bot destinations are read-only.
# PMO-only skills (skills/pmo/* and project-portfolio-coordinator) are never
# installed or uninstalled by this script: a reserved selector fails in the
# argument stage, bulk selectors skip them, and symlinked or external skill
# directories are never sources.
#   ./scripts/install.sh --list
#   ./scripts/install.sh --dry-run [--uninstall] [skills...]
#   ./scripts/install.sh --target agents requirements-clarifier
#   ./scripts/install.sh --targets agents,codex --mode copy complexity-reviewer
#   ./scripts/install.sh --target claude --uninstall requirements-clarifier
#   ./scripts/install.sh --target agents --all --legacy-global
#   ./scripts/install.sh --target trae --category writing,git-workflow --legacy-global
# Use one --target or one comma-separated --targets (agents, claude, codex, trae).
# --mode auto|symlink|copy selects fallback, strict symlinks or managed copies.
# --strict fails preflight on unknown skills, conflicts or drift.
# See docs/install.md for ownership and rollback rules.

_normalize_posix_path() {
  local p="${1//\\//}" result="" segment
  if [[ "$p" =~ ^([A-Za-z]):/(.*)$ ]]; then
    p="/${BASH_REMATCH[1],,}/${BASH_REMATCH[2]}"
  fi
  while [[ -n "$p" ]]; do
    segment="${p%%/*}"
    if [[ "$segment" == "$p" ]]; then
      p=""
    else
      p="${p#*/}"
    fi
    case "$segment" in
      ''|.) ;;
      ..) result="${result%/*}" ;;
      *) result="$result/$segment" ;;
    esac
  done
  NORMALIZED_PATH="${result:-/}"
}
_INSTALL_SOURCE="${BASH_SOURCE[0]}"
case "$_INSTALL_SOURCE" in
  /*|[A-Za-z]:/*|*\\*) _INSTALL_SOURCE_PATH="$_INSTALL_SOURCE" ;;
  *) _INSTALL_SOURCE_PATH="$PWD/$_INSTALL_SOURCE" ;;
esac
_normalize_posix_path "$_INSTALL_SOURCE_PATH"
_INSTALL_SOURCE_DIR="${NORMALIZED_PATH%/*}"
REPO_ROOT="${_INSTALL_SOURCE_DIR%/*}"
if [[ -z "$REPO_ROOT" ]]; then
  REPO_ROOT="/"
fi
SKILLS_DIR="$REPO_ROOT/skills"
TARGETS="agents"
TARGET_OPTION=""
ALL=0
LEGACY_GLOBAL=0
CATEGORIES=""
MODE="auto"
MARKER_NAME=".personal-skills-install-source"
# Reserved for the PMO distribution channel; this installer has no override.
PMO_GROUPS=" pmo "
PMO_SKILL_NAMES=" project-portfolio-coordinator "
PMO_SKILL_NAME="project-portfolio-coordinator"
lower() {
  printf '%s\n' "$1" | tr '[:upper:]' '[:lower:]'
}
is_pmo_skill() {
  local name cat
  name="$(lower "${1##*/}")"
  cat="$(lower "${1%%/*}")"
  [[ "$PMO_SKILL_NAMES" == *" $name "* || "$PMO_GROUPS" == *" $cat "* ]]
}
LIST_ONLY=0
DRY_RUN=0
UNINSTALL=0
STRICT=0
SELECTED=()
UNKNOWN_SKILLS=()
TRANSACTION_ACTIVE=0
TRANSACTION_COMMITTED=0
ROLLBACK_IN_PROGRESS=0
ACTION_KIND=()
ACTION_PATH=()
ACTION_EXTRA=()
STAGED_BACKUPS=()
STAGE_DIR=""

die() { echo "$*" >&2; exit 1; }

# A reserved PMO selector fails in the argument stage, whatever its spelling
# (case, separators, "." or "..") and whatever the checkout contains.
refuse_pmo_selector() {
  local lowered="$1" segment reason=""
  lowered="$(printf '%s\n' "${lowered//\\//}" | tr '[:upper:]' '[:lower:]')"
  _normalize_posix_path "/$lowered"
  lowered="${NORMALIZED_PATH#/}"
  while [[ -n "$lowered" ]]; do
    segment="${lowered%%/*}"
    if [[ "$segment" == "$lowered" ]]; then lowered=""; else lowered="${lowered#*/}"; fi
    [[ "$segment" == "skills" ]] && continue
    if [[ "$segment" == "pmo" ]]; then reason="pmo group"; break; fi
    if [[ "$segment" == "$PMO_SKILL_NAME" ]]; then reason="reserved name"; break; fi
  done
  if [[ -n "$reason" ]]; then
    echo "[pmo] Refused selector '$1' ($reason); this installer does not install or remove PMO skills, see docs/install.md." >&2
    exit 1
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target|--targets)
      [[ $# -ge 2 ]] || die "Missing value for $1"
      [[ -z "$TARGET_OPTION" ]] || die "Use --target or --targets only once."
      TARGET_OPTION="$1"
      TARGETS="$2"
      [[ "$1" != --target || "$2" != *,* ]] || die "Use --target for one client or --targets for a comma-separated list."
      shift 2
      ;;
    --all)
      ALL=1
      shift
      ;;
    --legacy-global)
      LEGACY_GLOBAL=1
      shift
      ;;
    --category)
      [[ $# -ge 2 && -z "$CATEGORIES" ]] || die "Supply --category once with a comma-separated list."
      for selector in ${2//,/ }; do
        refuse_pmo_selector "$selector"
      done
      [[ "$2" =~ ^[a-z0-9-]+(,[a-z0-9-]+)*$ ]] || die "Invalid --category list."
      CATEGORIES="$2"
      shift 2
      ;;
    --mode)
      if [[ $# -lt 2 ]]; then
        echo "Missing value for --mode (expected: auto, symlink, copy)" >&2
        exit 1
      fi
      MODE="$2"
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
    --strict)
      STRICT=1
      shift
      ;;
    -h|--help)
      sed -n '4,19p' "$0"
      exit 0
      ;;
    -*) die "Unknown option: $1 (see --help)" ;;
    [Oo][Rr][Cc][Aa]) die "Orca is not a legacy target." ;;
    *)
      SELECTED+=("$1")
      shift
      ;;
  esac
done

for selector in ${SELECTED[@]+"${SELECTED[@]}"}; do
  refuse_pmo_selector "$selector"
done

if [[ "$LIST_ONLY" -eq 0 && -z "${HOME-}" ]]; then
  die "Set HOME to an absolute directory."
fi
IFS=',' read -ra TARGET_LIST < <(printf '%s\n' "$TARGETS")

resolve_target_dir() {
  case "$1" in
    agents) TARGET_DIR="${HOME-}/.agents/skills" ;;
    claude) TARGET_DIR="${HOME-}/.claude/skills" ;;
    codex)  TARGET_DIR="${HOME-}/.codex/skills" ;;
    trae)   TARGET_DIR="${HOME-}/.trae/skills" ;;
    *)
      echo "Unsupported target: $1 (legacy clients only: agents, claude, codex, trae. Orca is disabled.)" >&2
      exit 1
      ;;
  esac
}

# Resolve the entire request before touching even the first client.
case "$MODE" in
  auto|symlink|copy) ;;
  *)
    echo "Unknown mode: $MODE (expected: auto, symlink, copy)" >&2
    exit 1
    ;;
esac

if [[ -z "$TARGETS" || "$TARGETS" == ,* || "$TARGETS" == *, || "$TARGETS" == *,,* || "$TARGETS" == *$'\n'* ]]; then
  echo "Expected non-empty comma-separated client targets" >&2
  exit 1
fi
DESTINATIONS=()
seen_targets=""
for target in "${TARGET_LIST[@]}"; do
  resolve_target_dir "$target"
  [[ " $seen_targets " != *" $target "* ]] || die "Duplicate target: $target"
  seen_targets="$seen_targets $target"
  DESTINATIONS+=("$TARGET_DIR")
done

if [[ "$DRY_RUN" -eq 0 && "$LIST_ONLY" -eq 0 ]]; then
  [[ -n "$TARGET_OPTION" ]] || die "Specify --target <agents|claude|codex|trae> and skill names, or use --dry-run."
  if [[ ${#SELECTED[@]} -eq 0 ]]; then
    [[ "$ALL" -eq 1 || -n "$CATEGORIES" ]] || die "Name skills or select --all or --category with --legacy-global."
    [[ "$LEGACY_GLOBAL" -eq 1 ]] || die "Bulk install or uninstall requires --legacy-global."
  fi
  [[ -z "${!ORCA_*}" ]] || die "Orca context detected. Global install and uninstall are disabled. Use --list or --dry-run."
fi
if [[ "$ALL" -eq 1 && -n "$CATEGORIES" ]] || [[ ${#SELECTED[@]} -gt 0 && ( "$ALL" -eq 1 || -n "$CATEGORIES" ) ]]; then
  die "Choose only one selection: skill names, --all, or --category."
fi

# Discover all skills under skills/<category>/<skill-name>/SKILL.md
ALL_PATHS=()
# Collect PMO names from every real directory under skills/pmo/ (or the reserved
# name), whether or not its SKILL.md is valid: a decoy same-named skill in
# another category must stay excluded even when the PMO copy is broken.
PMO_NAMES=" "
# Only real directories inside this checkout's skills tree are sources. A
# symlinked category or skill directory could alias the PMO group or a skill
# outside the checkout, so it is never listed, installed or uninstalled.
SKILLS_PHYS=""
REPO_PHYS="$(cd -P -- "$REPO_ROOT" 2>/dev/null && pwd -P)" || REPO_PHYS=""
if [[ -L "$SKILLS_DIR" ]]; then
  die "[source] Refusing a symlinked skills directory: $SKILLS_DIR"
fi
if [[ -d "$SKILLS_DIR" ]]; then
  SKILLS_PHYS="$(cd -P -- "$SKILLS_DIR" && pwd -P)"
  if [[ -n "$REPO_PHYS" && "$SKILLS_PHYS" != "$REPO_PHYS/skills" ]]; then
    die "[source] Refusing a skills directory outside the checkout: $SKILLS_PHYS"
  fi
fi
for cat_dir in "$SKILLS_DIR"/*/; do
  [[ -d "$cat_dir" ]] || continue
  cat_name="${cat_dir%/}"
  cat_name="${cat_name##*/}"
  cat_physical="$(cd -P -- "$cat_dir" 2>/dev/null && pwd -P)" || continue
  cat_name_lc="$(lower "$cat_name")"
  for sub_dir in "$cat_dir"*; do
    [[ -d "$sub_dir" || -L "$sub_dir" ]] || continue
    sub_name="${sub_dir##*/}"
    sub_name_lc="$(lower "$sub_name")"
    if [[ "$PMO_GROUPS" == *" $cat_name_lc "* || "$PMO_SKILL_NAMES" == *" $sub_name_lc "* ]]; then
      PMO_NAMES+="$sub_name_lc "
    fi
  done
  for skill_dir in "$cat_dir"*/; do
    [[ -f "${skill_dir}SKILL.md" ]] || continue
    skill_name="${skill_dir%/}"
    skill_name="${skill_name##*/}"
    skill_physical="$(cd -P -- "$skill_dir" 2>/dev/null && pwd -P)" || continue
    if [[ -L "${cat_dir%/}" || -L "${skill_dir%/}" || "$cat_physical" != "$SKILLS_PHYS"/* || "$skill_physical" != "$SKILLS_PHYS"/* ]]; then
      echo "[source] Excluded symlinked or external skill directory: $cat_name/$skill_name" >&2
      continue
    fi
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
    if [[ "$PMO_NAMES" == *" $(lower "${want##*/}") "* ]]; then
      echo "[pmo] $want is a PMO-only skill: this installer refuses to install or remove it; see docs/install.md." >&2
      exit 1
    fi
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
      UNKNOWN_SKILLS+=("$want")
      echo "Skip unknown skill: $want" >&2
    fi
  done
elif [[ -n "$CATEGORIES" ]]; then
  IFS=',' read -ra CAT_LIST < <(printf '%s\n' "$CATEGORIES")
  for want_cat in "${CAT_LIST[@]}"; do
    [[ -d "$SKILLS_DIR/$want_cat" ]] || die "Unknown category: $want_cat (see --list)"
  done
  for item in "${ALL_PATHS[@]}"; do
    cname="$(lower "${item%%/*}")"
    for want_cat in "${CAT_LIST[@]}"; do
      if [[ "$cname" == "$(lower "$want_cat")" ]]; then
        MATCHED+=("$item")
        break
      fi
    done
  done
else
  MATCHED=("${ALL_PATHS[@]}")
fi

# Fail closed on PMO-only skills before any destination is touched. A named
# PMO skill aborts the whole request (also in --strict and dry-run); bulk
# selectors only report and drop it.
PMO_EXCLUDED=()
FILTERED=()
if [[ ${#MATCHED[@]} -gt 0 ]]; then
  for item in "${MATCHED[@]}"; do
    if is_pmo_skill "$item" || [[ "$PMO_NAMES" == *" $(lower "${item##*/}") "* ]]; then
      PMO_EXCLUDED+=("$item")
    else
      FILTERED+=("$item")
    fi
  done
fi
if [[ ${#PMO_EXCLUDED[@]} -gt 0 ]]; then
  if [[ ${#SELECTED[@]} -gt 0 ]]; then
    for item in "${PMO_EXCLUDED[@]}"; do
      echo "[pmo] $item is a PMO-only skill: this installer refuses to install or remove it; see docs/install.md." >&2
    done
    exit 1
  fi
  for item in "${PMO_EXCLUDED[@]}"; do
    echo "[pmo] Excluded from bulk selection: $item" >&2
  done
fi
MATCHED=()
if [[ ${#FILTERED[@]} -gt 0 ]]; then
  MATCHED=("${FILTERED[@]}")
fi
unset FILTERED

# A space-separated client list can look like positional skill names. Never
# partially apply a mixed request. Preserve the legacy unknown-only no-op.
if [[ "$STRICT" -eq 0 && ${#UNKNOWN_SKILLS[@]} -gt 0 ]]; then
  if [[ "$TARGET_OPTION" == --target || ${#MATCHED[@]} -gt 0 ]]; then
    die "Unknown selection. Use --list for skills and --targets for legacy clients."
  fi
  exit 0
fi

# Only an explicit uninstall may drop old links. The same literal
# target check below protects unrelated and external symlinks.
if [[ "$UNINSTALL" -eq 1 && ${#MATCHED[@]} -gt 0 ]]; then
  for item in "${MATCHED[@]}"; do
    for pair in "${LEGACY[@]}"; do
      if [[ "${pair#*:}" == "$item" ]]; then
        MATCHED+=("${pair%:*}")
      fi
    done
  done
fi

# Check both spellings. cd -P resolves all existing parents even on systems
# without realpath -m. Check each level before creating missing descendants.
check_location() {
  local path="${1//\\//}"
  case "/$path/" in
    */.orca/*|*/orca/*|*/orca.app/*|*/bots/*|*/.bots/*)
      die "Refusing an Orca/Bot destination: $1" ;;
  esac
}

check_directory() {
  local physical
  check_location "$1"
  if [[ -e "$1" || -L "$1" ]]; then
    physical="$(cd -P -- "$1" 2>/dev/null && pwd -P)" || die "Cannot resolve directory: $1"
    check_location "$physical"
  fi
}

check_write_paths() (
  shopt -s nocasematch
  unset CDPATH
  [[ ( "$HOME" == /* || "$HOME" == [a-z]:/* ) && -d "$HOME" ]] || die "HOME must be an existing absolute directory."
  check_directory "$HOME"
  local home_physical root item dest link physical
  home_physical="$(cd -P -- "$HOME" && pwd -P)"
  for root in "${DESTINATIONS[@]}"; do
    check_directory "${root%/*}"
    check_directory "$root"
    # A client directory may be a link, but only to a place inside HOME. Check
    # every existing ancestor level whether or not the leaf exists: an escaping
    # parent such as ~/.claude linked outside must never be written through,
    # even when an inner link bounces back into HOME.
    local probe="$root"
    while [[ "$probe" != "/" && ! -e "$probe" && ! -L "$probe" ]]; do
      probe="${probe%/*}"
      [[ -n "$probe" ]] || probe="/"
    done
    physical="$(cd -P -- "$probe" 2>/dev/null && pwd -P)" || die "Cannot resolve directory: $probe"
    [[ "$physical" == "$home_physical" || "$physical" == "$home_physical"/* ]] \
      || die "Refusing a client directory outside HOME: $root -> $physical"
    local level="$probe"
    while :; do
      if [[ -e "$level" || -L "$level" ]]; then
        physical="$(cd -P -- "$level" 2>/dev/null && pwd -P)" || die "Cannot resolve directory: $level"
        [[ "$physical" == "$home_physical" || "$physical" == "$home_physical"/* ]] \
          || die "Refusing a client directory outside HOME: $root -> $physical"
      fi
      [[ "${level%/}" == "${HOME%/}" || "$level" == "$home_physical" || "$level" == "/" ]] && break
      local parent="${level%/*}"
      [[ -n "$parent" ]] || parent="/"
      [[ "$parent" == "$level" ]] && break
      level="$parent"
    done
    [[ ${#MATCHED[@]} -gt 0 ]] || continue
    for item in "${MATCHED[@]}"; do
      dest="$root/${item#*/}"
      # Existing links to this checkout are compared or unlinked by name,
      # never written through. The checkout itself may be an Orca workspace.
      if [[ -L "$dest" ]]; then
        link="$(readlink "$dest")" || die "Cannot inspect link: $dest"
        [[ "$link" == "$SKILLS_DIR/"* ]] && continue
        check_location "$link"
      fi
      if [[ -d "$dest" ]]; then
        check_directory "$dest"
      fi
    done
  done
  if [[ "$UNINSTALL" -eq 0 && "$MODE" != copy ]]; then
    check_directory "${TMPDIR:-/tmp}"
  fi
)

check_write_paths

# Git Bash's default ln can copy the source when it cannot create a symlink.
if [[ ( "$OSTYPE" == cygwin || "$OSTYPE" == msys* ) && " ${MSYS-} " != *" winsymlinks:sys "* ]]; then
  export MSYS=winsymlinks:nativestrict
fi

read_managed_source() {
  local dest="$1"
  local marker="$dest/$MARKER_NAME"
  if [[ -d "$dest" && ! -L "$dest" && -f "$marker" && ! -L "$marker" ]]; then
    local content
    content="$(<"$marker")"
    content="${content%$'\r'}"
    [[ -n "$content" && "$content" != *$'\n'* ]] || return 1
    printf '%s\n' "$content"
    return 0
  fi
  return 1
}

can_create_symlinks() {
  local probe_root probe_link link_target attempt=0
  probe_root="$(unset CDPATH; cd -P -- "${TMPDIR:-/tmp}" && pwd -P)" || return 1
  while (( attempt < 16 )); do
    attempt=$((attempt + 1))
    probe_link="$probe_root/skill-install-probe.$$.$attempt"
    if [[ -e "$probe_link" || -L "$probe_link" ]]; then
      continue
    fi
    if ln -sn "$probe_root" "$probe_link" >/dev/null 2>&1 && [[ -L "$probe_link" ]]; then
      link_target="$(readlink "$probe_link" || true)"
      rm -f -- "$probe_link" 2>/dev/null || true
      if [[ "$link_target" == "$probe_root" ]]; then
        return 0
      fi
      return 1
    fi
    rm -f -- "$probe_link" 2>/dev/null || true
    return 1
  done
  return 1
}

copy_matches_source() {
  local src="$1"
  local dest="$2"
  [[ -d "$src" && -d "$dest" && ! -L "$dest" ]] || return 1

  local src_entries dest_entries rel s_path d_path s_target d_target
  src_entries="$(cd "$src" && find . -mindepth 1 -print | LC_ALL=C sort)" || return 1
  dest_entries="$(cd "$dest" && find . -mindepth 1 ! -path "./$MARKER_NAME" -print | LC_ALL=C sort)" || return 1
  [[ "$src_entries" == "$dest_entries" ]] || return 1

  local reg_files=()
  while IFS= read -r rel; do
    [[ -n "$rel" ]] || continue
    s_path="$src/$rel"
    d_path="$dest/$rel"
    if [[ -L "$s_path" || -L "$d_path" ]]; then
      [[ -L "$s_path" && -L "$d_path" ]] || return 1
      s_target="$(readlink "$s_path")" || return 1
      d_target="$(readlink "$d_path")" || return 1
      [[ "$s_target" == "$d_target" ]] || return 1
    elif [[ -d "$s_path" || -d "$d_path" ]]; then
      [[ -d "$s_path" && -d "$d_path" ]] || return 1
    elif [[ -f "$s_path" && -f "$d_path" ]]; then
      reg_files+=("$rel")
    else
      return 1
    fi
  done < <(printf '%s\n' "$src_entries")

  if [[ ${#reg_files[@]} -gt 0 ]]; then
    if command -v sha256sum >/dev/null 2>&1; then
      local src_sums dest_sums
      src_sums="$(cd "$src" && sha256sum -b -- "${reg_files[@]}")" || return 1
      dest_sums="$(cd "$dest" && sha256sum -b -- "${reg_files[@]}")" || return 1
      [[ "$src_sums" == "$dest_sums" ]] || return 1
    elif command -v shasum >/dev/null 2>&1; then
      local src_sums dest_sums
      src_sums="$(cd "$src" && shasum -a 256 -b -- "${reg_files[@]}")" || return 1
      dest_sums="$(cd "$dest" && shasum -a 256 -b -- "${reg_files[@]}")" || return 1
      [[ "$src_sums" == "$dest_sums" ]] || return 1
    else
      for rel in "${reg_files[@]}"; do
        cmp -s -- "$src/$rel" "$dest/$rel" || return 1
      done
    fi
  fi
  return 0
}

# Read-only state check for an install destination.
# Prints: absent, installed_symlink, installed_copy,
#         drift_mode_symlink, drift_mode_copy, drift_copy,
#         conflict_symlink, conflict_copy, conflict_unmanaged
INSTALL_STATE=""
installed_state() {
  local src="$1"
  local dest="$2"
  local expected_mode="$3"
  if [[ -L "$dest" ]]; then
    local prev_target
    prev_target="$(readlink "$dest" || true)"
    if [[ "$prev_target" != "$src" ]]; then
      INSTALL_STATE="conflict_symlink"
    elif [[ "$expected_mode" == "symlink" ]]; then
      INSTALL_STATE="installed_symlink"
    else
      INSTALL_STATE="drift_mode_symlink"
    fi
    return 0
  fi
  if [[ -e "$dest" ]]; then
    local prev_source
    if prev_source="$(read_managed_source "$dest")"; then
      if [[ "$prev_source" != "$src" ]]; then
        INSTALL_STATE="conflict_copy"
      elif [[ "$expected_mode" != "copy" ]]; then
        INSTALL_STATE="drift_mode_copy"
      elif copy_matches_source "$src" "$dest"; then
        INSTALL_STATE="installed_copy"
      else
        INSTALL_STATE="drift_copy"
      fi
    else
      INSTALL_STATE="conflict_unmanaged"
    fi
    return 0
  fi
  INSTALL_STATE="absent"
}

# Read-only state check for an uninstall destination.
# Sets INSTALL_STATE to absent, owned_symlink, owned_copy,
#         conflict_symlink, conflict_copy, conflict_unmanaged
uninstall_state() {
  local expected_src="$1"
  local dest="$2"
  if [[ -L "$dest" ]]; then
    local current_target
    current_target="$(readlink "$dest" || true)"
    if [[ "$current_target" == "$expected_src" ]]; then
      INSTALL_STATE="owned_symlink"
    else
      INSTALL_STATE="conflict_symlink"
    fi
    return 0
  fi
  if [[ -e "$dest" ]]; then
    local current_source
    if current_source="$(read_managed_source "$dest")"; then
      if [[ "$current_source" == "$expected_src" ]]; then
        INSTALL_STATE="owned_copy"
      else
        INSTALL_STATE="conflict_copy"
      fi
    else
      INSTALL_STATE="conflict_unmanaged"
    fi
    return 0
  fi
  INSTALL_STATE="absent"
}

report_install_state() {
  local state="$1"
  local src="$2"
  local dest="$3"
  case "$state" in
    installed_symlink)
      echo "[skip] already linked: $dest"
      ;;
    installed_copy)
      echo "[skip] already copied: $dest"
      ;;
    conflict_symlink)
      local prev_target
      prev_target="$(readlink "$dest" || true)"
      echo "[preserve] $dest already points to $prev_target; back it up or remove it before re-running." >&2
      ;;
    conflict_copy)
      local prev_source
      prev_source="$(read_managed_source "$dest" || true)"
      echo "[preserve] $dest is already a managed copy from $prev_source; back it up or remove it before re-running." >&2
      ;;
    conflict_unmanaged)
      echo "[preserve] $dest already exists and is not a repo-managed symlink or copy; back it up (e.g. mv \"$dest\" \"${dest}.bak\") before re-running." >&2
      ;;
    drift_copy)
      echo "[drift] $dest is a managed copy from $src, but its contents differ from source; back it up or remove it before re-running." >&2
      ;;
    drift_mode_symlink)
      echo "[drift] $dest is already linked to $src (expected managed copy); remove it or re-run with --mode symlink." >&2
      ;;
    drift_mode_copy)
      echo "[drift] $dest is already a managed copy from $src (expected symlink); back it up or remove it before re-running with --mode symlink." >&2
      ;;
  esac
}

report_uninstall_state() {
  local state="$1"
  local dest="$2"
  case "$state" in
    absent)
      echo "[skip] not installed: $dest"
      ;;
    conflict_symlink)
      local current_target
      current_target="$(readlink "$dest" || true)"
      echo "[preserve] $dest does not point to the selected skill (-> $current_target); back up or remove manually if intended." >&2
      ;;
    conflict_copy)
      local current_source
      current_source="$(read_managed_source "$dest" || true)"
      echo "[preserve] $dest is a managed copy for another skill (-> $current_source); back up or remove manually if intended." >&2
      ;;
    conflict_unmanaged)
      echo "[preserve] $dest is not a repo-managed symlink or copy; back up or remove manually if intended." >&2
      ;;
  esac
}

record_action() {
  ACTION_KIND+=("$1")
  ACTION_PATH+=("$2")
  ACTION_EXTRA+=("$3")
}

# Drop the most recent record. Used when the step a record was pre-registered for
# never happened, so rollback cannot touch a path this run did not create.
unrecord_last_action() {
  local last=$(( ${#ACTION_KIND[@]} - 1 ))
  [[ "$last" -ge 0 ]] || return 0
  unset "ACTION_KIND[$last]" "ACTION_PATH[$last]" "ACTION_EXTRA[$last]"
}

# Create a staging directory under $1 named "$2.<pid>.<n>" and register it for rollback
# before it exists. Recording first closes the window where a signal lands between
# creation and bookkeeping and would otherwise orphan a full staging copy; the caller
# reads the result from STAGE_DIR. Returns non-zero without touching disk on failure.
make_staged_dir() {
  local parent="$1" prefix="$2" kind="$3" extra="$4"
  local candidate attempt=0
  STAGE_DIR=""
  while [[ "$attempt" -lt 64 ]]; do
    attempt=$(( attempt + 1 ))
    candidate="$parent/$prefix.$$.$attempt"
    record_action "$kind" "$candidate" "$extra"
    if mkdir -- "$candidate" 2>/dev/null; then
      STAGE_DIR="$candidate"
      return 0
    fi
    unrecord_last_action
    if [[ ! -e "$candidate" && ! -L "$candidate" ]]; then
      return 1
    fi
  done
  return 1
}

rollback_transaction() {
  if [[ "$ROLLBACK_IN_PROGRESS" -eq 1 ]]; then
    return 0
  fi
  ROLLBACK_IN_PROGRESS=1
  local count=${#ACTION_KIND[@]}
  local i kind path extra backup_parent
  if [[ "$count" -eq 0 ]]; then
    return 0
  fi
  echo "[rollback] Reverting $count recorded change(s) in reverse order." >&2
  for (( i=count-1; i>=0; i-- )); do
    kind="${ACTION_KIND[$i]}"
    path="${ACTION_PATH[$i]}"
    extra="${ACTION_EXTRA[$i]}"
    case "$kind" in
      rm_link)
        if [[ -L "$path" ]]; then
          if rm -f -- "$path"; then
            echo "[rollback] Removed link $path" >&2
          else
            echo "[rollback-error] Failed to remove link $path" >&2
          fi
        fi
        ;;
      rm_copy)
        if [[ -d "$path" && ! -L "$path" ]]; then
          if rm -rf -- "$path"; then
            echo "[rollback] Removed copy $path" >&2
          else
            echo "[rollback-error] Failed to remove copy $path" >&2
          fi
        elif [[ -L "$path" || -e "$path" ]]; then
          echo "[rollback-error] Skipped unexpected non-directory at $path" >&2
        fi
        ;;
      rmdir)
        if [[ -d "$path" && ! -L "$path" ]]; then
          if rmdir -- "$path" 2>/dev/null; then
            echo "[rollback] Removed directory $path" >&2
          else
            echo "[rollback-error] Could not remove directory $path (may be non-empty)" >&2
          fi
        fi
        ;;
      rm_tmp)
        if [[ -d "$path" && ! -L "$path" ]]; then
          if rm -rf -- "$path"; then
            echo "[rollback] Removed staging directory $path" >&2
          else
            echo "[rollback-error] Failed to remove staging directory $path" >&2
          fi
        fi
        ;;
      stage_backup)
        if [[ -d "$path" && ! -L "$path" ]]; then
          if [[ -e "$path/item" || -L "$path/item" ]]; then
            if [[ ! -e "$extra" && ! -L "$extra" ]]; then
              if mv -- "$path/item" "$extra"; then
                rmdir -- "$path" 2>/dev/null || true
                echo "[rollback] Restored $extra from staged backup" >&2
              else
                echo "[rollback-error] Failed to restore $extra from staged backup $path/item" >&2
              fi
            fi
          elif rmdir -- "$path" 2>/dev/null; then
            echo "[rollback] Removed staged backup directory $path" >&2
          else
            echo "[rollback-error] Could not remove staged backup directory $path (may be non-empty)" >&2
          fi
        fi
        ;;
      restore_link)
        if [[ ! -e "$path" && ! -L "$path" ]]; then
          if ln -sn "$extra" "$path"; then
            echo "[rollback] Restored link $path -> $extra" >&2
          else
            echo "[rollback-error] Failed to restore link $path -> $extra" >&2
          fi
        else
          echo "[rollback-error] Cannot restore link $path because destination exists" >&2
        fi
        ;;
      restore_move)
        backup_parent="$(dirname "$extra")"
        if [[ ( -e "$extra" || -L "$extra" ) && ! -e "$path" && ! -L "$path" ]]; then
          if mv -- "$extra" "$path"; then
            rmdir -- "$backup_parent" 2>/dev/null || true
            echo "[rollback] Restored $path from backup" >&2
          else
            echo "[rollback-error] Failed to restore $path from $extra; backup kept at $extra" >&2
          fi
        else
          echo "[rollback-error] Cannot restore $path from $extra" >&2
        fi
        ;;
    esac
  done
}

commit_transaction() {
  TRANSACTION_COMMITTED=1
  TRANSACTION_ACTIVE=0
  local cleanup_failed=0
  local backup_dir
  if [[ ${#STAGED_BACKUPS[@]} -gt 0 ]]; then
    for backup_dir in "${STAGED_BACKUPS[@]}"; do
      if [[ -e "$backup_dir" || -L "$backup_dir" ]]; then
        if ! rm -rf -- "$backup_dir"; then
          echo "[cleanup-error] Failed to remove staged backup: $backup_dir" >&2
          cleanup_failed=1
        fi
      fi
    done
  fi
  return "$cleanup_failed"
}

on_exit() {
  local status=$?
  trap - EXIT
  # Ignore further signals so a second INT/TERM cannot abort an in-progress rollback.
  trap '' INT TERM
  if [[ "$TRANSACTION_ACTIVE" -eq 1 && "$TRANSACTION_COMMITTED" -eq 0 ]]; then
    rollback_transaction || true
  fi
  exit "$status"
}

ensure_dir_tracked() {
  local target="$1"
  local missing=()
  local cur="$target"
  while [[ ! -e "$cur" && ! -L "$cur" ]]; do
    missing+=("$cur")
    local parent
    parent="$(dirname "$cur")"
    [[ "$parent" != "$cur" ]] || break
    cur="$parent"
  done
  if [[ ${#missing[@]} -eq 0 ]]; then
    if [[ -d "$target" ]]; then
      return 0
    fi
    echo "Target path exists and is not a directory: $target" >&2
    return 1
  fi
  local i dir
  for (( i=${#missing[@]}-1; i>=0; i-- )); do
    dir="${missing[$i]}"
    # Record before creating so a signal between mkdir and bookkeeping cannot orphan the directory.
    record_action "rmdir" "$dir" ""
    if ! mkdir -- "$dir"; then
      unrecord_last_action
      return 1
    fi
  done
}

copy_skill() {
  local src="$1"
  local dest="$2"
  local parent tmp_dir
  parent="$(dirname "$dest")"
  # Track destination and staging before writing so INT/TERM rollback can undo both,
  # even when the signal lands between the copy and the final move.
  record_action "rm_copy" "$dest" ""
  if ! make_staged_dir "$parent" ".skill-copy" "rm_tmp" ""; then
    unrecord_last_action
    return 1
  fi
  tmp_dir="$STAGE_DIR"
  if ! cp -RP "$src/." "$tmp_dir/" || [[ -L "$tmp_dir/$MARKER_NAME" ]] ||
     ! printf '%s\n' "$src" > "$tmp_dir/$MARKER_NAME" || ! mv -- "$tmp_dir" "$dest"; then
    if [[ -d "$tmp_dir" ]]; then
      rm -rf -- "$tmp_dir" 2>/dev/null || true
    fi
    if [[ -L "$dest" || -e "$dest" ]]; then
      rm -rf -- "$dest" 2>/dev/null || true
    fi
    return 1
  fi
}

link_skill_tracked() {
  local src="$1"
  local dest="$2"
  # Record before linking so a signal between ln and bookkeeping cannot orphan the link.
  record_action "rm_link" "$dest" ""
  if ! ln -sn "$src" "$dest"; then
    unrecord_last_action
    if [[ -L "$dest" || -e "$dest" ]]; then
      rm -rf -- "$dest" 2>/dev/null || true
    fi
    return 1
  fi
  if [[ ! -L "$dest" ]]; then
    rm -rf -- "$dest" 2>/dev/null || true
    echo "Created path is not a symlink: $dest" >&2
    return 1
  fi
}

remove_managed_copy_tracked() {
  local dest="$1"
  local parent backup_dir backup_item
  parent="$(dirname "$dest")"
  # Track the staging directory before creating it so INT/TERM rollback can restore or clear it
  # instead of leaving an untracked backup or a copy already moved out of its destination.
  if ! make_staged_dir "$parent" ".skill-backup" "stage_backup" "$dest"; then
    return 1
  fi
  backup_dir="$STAGE_DIR"
  backup_item="$backup_dir/item"
  if ! mv -- "$dest" "$backup_item"; then
    rmdir -- "$backup_dir" 2>/dev/null || true
    return 1
  fi
  record_action "restore_move" "$dest" "$backup_item"
  STAGED_BACKUPS+=("$backup_dir")
}

run_strict_preflight() {
  local issues=0
  if [[ ${#UNKNOWN_SKILLS[@]} -gt 0 ]]; then
    issues=$((issues + ${#UNKNOWN_SKILLS[@]}))
  fi
  local dest_root item sname src dest state
  for dest_root in "${DESTINATIONS[@]}"; do
    if [[ "$UNINSTALL" -eq 1 ]]; then
      [[ -d "$dest_root" ]] || continue
      if [[ ${#MATCHED[@]} -gt 0 ]]; then
        for item in "${MATCHED[@]}"; do
          sname="${item#*/}"
          src="$SKILLS_DIR/$item"
          dest="$dest_root/$sname"
          uninstall_state "$src" "$dest"
          state="$INSTALL_STATE"
          case "$state" in
            conflict_*)
              report_uninstall_state "$state" "$dest"
              issues=$((issues + 1))
              ;;
          esac
        done
      fi
      continue
    fi
    if [[ ( -e "$dest_root" || -L "$dest_root" ) && ! -d "$dest_root" ]]; then
      echo "[preserve] target path exists and is not a directory: $dest_root" >&2
      issues=$((issues + 1))
      continue
    fi
    [[ -d "$dest_root" ]] || continue
    if [[ ${#MATCHED[@]} -gt 0 ]]; then
      for item in "${MATCHED[@]}"; do
        sname="${item#*/}"
        src="$SKILLS_DIR/$item"
        dest="$dest_root/$sname"
        installed_state "$src" "$dest" "$EFFECTIVE_MODE"
        state="$INSTALL_STATE"
        case "$state" in
          conflict_*|drift_*)
            report_install_state "$state" "$src" "$dest"
            issues=$((issues + 1))
            ;;
        esac
      done
    fi
  done
  if [[ "$issues" -gt 0 ]]; then
    echo "[strict] Preflight failed with $issues issue(s); no changes were made." >&2
    exit 1
  fi
}

EFFECTIVE_MODE="$MODE"
if [[ "$UNINSTALL" -eq 0 ]]; then
  if [[ "$DRY_RUN" -eq 1 || ${#UNKNOWN_SKILLS[@]} -gt 0 ]]; then
    # Never create a probe for a preview or an invalid selection.
    if [[ "$MODE" == auto ]]; then
      EFFECTIVE_MODE="symlink"
    fi
  elif [[ "$MODE" == "auto" ]]; then
    if can_create_symlinks; then
      EFFECTIVE_MODE="symlink"
    else
      EFFECTIVE_MODE="copy"
      echo "[fallback] Symlinks unavailable; using managed copy mode." >&2
    fi
  elif [[ "$MODE" == "symlink" ]]; then
    if ! can_create_symlinks; then
      echo "Symlink creation is unavailable in this environment; re-run with --mode copy or enable symlink support." >&2
      exit 1
    fi
  fi
fi

if [[ "$STRICT" -eq 1 ]]; then
  run_strict_preflight
fi

if [[ "$DRY_RUN" -eq 0 ]]; then
  TRANSACTION_ACTIVE=1
  trap 'on_exit' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
fi

for dest_root in "${DESTINATIONS[@]}"; do
  if [[ "$UNINSTALL" -eq 1 ]]; then
    if [[ ! -d "$dest_root" ]]; then
      echo "[skip] target directory does not exist: $dest_root"
      continue
    fi
    if [[ ${#MATCHED[@]} -eq 0 ]]; then
      continue
    fi
    for item in "${MATCHED[@]}"; do
      sname="${item#*/}"
      dest="$dest_root/$sname"
      expected_src="$SKILLS_DIR/$item"
      uninstall_state "$expected_src" "$dest"
      state="$INSTALL_STATE"
      case "$state" in
        owned_symlink)
          current_target="$(readlink "$dest" || true)"
          if [[ "$DRY_RUN" -eq 1 ]]; then
            echo "[dry-run] Would unlink $dest (currently -> $current_target)"
          else
            rm -- "$dest"
            record_action "restore_link" "$dest" "$current_target"
            echo "Unlinked $dest (was -> $current_target)"
          fi
          ;;
        owned_copy)
          current_source="$(read_managed_source "$dest" || true)"
          if [[ "$DRY_RUN" -eq 1 ]]; then
            echo "[dry-run] Would remove managed copy $dest (source -> $current_source)"
          else
            remove_managed_copy_tracked "$dest"
            echo "Removed managed copy $dest (was -> $current_source)"
          fi
          ;;
        *)
          report_uninstall_state "$state" "$dest"
          ;;
      esac
    done
    continue
  fi

  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] Ensure directory $dest_root"
  else
    ensure_dir_tracked "$dest_root"
  fi

  if [[ ${#MATCHED[@]} -eq 0 ]]; then
    continue
  fi
  for item in "${MATCHED[@]}"; do
    sname="${item#*/}"
    src="$SKILLS_DIR/$item"
    dest="$dest_root/$sname"
    installed_state "$src" "$dest" "$EFFECTIVE_MODE"
    state="$INSTALL_STATE"
    if [[ "$state" != "absent" ]]; then
      report_install_state "$state" "$src" "$dest"
      continue
    fi
    if [[ "$EFFECTIVE_MODE" == "copy" ]]; then
      if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "[dry-run] Would copy $item -> $dest"
      else
        copy_skill "$src" "$dest"
        echo "Copied $item -> $dest"
      fi
    else
      if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "[dry-run] Would link $item -> $dest"
      else
        link_skill_tracked "$src" "$dest"
        echo "Linked $item -> $dest"
      fi
    fi
  done
done

if [[ "$DRY_RUN" -eq 0 ]]; then
  commit_transaction
fi
