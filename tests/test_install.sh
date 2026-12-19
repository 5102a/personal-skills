#!/usr/bin/env bash
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
temp_root="$(cd "${TMPDIR:-/tmp}" && pwd -P)"
test_home="$(mktemp -d "$temp_root/skill-install.XXXXXXXX")"
[[ "$(cd "$test_home" && pwd -P)" == "$temp_root"/skill-install.* ]]
trap 'rm -rf -- "$test_home"' EXIT

fail() { printf '%s\n' "$*" >&2; exit 1; }
marker=".personal-skills-install-source"

clarifier=grill
reviewer=yagni-ladder
design=design-audit-implement
controls=ai-native-engineering-control
if [[ -d "$repo/skills/engineering/requirements-clarifier" ]]; then
  clarifier=requirements-clarifier
  reviewer=complexity-reviewer
  design=design-reviewer
  controls=engineering-controls-auditor
fi
skill="$repo/skills/engineering/$clarifier"

run_symlink_suite() {
  local suite_home="$test_home/symlink-suite"
  mkdir -p "$suite_home"
  local external="$suite_home/external"
  local agents="$suite_home/.agents/skills"
  local codex="$suite_home/.codex/skills"
  install_skills() { HOME="$suite_home" bash "$repo/scripts/install.sh" "$@"; }

  if install_skills --targets agents,invalid grill; then
    fail "invalid target accepted"
  fi
  [[ ! -e "$agents" ]] || fail "partial install before target validation"
  install_skills --dry-run grill
  [[ ! -e "$agents" ]] || fail "dry-run created a client directory"
  mkdir -p "$external/skill" "$agents/$reviewer"
  ln -s "$external/skill" "$agents/$clarifier"
  ln -s "$external/missing" "$agents/$design"
  [[ -L "$agents/$clarifier" && -L "$agents/$design" ]] || fail "test setup requires real directory symlinks"
  ln -s "$skill" "$agents/$controls"
  printf 'existing\n' > "$agents/$reviewer/keep"

  install_skills --targets agents,codex grill
  [[ "$(readlink "$agents/$clarifier")" == "$external/skill" ]] || fail "installation replaced an external symlink"
  [[ -L "$codex/$clarifier" && "$codex/$clarifier" -ef "$skill" ]] || fail "installation did not link the Codex skill"
  install_skills yagni-ladder design-audit-implement
  [[ -f "$agents/$reviewer/keep" && ! -L "$agents/$reviewer" ]] || fail "installation replaced an existing directory"
  [[ "$(readlink "$agents/$design")" == "$external/missing" ]] || fail "installation replaced a dangling external symlink"

  install_skills --targets codex grill
  [[ -L "$codex/$clarifier" && "$codex/$clarifier" -ef "$skill" ]] || fail "reinstall changed the existing link"
  if install_skills --targets codex,invalid --uninstall grill; then
    fail "invalid uninstall target accepted"
  fi
  [[ -L "$codex/$clarifier" ]] || fail "partial uninstall before target validation"
  install_skills --targets codex --uninstall --dry-run grill
  [[ -L "$codex/$clarifier" ]] || fail "uninstall dry-run removed the link"
  install_skills --targets agents,codex --uninstall grill yagni-ladder design-audit-implement ai-native-engineering-control
  [[ ! -L "$codex/$clarifier" && ! -e "$codex/$clarifier" ]] || fail "uninstall kept the repository link"
  [[ "$(readlink "$agents/$clarifier")" == "$external/skill" ]] || fail "uninstall removed an external link"
  [[ "$(readlink "$agents/$design")" == "$external/missing" ]] || fail "uninstall removed a dangling external link"
  [[ -f "$agents/$reviewer/keep" ]] || fail "uninstall removed an existing directory"
  [[ "$(readlink "$agents/$controls")" == "$skill" ]] || fail "uninstall removed a link to another skill"
  if [[ "$clarifier" != grill ]]; then
    ln -s "$repo/skills/engineering/grill" "$codex/grill"
    ln -s "$external/missing" "$agents/grill"
    install_skills --targets codex engineering/grill
    [[ -L "$codex/$clarifier" && ! -e "$codex/grill" ]] || fail "legacy selector created duplicate skills"
    install_skills --targets agents,codex --uninstall --dry-run "$clarifier"
    [[ -L "$codex/grill" ]] || fail "dry-run removed a former link"
    install_skills --targets agents,codex --uninstall "$clarifier"
    [[ ! -L "$codex/grill" && ! -L "$codex/$clarifier" ]] || fail "uninstall kept owned links"
    [[ "$(readlink "$agents/grill")" == "$external/missing" ]] || fail "uninstall removed foreign legacy link"
  fi
}

