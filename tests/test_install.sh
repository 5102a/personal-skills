#!/usr/bin/env bash
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
temp_root="$(cd "${TMPDIR:-/tmp}" && pwd -P)"
test_home="$(mktemp -d "$temp_root/skill-install.XXXXXXXX")"
[[ "$(cd "$test_home" && pwd -P)" == "$temp_root"/skill-install.* ]]
trap 'rm -rf -- "$test_home"' EXIT

fail() { printf '%s\n' "$*" >&2; exit 1; }
install_skills() { HOME="$test_home" bash "$repo/scripts/install.sh" "$@"; }

external="$test_home/external"
agents="$test_home/.agents/skills"
codex="$test_home/.codex/skills"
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
printf 'Installer integration passed.\n'
