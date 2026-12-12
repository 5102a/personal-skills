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
skill="$repo/skills/engineering/grill"

if install_skills --targets agents,invalid grill; then
  fail "invalid target accepted"
fi
[[ ! -e "$agents" ]] || fail "partial install before target validation"
install_skills --dry-run grill
[[ ! -e "$agents" ]] || fail "dry-run created a client directory"
mkdir -p "$external/skill" "$agents/yagni-ladder"
ln -s "$external/skill" "$agents/grill"
ln -s "$external/missing" "$agents/design-audit-implement"
[[ -L "$agents/grill" && -L "$agents/design-audit-implement" ]] || fail "test setup requires real directory symlinks"
ln -s "$skill" "$agents/ai-native-engineering-control"
printf 'existing\n' > "$agents/yagni-ladder/keep"

install_skills --targets agents,codex grill
[[ "$(readlink "$agents/grill")" == "$external/skill" ]] || fail "installation replaced an external symlink"
[[ -L "$codex/grill" && "$codex/grill" -ef "$skill" ]] || fail "installation did not link the Codex skill"
install_skills yagni-ladder design-audit-implement
[[ -f "$agents/yagni-ladder/keep" && ! -L "$agents/yagni-ladder" ]] || fail "installation replaced an existing directory"
[[ "$(readlink "$agents/design-audit-implement")" == "$external/missing" ]] || fail "installation replaced a dangling external symlink"

install_skills --targets codex grill
[[ -L "$codex/grill" && "$codex/grill" -ef "$skill" ]] || fail "reinstall changed the existing link"
if install_skills --targets codex,invalid --uninstall grill; then
  fail "invalid uninstall target accepted"
fi
[[ -L "$codex/grill" ]] || fail "partial uninstall before target validation"
install_skills --targets codex --uninstall --dry-run grill
[[ -L "$codex/grill" ]] || fail "uninstall dry-run removed the link"
install_skills --targets agents,codex --uninstall grill yagni-ladder design-audit-implement ai-native-engineering-control
[[ ! -L "$codex/grill" && ! -e "$codex/grill" ]] || fail "uninstall kept the repository link"
[[ "$(readlink "$agents/grill")" == "$external/skill" ]] || fail "uninstall removed an external link"
[[ "$(readlink "$agents/design-audit-implement")" == "$external/missing" ]] || fail "uninstall removed a dangling external link"
[[ -f "$agents/yagni-ladder/keep" ]] || fail "uninstall removed an existing directory"
[[ "$(readlink "$agents/ai-native-engineering-control")" == "$skill" ]] || fail "uninstall removed a link to another skill"
printf 'Installer integration passed.\n'