run_copy_suite() {
  local label="$1"
  shift
  local mode_args=("$@")
  local suite_home="$test_home/copy-suite-$label"
  mkdir -p "$suite_home"
  local external="$suite_home/external"
  local agents="$suite_home/.agents/skills"
  local codex="$suite_home/.codex/skills"
  install_skills() { HOME="$suite_home" bash "$repo/scripts/install.sh" "$@"; }

  if install_skills --mode invalid grill; then
    fail "invalid mode accepted"
  fi
  [[ ! -e "$agents" ]] || fail "partial install before mode validation"
  if install_skills "${mode_args[@]}" --targets agents,invalid grill; then
    fail "invalid target accepted in copy mode"
  fi
  [[ ! -e "$agents" ]] || fail "partial copy install before target validation"
  install_skills "${mode_args[@]}" --dry-run grill
  [[ ! -e "$agents" ]] || fail "copy dry-run created a client directory"

  mkdir -p "$agents/$reviewer" "$agents/$clarifier" "$agents/$design" "$agents/$controls"
  printf 'existing\n' > "$agents/$reviewer/keep"
  printf 'external-copy\n' > "$agents/$clarifier/keep"
  printf '%s\n' "$external/skill" > "$agents/$clarifier/$marker"
  printf 'dangling-copy\n' > "$agents/$design/keep"
  printf '%s\n' "$external/missing" > "$agents/$design/$marker"
  printf 'other-skill-copy\n' > "$agents/$controls/keep"
  printf '%s\n' "$skill" > "$agents/$controls/$marker"

  install_skills "${mode_args[@]}" --targets agents,codex grill
  [[ -f "$agents/$clarifier/keep" && "$(<"$agents/$clarifier/$marker")" == "$external/skill" ]] || fail "copy install replaced an external managed copy"
  [[ -d "$codex/$clarifier" && ! -L "$codex/$clarifier" ]] || fail "copy install did not create a directory copy"
  [[ -f "$codex/$clarifier/SKILL.md" && "$(<"$codex/$clarifier/$marker")" == "$skill" ]] || fail "copy install missing SKILL.md or ownership marker"
  cmp -s "$skill/SKILL.md" "$codex/$clarifier/SKILL.md" || fail "copied SKILL.md differs from source"

  install_skills "${mode_args[@]}" yagni-ladder design-audit-implement
  [[ -f "$agents/$reviewer/keep" && ! -e "$agents/$reviewer/$marker" ]] || fail "copy install replaced an unmanaged directory"
  [[ -f "$agents/$design/keep" && "$(<"$agents/$design/$marker")" == "$external/missing" ]] || fail "copy install replaced a foreign managed copy"

  install_skills "${mode_args[@]}" --targets codex grill
  [[ -d "$codex/$clarifier" && "$(<"$codex/$clarifier/$marker")" == "$skill" ]] || fail "copy reinstall changed the existing copy"
  if install_skills --targets codex,invalid --uninstall grill; then
    fail "invalid uninstall target accepted for copy"
  fi
  [[ -d "$codex/$clarifier" ]] || fail "partial copy uninstall before target validation"
  install_skills --targets codex --uninstall --dry-run grill
  [[ -d "$codex/$clarifier" ]] || fail "copy uninstall dry-run removed the copy"

  install_skills --targets agents,codex --uninstall grill yagni-ladder design-audit-implement ai-native-engineering-control
  [[ ! -e "$codex/$clarifier" ]] || fail "uninstall kept the repo-managed copy"
  [[ -f "$agents/$clarifier/keep" ]] || fail "uninstall removed an external managed copy"
  [[ -f "$agents/$design/keep" ]] || fail "uninstall removed a foreign managed copy"
  [[ -f "$agents/$reviewer/keep" ]] || fail "uninstall removed an unmanaged directory"
  [[ -f "$agents/$controls/keep" ]] || fail "uninstall removed a managed copy for another skill"

  if [[ "$clarifier" != grill ]]; then
    mkdir -p "$codex/grill" "$agents/grill"
    printf '%s\n' "$repo/skills/engineering/grill" > "$codex/grill/$marker"
    printf 'foreign-legacy\n' > "$agents/grill/keep"
    printf '%s\n' "$external/missing" > "$agents/grill/$marker"
    install_skills "${mode_args[@]}" --targets codex engineering/grill
    [[ -d "$codex/$clarifier" && -f "$codex/$clarifier/$marker" ]] || fail "legacy copy install did not create canonical skill"
    install_skills --targets agents,codex --uninstall --dry-run "$clarifier"
    [[ -d "$codex/grill" && -d "$codex/$clarifier" ]] || fail "copy uninstall dry-run removed owned copies"
    install_skills --targets agents,codex --uninstall "$clarifier"
    [[ ! -e "$codex/grill" && ! -e "$codex/$clarifier" ]] || fail "uninstall kept owned copies"
    [[ -f "$agents/grill/keep" ]] || fail "uninstall removed foreign legacy managed copy"
  fi
}

probe_native_symlinks() {
  local probe_dir="$test_home/native-probe"
  mkdir -p "$probe_dir/src"
  (
    if [[ "$OSTYPE" == cygwin || "$OSTYPE" == msys* ]]; then
      export MSYS=winsymlinks:nativestrict
    fi
    ln -sn "$probe_dir/src" "$probe_dir/link" >/dev/null 2>&1 \
      && [[ -L "$probe_dir/link" && "$(readlink "$probe_dir/link" || true)" == "$probe_dir/src" ]]
  )
}

if probe_native_symlinks; then
  run_symlink_suite
  run_copy_suite explicit --mode copy
  printf 'Installer integration passed (native symlinks + copy fallback).\n'
else
  run_copy_suite auto-fallback
  strict_home="$test_home/strict-symlink"
  mkdir -p "$strict_home"
  if HOME="$strict_home" bash "$repo/scripts/install.sh" --mode symlink --targets codex grill >/dev/null 2>&1; then
    fail "strict symlink mode succeeded without native symlink support"
  fi
  [[ ! -e "$strict_home/.codex" ]] || fail "strict symlink mode created client directory on failure"
  (
    export MSYS=winsymlinks:sys
    run_symlink_suite
  )
  printf 'Installer integration passed (auto copy fallback + MSYS winsymlinks:sys symlink path; native NTFS symlinks unavailable).\n'
fi
