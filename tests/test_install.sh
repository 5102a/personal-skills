#!/usr/bin/env bash
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
temp_root="$(cd "${TMPDIR:-/tmp}" && pwd -P)"
test_home="$(mktemp -d "$temp_root/skill-install.XXXXXXXX")"
[[ "$(cd "$test_home" && pwd -P)" == "$temp_root"/skill-install.* ]]
trap 'rm -rf -- "$test_home"' EXIT

# Emulate a legacy shell only after pinning HOME and probe files to this
# fresh fixture. The installer itself has no test switch or HOME exception.
export HOME="$test_home" TMPDIR="$test_home" USERPROFILE="$test_home"
unset BASH_ENV
for key in "${!ORCA_@}"; do unset "$key"; done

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
  install_skills --target agents yagni-ladder design-audit-implement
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

  if install_skills --target agents --mode invalid grill; then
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

  install_skills "${mode_args[@]}" --target agents yagni-ladder design-audit-implement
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

run_strict_copy_suite() {
  local suite_home="$test_home/strict-copy-suite"
  mkdir -p "$suite_home"
  local external="$suite_home/external"
  local agents="$suite_home/.agents/skills"
  local codex="$suite_home/.codex/skills"
  local out err rc
  install_skills() { HOME="$suite_home" bash "$repo/scripts/install.sh" "$@"; }

  out="$(install_skills --help)"
  [[ "$out" == *"--strict"* ]] || fail "--help missing --strict flag"

  # Unknown skill: non-strict succeeds, strict fails before any writes
  err="$suite_home/err.txt"
  HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --targets agents,codex nonexistent-skill >"$suite_home/out.txt" 2>"$err"
  [[ "$(<"$err")" == *"Skip unknown skill: nonexistent-skill"* ]] || fail "non-strict missing unknown skill warning"
  rm -rf -- "$suite_home/.agents" "$suite_home/.codex"

  if HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --strict --targets agents,codex "$clarifier" nonexistent-skill >"$suite_home/out.txt" 2>"$err"; then
    fail "strict mode accepted unknown skill"
  fi
  [[ "$(<"$err")" == *"Skip unknown skill: nonexistent-skill"* ]] || fail "strict unknown skill missing warning"
  [[ "$(<"$err")" == *"[strict] Preflight failed"* ]] || fail "strict unknown skill missing preflight summary"
  [[ ! -e "$agents" && ! -e "$codex" ]] || fail "strict unknown skill modified target directories"

  # Clean install + idempotent strict reinstall
  install_skills --mode copy --strict --targets agents "$clarifier"
  [[ -d "$agents/$clarifier" && -f "$agents/$clarifier/$marker" ]] || fail "strict copy install failed"
  out="$(HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --strict --targets agents "$clarifier" 2>"$err")"
  [[ "$out" == *"[skip] already copied"* ]] || fail "strict copy reinstall did not report [skip] already copied"

  # Content drift in SKILL.md: non-strict warns and preserves; strict fails with no partial write to codex
  printf '\n# drifted\n' >> "$agents/$clarifier/SKILL.md"
  HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --targets agents "$clarifier" >"$suite_home/out.txt" 2>"$err"
  [[ "$(<"$err")" == *"[drift]"* ]] || fail "non-strict copy drift did not emit [drift]"
  grep -q '# drifted' "$agents/$clarifier/SKILL.md" || fail "non-strict copy drift overwrote local file"

  if HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --strict --dry-run --targets agents,codex "$clarifier" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict dry-run accepted copy drift"
  fi
  [[ "$(<"$err")" == *"[drift]"* ]] || fail "strict dry-run copy drift missing [drift]"
  [[ ! -e "$codex" ]] || fail "strict dry-run touched codex"

  if HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --strict --targets agents,codex "$clarifier" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict mode accepted copy content drift"
  fi
  [[ "$(<"$err")" == *"[drift]"* && ! -e "$codex" ]] || fail "strict copy drift wrote to codex or lacked [drift]"

  # Restore SKILL.md and test extra-file drift
  cp -- "$skill/SKILL.md" "$agents/$clarifier/SKILL.md"
  install_skills --mode copy --strict --targets agents "$clarifier"
  printf 'unexpected\n' > "$agents/$clarifier/extra.txt"
  if HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --strict --targets agents "$clarifier" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict mode accepted extra-file drift"
  fi
  [[ "$(<"$err")" == *"[drift]"* ]] || fail "extra-file drift missing [drift]"
  rm -- "$agents/$clarifier/extra.txt"

  # Test missing-file drift
  rm -- "$agents/$clarifier/SKILL.md"
  if HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --strict --targets agents "$clarifier" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict mode accepted missing-file drift"
  fi
  [[ "$(<"$err")" == *"[drift]"* ]] || fail "missing-file drift missing [drift]"
  cp -- "$skill/SKILL.md" "$agents/$clarifier/SKILL.md"

  # Conflict: unmanaged dir and foreign managed copy
  mkdir -p "$external/skill" "$agents/$reviewer" "$agents/$design"
  printf 'keep\n' > "$agents/$reviewer/keep"
  printf 'foreign\n' > "$agents/$design/keep"
  printf '%s\n' "$external/skill" > "$agents/$design/$marker"

  if HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --strict --targets agents,codex "$reviewer" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict mode accepted unmanaged conflict"
  fi
  [[ "$(<"$err")" == *"[preserve]"* && ! -e "$codex" ]] || fail "strict unmanaged conflict did not abort before writing codex"

  if HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --strict --targets agents,codex "$design" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict mode accepted foreign managed copy conflict"
  fi
  [[ "$(<"$err")" == *"[preserve]"* && ! -e "$codex" ]] || fail "strict foreign copy conflict did not abort before writing codex"

  # Strict uninstall conflict must abort before removing owned copy in codex
  install_skills --mode copy --strict --targets codex "$clarifier"
  if HOME="$suite_home" bash "$repo/scripts/install.sh" --uninstall --strict --targets agents,codex "$reviewer" "$clarifier" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict uninstall accepted conflict"
  fi
  [[ -d "$codex/$clarifier" && -f "$agents/$reviewer/keep" ]] || fail "strict uninstall modified targets despite conflict"

  # Strict uninstall of already-absent skill succeeds
  install_skills --uninstall --strict --targets codex "$controls"
  rc=$?
  [[ "$rc" -eq 0 ]] || fail "strict uninstall of absent skill failed"
}

run_strict_symlink_suite() {
  local suite_home="$test_home/strict-symlink-suite"
  mkdir -p "$suite_home"
  local external="$suite_home/external"
  local agents="$suite_home/.agents/skills"
  local codex="$suite_home/.codex/skills"
  local out err
  err="$suite_home/err.txt"
  install_skills() { HOME="$suite_home" bash "$repo/scripts/install.sh" "$@"; }

  install_skills --mode symlink --strict --targets agents "$clarifier"
  [[ -L "$agents/$clarifier" ]] || fail "strict symlink install failed"
  out="$(HOME="$suite_home" bash "$repo/scripts/install.sh" --mode symlink --strict --targets agents "$clarifier" 2>"$err")"
  [[ "$out" == *"[skip] already linked"* ]] || fail "strict symlink reinstall did not report [skip] already linked"

  # Mode mismatch: symlink present, copy mode requested
  if HOME="$suite_home" bash "$repo/scripts/install.sh" --mode copy --strict --targets agents,codex "$clarifier" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict copy mode accepted existing symlink"
  fi
  [[ "$(<"$err")" == *"[drift]"* && -L "$agents/$clarifier" && ! -e "$codex" ]] || fail "strict copy mode mishandled symlink drift"

  # Mode mismatch: managed copy present, symlink mode requested
  install_skills --mode copy --strict --targets agents "$reviewer"
  if HOME="$suite_home" bash "$repo/scripts/install.sh" --mode symlink --strict --targets agents,codex "$reviewer" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict symlink mode accepted existing managed copy"
  fi
  [[ "$(<"$err")" == *"[drift]"* && -d "$agents/$reviewer" && ! -L "$agents/$reviewer" && ! -e "$codex" ]] || fail "strict symlink mode mishandled managed copy drift"

  # External symlink conflict
  mkdir -p "$external/skill"
  ln -s "$external/skill" "$agents/$design"
  if HOME="$suite_home" bash "$repo/scripts/install.sh" --mode symlink --strict --targets agents,codex "$design" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict symlink mode accepted external symlink conflict"
  fi
  [[ "$(<"$err")" == *"[preserve]"* && ! -e "$codex" ]] || fail "strict symlink conflict did not abort before writing codex"

  # Strict uninstall conflict aborts before removing owned link in codex
  install_skills --mode symlink --strict --targets codex "$clarifier"
  if HOME="$suite_home" bash "$repo/scripts/install.sh" --uninstall --strict --targets agents,codex "$design" "$clarifier" >"$suite_home/out.txt" 2>"$err"; then
    fail "strict symlink uninstall accepted conflict"
  fi
  [[ -L "$codex/$clarifier" && "$(readlink "$agents/$design")" == "$external/skill" ]] || fail "strict symlink uninstall modified targets despite conflict"
}

make_wrapper() {
  local wrapper_path="$1"
  local body="$2"
  printf '#!/usr/bin/env bash\n%s\n' "$body" > "$wrapper_path"
  chmod +x "$wrapper_path"
}

# Catch transient probes as well as persistent directory or content changes.
check_read_only() {
  local expected="$1" rc=0 output before after
  shift
  before="$(find "$fixture" -print -type f -exec cksum {} + | LC_ALL=C sort)"
  output="$(PATH="$audit_bin:$PATH" bash "$repo/scripts/install.sh" "$@" 2>&1)" || rc=$?
  [[ "$rc" -eq "$expected" ]] || fail "expected $expected for [$*], got $rc: $output"
  [[ -n "$output" && ! -e "$audit_log" ]] || fail "missing diagnostic or attempted write for [$*]: $output"
  after="$(find "$fixture" -print -type f -exec cksum {} + | LC_ALL=C sort)"
  [[ "$before" == "$after" ]] || fail "tree changed for [$*]"
}

run_isolation_suite() (
  local fixture="$test_home/isolation" audit_bin="$test_home/audit-bin" tool key path
  export audit_log="$test_home/write-attempt"
  export HOME="$fixture/home" TMPDIR="$fixture/tmp"
  mkdir -p "$HOME" "$TMPDIR" "$audit_bin"
  for tool in mkdir ln cp mv rm rmdir; do
    make_wrapper "$audit_bin/$tool" 'printf "%s\n" "$0" >> "$audit_log"; exit 1'
  done
  check_read_only 1
  check_read_only 1 "$clarifier"
  check_read_only 1 --uninstall
  check_read_only 1 --target agents
  check_read_only 1 --targets agents --all
  check_read_only 1 --all --legacy-global
  check_read_only 1 --target agents --legacy-global
  check_read_only 1 --target agents --category writing
  check_read_only 1 --target agents --category writing,unknown --legacy-global
  check_read_only 1 --target agents --category '' --legacy-global
  check_read_only 1 --target agents --all --legacy-global "$clarifier"
  check_read_only 1 --target orca "$clarifier"
  check_read_only 1 --target OrCa "$clarifier"
  check_read_only 1 --target "$fixture/.orca/bots/demo" "$clarifier"
  check_read_only 1 --target agents,orca "$clarifier"
  check_read_only 1 --targets agents,ORCA "$clarifier"
  check_read_only 1 --targets "agents orca" "$clarifier"
  check_read_only 1 --target agents orca "$clarifier"
  check_read_only 1 --target agents unknown-client "$clarifier"
  check_read_only 1 --strict --target agents unknown-client "$clarifier"
  check_read_only 1 --targets agents unknown-client "$clarifier"
  check_read_only 1 --targets invalid --targets agents "$clarifier"
  check_read_only 1 --target orca --target agents "$clarifier"
  check_read_only 1 --target agents --targets orca "$clarifier"
  check_read_only 1 --target agents --target codex "$clarifier"
  check_read_only 1 --targets agents,,codex "$clarifier"
  check_read_only 1 --targets agents,agents "$clarifier"
  check_read_only 1 --targets=orca "$clarifier"
  check_read_only 1 --dry-run --target ORCA "$clarifier"
  check_read_only 1 --list --targets orca,agents
  check_read_only 0 --list
  check_read_only 0 --dry-run
  [[ ! -e "$HOME/.agents" ]] || fail "read-only commands created a client"

  bash "$repo/scripts/install.sh" --target agents --mode copy "$clarifier"
  local copy="$HOME/.agents/skills/$clarifier"
  [[ -f "$copy/$marker" ]] || fail "explicit install missing marker"
  for key in ORCA_SESSION_ID ORCA_AGENT_SESSION_ID ORCA_TERMINAL_HANDLE ORCA_CLI_COMMAND; do
    export "$key=fixture"
    check_read_only 1 --target codex --mode copy "$clarifier"
    check_read_only 1 --target agents --uninstall "$clarifier"
    check_read_only 1 --target agents --all --legacy-global
    check_read_only 0 --list
    check_read_only 0 --dry-run "$clarifier"
    check_read_only 0 --dry-run --mode symlink "$clarifier"
    check_read_only 0 --uninstall --dry-run "$clarifier"
    unset "$key"
  done
  check_read_only 1 --target agents --uninstall --all
  cmp -s "$copy/SKILL.md" "$skill/SKILL.md" || fail "refused request changed installed bytes"
  bash "$repo/scripts/install.sh" --target agents --uninstall "$clarifier"
  [[ ! -e "$copy" ]] || fail "explicit uninstall left a managed copy"

  for path in .OrCa/bots/demo Orca/workspaces/example orca/sessions/example; do
    mkdir -p "$fixture/$path"
    HOME="$fixture/$path" check_read_only 1 --target agents --mode copy "$clarifier"
    TMPDIR="$fixture/$path" check_read_only 1 --target agents "$clarifier"
  done
  bash "$repo/scripts/install.sh" --target claude --category writing --legacy-global --mode copy >/dev/null
  [[ -f "$HOME/.claude/skills/workplace-writer/$marker" && ! -e "$HOME/.claude/skills/$clarifier" ]] || fail "wrong category scope"
  bash "$repo/scripts/install.sh" --target trae --all --legacy-global --mode copy >/dev/null
  [[ -f "$HOME/.trae/skills/workplace-writer/$marker" && -f "$HOME/.trae/skills/$clarifier/$marker" ]] || fail "bulk selection incomplete"
  bash "$repo/scripts/install.sh" --target trae --all --legacy-global --uninstall >/dev/null
  [[ -z "$(ls -A "$HOME/.trae/skills")" ]] || fail "bulk uninstall left managed skills"
)

run_redirect_suite() (
  local fixture="$test_home/redirect" audit_bin="$test_home/audit-bin"
  export audit_log="$test_home/write-attempt"
  export HOME="$fixture/home" TMPDIR="$fixture/tmp"
  local bot="$fixture/.orca/bots/demo" copy="$HOME/.agents/skills/$clarifier"
  mkdir -p "$bot/skills/$clarifier" "$HOME/.trae" "$TMPDIR"
  printf '%s\n' "$skill" > "$bot/skills/$clarifier/$marker"
  printf 'keep\n' > "$bot/skills/$clarifier/keep"
  ln -s "$bot" "$fixture/alias"
  ln -s "$fixture/alias" "$HOME/.codex"
  ln -s "$fixture/alias/skills" "$HOME/.trae/skills"
  check_read_only 1 --targets agents,codex "$reviewer"
  check_read_only 1 --target trae --mode copy "$reviewer"
  HOME="$fixture/alias" check_read_only 1 --target agents "$reviewer"
  TMPDIR="$fixture/alias" check_read_only 1 --target agents "$reviewer"
  bash "$repo/scripts/install.sh" --target agents --mode copy "$clarifier"
  check_read_only 1 --targets agents,codex --uninstall "$clarifier"
  check_read_only 1 --target trae --uninstall "$clarifier"
  [[ ! -e "$bot/skills/$reviewer" && ! -e "$HOME/.agents/skills/$reviewer" ]] || fail "redirected install wrote a skill"
  ln -s "$fixture/alias/skills/$clarifier" "$HOME/.agents/skills/$reviewer"
  check_read_only 1 --target agents "$reviewer"
  check_read_only 1 --target agents --uninstall "$reviewer"
  [[ "$(<"$bot/skills/$clarifier/keep")" == keep && -f "$copy/$marker" ]] || fail "redirected uninstall changed content"
  [[ "$(readlink "$HOME/.agents/skills/$reviewer")" == "$fixture/alias/skills/$clarifier" ]] || fail "changed protected link"
)

run_copy_rollback_suite() {
  local suite_root="$test_home/rollback-copy-suite"
  local real_cp real_mv real_mkdir
  real_cp="$(command -v cp)"
  real_mv="$(command -v mv)"
  real_mkdir="$(command -v mkdir)"

  # 1. Fake cp fails on second skill in second target
  local h1="$suite_root/fail-cp"
  local bin1="$h1/bin"
  mkdir -p "$bin1" "$h1/home/.agents/skills/preexisting"
  printf 'keep-me\n' > "$h1/home/.agents/skills/preexisting/keep"
  make_wrapper "$bin1/cp" "if [[ \"\$*\" == *\"/.codex/skills/.skill-copy.\"* && \"\$*\" == *\"/$reviewer/.\"* ]]; then echo 'fake cp failure' >&2; exit 1; fi
exec \"$real_cp\" \"\$@\""

  if HOME="$h1/home" PATH="$bin1:$PATH" bash "$repo/scripts/install.sh" --mode copy --targets agents,codex "$clarifier" "$reviewer" >"$h1/out.txt" 2>"$h1/err.txt"; then
    fail "fake cp failure unexpectedly succeeded"
  fi
  [[ "$(<"$h1/err.txt")" == *"[rollback]"* ]] || fail "fake cp failure missing [rollback] log"
  [[ ! -e "$h1/home/.agents/skills/$clarifier" ]] || fail "fake cp rollback left first skill in agents"
  [[ ! -e "$h1/home/.agents/skills/$reviewer" ]] || fail "fake cp rollback left second skill in agents"
  [[ ! -e "$h1/home/.codex" ]] || fail "fake cp rollback left created .codex dir"
  [[ -f "$h1/home/.agents/skills/preexisting/keep" ]] || fail "fake cp rollback deleted pre-existing file"
  local leftover_cp
  leftover_cp="$(find "$h1/home" -name '.skill-copy.*' -print)"
  [[ -z "$leftover_cp" ]] || fail "fake cp rollback left temp dir: $leftover_cp"

  # 2. Fake mv fails on second target during copy install
  local h2="$suite_root/fail-mv"
  local bin2="$h2/bin"
  mkdir -p "$bin2" "$h2/home/.agents/skills/preexisting"
  printf 'keep-me\n' > "$h2/home/.agents/skills/preexisting/keep"
  make_wrapper "$bin2/mv" "if [[ \"\$*\" == *\"/.codex/skills/$clarifier\"* ]]; then echo 'fake mv failure' >&2; exit 1; fi
exec \"$real_mv\" \"\$@\""

  if HOME="$h2/home" PATH="$bin2:$PATH" bash "$repo/scripts/install.sh" --mode copy --targets agents,codex "$clarifier" >"$h2/out.txt" 2>"$h2/err.txt"; then
    fail "fake mv failure unexpectedly succeeded"
  fi
  [[ "$(<"$h2/err.txt")" == *"[rollback]"* ]] || fail "fake mv failure missing [rollback] log"
  [[ ! -e "$h2/home/.agents/skills/$clarifier" ]] || fail "fake mv rollback left skill in agents"
  [[ ! -e "$h2/home/.codex" ]] || fail "fake mv rollback left created .codex dir"
  [[ -f "$h2/home/.agents/skills/preexisting/keep" ]] || fail "fake mv rollback deleted pre-existing file"
  local leftover_mv
  leftover_mv="$(find "$h2/home" -name '.skill-copy.*' -print)"
  [[ -z "$leftover_mv" ]] || fail "fake mv rollback left temp dir: $leftover_mv"

  # 3. Fake mkdir fails on second target directory creation
  local h3="$suite_root/fail-mkdir"
  local bin3="$h3/bin"
  mkdir -p "$bin3" "$h3/home"
  make_wrapper "$bin3/mkdir" "if [[ \"\$*\" == *\"/.codex/skills\"* ]]; then echo 'fake mkdir failure' >&2; exit 1; fi
exec \"$real_mkdir\" \"\$@\""

  if HOME="$h3/home" PATH="$bin3:$PATH" bash "$repo/scripts/install.sh" --mode copy --targets agents,codex "$clarifier" >"$h3/out.txt" 2>"$h3/err.txt"; then
    fail "fake mkdir failure unexpectedly succeeded"
  fi
  [[ "$(<"$h3/err.txt")" == *"[rollback]"* ]] || fail "fake mkdir failure missing [rollback] log"
  [[ ! -e "$h3/home/.agents" && ! -e "$h3/home/.codex" ]] || fail "fake mkdir rollback left created client directories"

  # 4. Fake mv fails on second target during uninstall of managed copies -> restores first target
  local h4="$suite_root/fail-uninstall-mv"
  local bin4="$h4/bin"
  mkdir -p "$bin4" "$h4/home"
  HOME="$h4/home" bash "$repo/scripts/install.sh" --mode copy --targets agents,codex "$clarifier"
  make_wrapper "$bin4/mv" "if [[ \"\$*\" == *\"/.codex/skills/$clarifier\"* ]]; then echo 'fake uninstall mv failure' >&2; exit 1; fi
exec \"$real_mv\" \"\$@\""

  if HOME="$h4/home" PATH="$bin4:$PATH" bash "$repo/scripts/install.sh" --uninstall --targets agents,codex "$clarifier" >"$h4/out.txt" 2>"$h4/err.txt"; then
    fail "fake uninstall mv failure unexpectedly succeeded"
  fi
  [[ "$(<"$h4/err.txt")" == *"[rollback]"* ]] || fail "fake uninstall mv missing [rollback] log"
  [[ -d "$h4/home/.agents/skills/$clarifier" && -f "$h4/home/.agents/skills/$clarifier/$marker" ]] || fail "fake uninstall mv did not restore agents copy"
  cmp -s "$skill/SKILL.md" "$h4/home/.agents/skills/$clarifier/SKILL.md" || fail "restored copy SKILL.md differs from source"
  [[ -d "$h4/home/.codex/skills/$clarifier" ]] || fail "fake uninstall mv removed codex copy"
  local leftover_bak
  leftover_bak="$(find "$h4/home" -name '.skill-backup.*' -print)"
  [[ -z "$leftover_bak" ]] || fail "fake uninstall mv left backup dir: $leftover_bak"
}

run_symlink_rollback_suite() {
  local suite_root="$test_home/rollback-symlink-suite"
  local real_ln real_rm
  real_ln="$(command -v ln)"
  real_rm="$(command -v rm)"

  # 1. Fake ln fails on second skill in second target; verify reverse-order rollback
  local h1="$suite_root/fail-ln"
  local bin1="$h1/bin"
  mkdir -p "$bin1" "$h1/home/.agents/skills/preexisting"
  printf 'keep-me\n' > "$h1/home/.agents/skills/preexisting/keep"
  make_wrapper "$bin1/ln" "if [[ \"\$*\" == *\"/.codex/skills/$reviewer\"* ]]; then echo 'fake ln failure' >&2; exit 1; fi
exec \"$real_ln\" \"\$@\""

  if HOME="$h1/home" PATH="$bin1:$PATH" bash "$repo/scripts/install.sh" --mode symlink --targets agents,codex "$clarifier" "$reviewer" >"$h1/out.txt" 2>"$h1/err.txt"; then
    fail "fake ln failure unexpectedly succeeded"
  fi
  local err1
  err1="$(<"$h1/err.txt")"
  [[ "$err1" == *"[rollback]"* ]] || fail "fake ln failure missing [rollback] log"
  [[ ! -e "$h1/home/.agents/skills/$clarifier" && ! -L "$h1/home/.agents/skills/$clarifier" ]] || fail "fake ln rollback left first agents link"
  [[ ! -e "$h1/home/.agents/skills/$reviewer" && ! -L "$h1/home/.agents/skills/$reviewer" ]] || fail "fake ln rollback left second agents link"
  [[ ! -e "$h1/home/.codex" ]] || fail "fake ln rollback left created .codex dir"
  [[ -f "$h1/home/.agents/skills/preexisting/keep" ]] || fail "fake ln rollback deleted pre-existing file"

  # Verify reverse order in rollback log (codex/$clarifier before agents/$reviewer before agents/$clarifier)
  local line_codex line_agents_rev line_agents_cla
  line_codex="$(printf '%s\n' "$err1" | grep -n "Removed link .*/.codex/skills/$clarifier" | cut -d: -f1)"
  line_agents_rev="$(printf '%s\n' "$err1" | grep -n "Removed link .*/.agents/skills/$reviewer" | cut -d: -f1)"
  line_agents_cla="$(printf '%s\n' "$err1" | grep -n "Removed link .*/.agents/skills/$clarifier" | cut -d: -f1)"
  [[ -n "$line_codex" && -n "$line_agents_rev" && -n "$line_agents_cla" ]] || fail "missing expected reverse-order rollback lines"
  [[ "$line_codex" -lt "$line_agents_rev" && "$line_agents_rev" -lt "$line_agents_cla" ]] || fail "rollback did not execute in reverse order"

  # 2. Fake rm fails on second target during symlink uninstall -> restores first target link
  local h2="$suite_root/fail-uninstall-rm"
  local bin2="$h2/bin"
  mkdir -p "$bin2" "$h2/home"
  HOME="$h2/home" bash "$repo/scripts/install.sh" --mode symlink --targets agents,codex "$clarifier"
  make_wrapper "$bin2/rm" "if [[ \"\$*\" == *\"/.codex/skills/$clarifier\"* ]]; then echo 'fake rm failure' >&2; exit 1; fi
exec \"$real_rm\" \"\$@\""

  if HOME="$h2/home" PATH="$bin2:$PATH" bash "$repo/scripts/install.sh" --uninstall --targets agents,codex "$clarifier" >"$h2/out.txt" 2>"$h2/err.txt"; then
    fail "fake rm failure unexpectedly succeeded"
  fi
  [[ "$(<"$h2/err.txt")" == *"[rollback]"* ]] || fail "fake rm failure missing [rollback] log"
  [[ -L "$h2/home/.agents/skills/$clarifier" && "$(readlink "$h2/home/.agents/skills/$clarifier")" == "$skill" ]] || fail "fake rm rollback did not restore agents link"
  [[ -L "$h2/home/.codex/skills/$clarifier" ]] || fail "fake rm failure removed codex link"
}

# PMO-only skills (skills/pmo/* and project-portfolio-coordinator) never reach a
# client: bulk selectors skip them, naming one fails before any write, and the
# Orca refusal stays in force. Uses a synthetic checkout so the real tree is untouched.
run_pmo_isolation_suite() (
  local fixture="$test_home/pmo" repo_copy="$test_home/pmo-repo"
  local pmo_name=project-portfolio-coordinator pmo_group_skill=pmo-risk-register
  local out err rc args
  export HOME="$fixture/home" TMPDIR="$fixture/tmp"
  unset BASH_ENV
  for key in "${!ORCA_@}"; do unset "$key"; done
  mkdir -p "$HOME" "$TMPDIR" "$repo_copy/scripts" \
    "$repo_copy/skills/engineering/$pmo_name" "$repo_copy/skills/pmo/$pmo_group_skill"
  cp -- "$repo/scripts/install.sh" "$repo_copy/scripts/install.sh"
  cp -- "$repo/scripts/skill-names.tsv" "$repo_copy/scripts/skill-names.tsv"
  cp -R -- "$repo/skills/writing" "$repo_copy/skills/writing"
  cp -R -- "$repo/skills/engineering/engineering-controls-auditor" "$repo_copy/skills/engineering/engineering-controls-auditor"
  printf -- '---\nname: %s\ndescription: Synthetic PMO skill\n---\n# %s\n' \
    "$pmo_name" "$pmo_name" > "$repo_copy/skills/engineering/$pmo_name/SKILL.md"
  printf -- '---\nname: %s\ndescription: Synthetic PMO group skill\n---\n# %s\n' \
    "$pmo_group_skill" "$pmo_group_skill" > "$repo_copy/skills/pmo/$pmo_group_skill/SKILL.md"
  local install="$repo_copy/scripts/install.sh"
  local agents="$HOME/.agents/skills" codex="$HOME/.codex/skills"
  pmo_install() {
    rc=0
    out="$(bash "$install" "$@" 2>"$fixture/err.txt")" || rc=$?
    err="$(<"$fixture/err.txt")"
  }
  pmo_absent() {
    local root
    for root in "$agents" "$codex"; do
      [[ ! -e "$root/$pmo_name" && ! -L "$root/$pmo_name"
         && ! -e "$root/$pmo_group_skill" && ! -L "$root/$pmo_group_skill" ]] \
        || fail "PMO skill reached $root"
    done
    [[ -z "$(find "$HOME" \( -name '.skill-copy.*' -o -name '.skill-backup.*' \) -print)" ]] \
      || fail "PMO refusal left staging"
  }

  pmo_install --list
  [[ "$rc" -eq 0 && "$out" == *"engineering/$pmo_name"$'\n'* && "$out" == *"pmo/$pmo_group_skill"* ]] \
    || fail "--list no longer reports PMO skills"
  [[ ! -e "$HOME/.agents" ]] || fail "--list created a client"

  # Bulk previews and installs skip PMO skills in every mode.
  # <preview args>|<shared skill that must still be planned>
  for args in \
    "--dry-run --target agents --all --legacy-global|workplace-writer" \
    "--dry-run|workplace-writer" \
    "--dry-run --targets agents,codex --category engineering --legacy-global|engineering-controls-auditor"; do
    pmo_install ${args%%|*}
    [[ "$rc" -eq 0 ]] || fail "bulk preview failed: [$args] $err"
    [[ "$out" == *"${args##*|}"* ]] || fail "bulk preview dropped shared skills: [$args]"
    [[ "$out" != *"$pmo_name"* && "$out" != *"$pmo_group_skill"* ]] || fail "bulk preview planned a PMO skill: [$args]"
    [[ "$err" == *"[pmo] Excluded from bulk selection: engineering/$pmo_name"* ]] || fail "bulk preview missing [pmo] exclusion: [$args]"
    [[ ! -e "$HOME/.agents" && ! -e "$HOME/.codex" ]] || fail "bulk preview wrote a client: [$args]"
  done
  for args in \
    "--target agents --all --legacy-global --mode copy" \
    "--target codex --category engineering --legacy-global --mode copy"; do
    pmo_install ${args}
    [[ "$rc" -eq 0 ]] || fail "bulk install failed: [$args] $err"
    [[ "$err" == *"[pmo] Excluded"* ]] || fail "bulk install missing [pmo] exclusion: [$args]"
    pmo_absent
  done
  [[ -f "$agents/workplace-writer/$marker" && -f "$agents/engineering-controls-auditor/$marker" ]] \
    || fail "--all did not install non-PMO skills"
  [[ ! -e "$codex/workplace-writer" && -f "$codex/engineering-controls-auditor/$marker" ]] \
    || fail "--category engineering scope changed"
  pmo_install --dry-run --uninstall --target agents --all --legacy-global
  [[ "$rc" -eq 0 && "$out" == *"Would remove managed copy"*workplace-writer* ]] \
    || fail "uninstall preview dropped shared skills: $out"
  [[ "$out" != *"$pmo_name"* && "$err" == *"[pmo] Excluded"* ]] || fail "uninstall preview planned a PMO skill"
  [[ -f "$agents/workplace-writer/$marker" ]] || fail "uninstall preview wrote"

  # Explicit names, aliases and mixed selections fail before the first write.
  for args in \
    "--target agents $pmo_name" \
    "--target agents engineering/$pmo_name" \
    "--target agents $pmo_group_skill" \
    "--strict --target agents $pmo_name" \
    "--dry-run --target agents $pmo_name" \
    "--target agents --uninstall $pmo_name" \
    "--targets codex workplace-writer $pmo_name" \
    "--mode copy --targets codex workplace-writer engineering/$pmo_name"; do
    pmo_install ${args}
    [[ "$rc" -eq 1 ]] || fail "PMO request accepted: [$args] rc=$rc"
    [[ "$err" == *"[pmo]"* ]] || fail "PMO refusal missing [pmo] diagnostic: [$args]"
    [[ ! -e "$codex/workplace-writer" ]] || fail "mixed selection wrote a shared skill: [$args]"
    pmo_absent
  done
  pmo_install --target agents --category pmo --legacy-global
  [[ "$rc" -eq 1 && "$err" == *"[pmo] Refused selector 'pmo' (pmo group)"* ]] || fail "pmo group accepted"
  pmo_absent
  [[ -f "$agents/workplace-writer/$marker" ]] || fail "refusals changed installed shared skills"

  # Bulk uninstall keeps the same exclusion; the Orca refusal still applies.
  pmo_install --target agents --uninstall --all --legacy-global
  [[ "$rc" -eq 0 && "$err" == *"[pmo] Excluded"* ]] || fail "bulk uninstall did not exclude PMO skills"
  [[ ! -e "$agents/workplace-writer" ]] || fail "bulk uninstall kept a managed skill"
  pmo_absent
  ORCA_SESSION_ID=fixture pmo_install --target agents --all --legacy-global
  [[ "$rc" -eq 1 && "$err" == *"Orca context detected"* ]] || fail "Orca refusal weakened"
  [[ -z "$(ls -A "$agents")" ]] || fail "refused Orca request wrote a skill"

  # Reserved names and pmo path variants fail in the argument stage, whatever
  # the spelling, the checkout contents or the client flags.
  local variant_repo="$test_home/pmo-variants" variant_install
  mkdir -p "$variant_repo/scripts" "$variant_repo/skills/writing/workplace-writer"
  cp -- "$repo/scripts/install.sh" "$variant_repo/scripts/install.sh"
  cp -- "$repo/scripts/skill-names.tsv" "$variant_repo/scripts/skill-names.tsv"
  cp -- "$repo/skills/writing/workplace-writer/SKILL.md" "$variant_repo/skills/writing/workplace-writer/SKILL.md"
  variant_install="$variant_repo/scripts/install.sh"
  for variant in \
    project-portfolio-coordinator Project-Portfolio-Coordinator PROJECT-PORTFOLIO-COORDINATOR \
    engineering/project-portfolio-coordinator Engineering/Project-Portfolio-Coordinator \
    pmo PMO pmo/whatever skills/pmo skills/pmo/whatever ./pmo writing/../pmo/x writing/./../engineering/project-portfolio-coordinator \
    'writing\..\pmo\x' pmo\\x; do
    for flags in "--target agents" "--targets agents,codex" "--dry-run --target agents" "--strict --targets agents"; do
      rc=0
      out="$(HOME="$fixture/variant-home" bash "$variant_install" $flags "$variant" workplace-writer 2>"$fixture/verr.txt")" || rc=$?
      err="$(<"$fixture/verr.txt")"
      [[ "$rc" -eq 1 && "$err" == *"[pmo]"* ]] || fail "reserved variant accepted: [$variant] [$flags] rc=$rc err=$err"
    done
  done
  for variant in pmo PMO writing,pmo writing,PMO engineering,pmo/x; do
    rc=0
    out="$(bash "$variant_install" --target agents --category "$variant" --legacy-global 2>"$fixture/verr.txt")" || rc=$?
    err="$(<"$fixture/verr.txt")"
    [[ "$rc" -eq 1 && "$err" == *"[pmo]"* ]] || fail "pmo category accepted: [$variant] rc=$rc err=$err"
  done
  [[ ! -e "$fixture/variant-home" ]] || fail "reserved variant created a client directory"
  bash "$variant_install" --target agents workplace-writer --mode copy >/dev/null 2>&1
  [[ -f "$HOME/.agents/skills/workplace-writer/$marker" ]] || fail "variant checkout lost the shared skill"

  # Symlinked skill or category directories never become installable sources.
  mkdir -p "$fixture/outside-skill"
  cp -- "$repo/skills/writing/workplace-writer/SKILL.md" "$fixture/outside-skill/SKILL.md"
  ln -s ../pmo/pmo-risk-register "$repo_copy/skills/writing/zz-pmo-alias"
  ln -s "$fixture/outside-skill" "$repo_copy/skills/writing/out-alias"
  ln -s pmo "$repo_copy/skills/qq"
  pmo_install --list
  [[ "$rc" -eq 0 && "$out" != *"zz-pmo-alias"* && "$out" != *"out-alias"* && "$out" != *"qq/"* ]] \
    || fail "--list offered a symlinked source alias"
  rm -rf -- "$agents" "$codex"
  pmo_install --target agents --all --legacy-global --mode copy
  [[ "$rc" -eq 0 ]] || fail "bulk install with aliased source failed: $err"
  [[ "$err" == *"[source] Excluded"* ]] || fail "aliased source not reported"
  [[ -f "$agents/workplace-writer/$marker" && ! -e "$agents/zz-pmo-alias" && ! -e "$agents/out-alias" ]] \
    || fail "bulk installed an aliased source"
  pmo_install --target agents zz-pmo-alias
  [[ "$rc" -eq 1 && ! -e "$agents/zz-pmo-alias" ]] || fail "aliased PMO source installed"
  pmo_install --target agents out-alias
  [[ "$rc" -eq 1 && ! -e "$agents/out-alias" ]] || fail "source outside the checkout installed"

  # A client directory that leads outside HOME is refused; one inside HOME works.
  mkdir -p "$fixture/outside-skills" "$HOME/inside-skills" "$HOME/.claude" "$HOME/.codex"
  ln -s "$fixture/outside-skills" "$HOME/.claude/skills"
  ln -s "$HOME/inside-skills" "$HOME/.codex/skills"
  pmo_install --target claude workplace-writer --mode copy
  [[ "$rc" -eq 1 && -z "$(ls -A "$fixture/outside-skills")" ]] || fail "client directory escaping HOME was written"
  pmo_install --target codex workplace-writer --mode copy
  [[ "$rc" -eq 0 && -f "$HOME/inside-skills/workplace-writer/$marker" ]] || fail "client directory inside HOME refused"

  # The nearest existing ancestor is checked when the target directory is absent:
  # ~/.trae symlinks outside HOME and ~/.trae/skills does not exist yet.
  mkdir -p "$fixture/outside-parent"
  ln -s "$fixture/outside-parent" "$HOME/.trae"
  pmo_install --target trae workplace-writer --mode copy
  [[ "$rc" -eq 1 && -z "$(ls -A "$fixture/outside-parent")" ]] || fail "ancestor symlink escaping HOME was written"
  [[ ! -e "$fixture/outside-parent/skills" && ! -L "$fixture/outside-parent/skills" ]] || fail "ancestor symlink escaped HOME created skills"

  # A symlinked skills/ root is refused before any listing or write.
  local symlinked_repo="$test_home/pmo-skills-symlink"
  mkdir -p "$symlinked_repo/scripts"
  cp -- "$repo/scripts/install.sh" "$symlinked_repo/scripts/install.sh"
  cp -- "$repo/scripts/skill-names.tsv" "$symlinked_repo/scripts/skill-names.tsv"
  ln -s "$repo_copy/skills" "$symlinked_repo/skills"
  rc=0
  out="$(HOME="$fixture/symlink-home" bash "$symlinked_repo/scripts/install.sh" --list 2>"$fixture/verr.txt")" || rc=$?
  err="$(<"$fixture/verr.txt")"
  [[ "$rc" -eq 1 && "$out" == "" && "$err" == *"symlinked skills directory"* ]] \
    || fail "symlinked skills root listed skills: rc=$rc out=$out err=$err"
  rc=0
  out="$(HOME="$fixture/symlink-home" bash "$symlinked_repo/scripts/install.sh" --target agents workplace-writer --mode copy 2>"$fixture/verr.txt")" || rc=$?
  err="$(<"$fixture/verr.txt")"
  [[ "$rc" -eq 1 && ! -e "$fixture/symlink-home" ]] \
    || fail "symlinked skills root installed: rc=$rc err=$err"

  # D-R3-3: existing leaf does not skip ancestor checks. ~/.claude points
  # outside HOME and its skills link bounces back into HOME.
  local bounce="$test_home/pmo-bounce" bounce_home="$fixture/bounce-home"
  mkdir -p "$bounce_home" "$bounce/outside" "$bounce_home/real-skills"
  ln -s "$bounce/outside" "$bounce_home/.claude"
  ln -s "$bounce_home/real-skills" "$bounce/outside/skills"
  rc=0
  out="$(HOME="$bounce_home" TMPDIR="$fixture/tmp" bash "$install" --target claude workplace-writer --mode copy 2>"$fixture/verr.txt")" || rc=$?
  err="$(<"$fixture/verr.txt")"
  [[ "$rc" -eq 1 && "$err" == *"outside HOME"* ]] \
    || fail "existing leaf skipped ancestor escape check: rc=$rc err=$err"
  [[ -z "$(ls -A "$bounce_home/real-skills")" && -z "$(ls -A "$bounce/outside" | grep -v '^skills$')" ]] \
    || fail "bounce link wrote through outside HOME"

  # D-R3-3: a dangling parent symlink fails cleanly without a raw cd error.
  mkdir -p "$fixture/broken-home"
  ln -s "$fixture/definitely-missing" "$fixture/broken-home/.trae"
  rc=0
  out="$(HOME="$fixture/broken-home" TMPDIR="$fixture/tmp" bash "$install" --target trae workplace-writer --mode copy 2>"$fixture/verr.txt")" || rc=$?
  err="$(<"$fixture/verr.txt")"
  [[ "$rc" -eq 1 && "$err" != *"cd:"* && "$err" == *"Cannot resolve directory"* ]] \
    || fail "dangling parent symlink leaked raw cd error: rc=$rc err=$err"
  [[ ! -e "$fixture/definitely-missing" ]] || fail "dangling symlink target created"

  # D-R3-4: a decoy same-named skill outside skills/pmo/ cannot shadow the
  # PMO entry even when its SKILL.md is broken; sort order must not matter.
  local shadow_repo="$test_home/pmo-shadow"
  mkdir -p "$shadow_repo/scripts" "$shadow_repo/skills/aaa/risk-board" \
    "$shadow_repo/skills/writing/risk-board" "$shadow_repo/skills/pmo/risk-board"
  cp -- "$repo/scripts/install.sh" "$shadow_repo/scripts/install.sh"
  cp -- "$repo/scripts/skill-names.tsv" "$shadow_repo/scripts/skill-names.tsv"
  for cat in aaa writing; do
    printf -- '---\nname: risk-board\ndescription: decoy\n---\n# decoy\n' \
      > "$shadow_repo/skills/$cat/risk-board/SKILL.md"
  done
  printf -- 'not frontmatter at all\n' > "$shadow_repo/skills/pmo/risk-board/SKILL.md"
  local shadow_home="$fixture/shadow-home"
  mkdir -p "$shadow_home"
  rc=0
  out="$(HOME="$shadow_home" bash "$shadow_repo/scripts/install.sh" --target agents risk-board --mode copy 2>"$fixture/verr.txt")" || rc=$?
  err="$(<"$fixture/verr.txt")"
  [[ "$rc" -eq 1 && "$err" == *"[pmo]"* && ! -e "$shadow_home/.agents" ]] \
    || fail "decoy risk-board installed despite broken skills/pmo copy: rc=$rc err=$err"
  rc=0
  out="$(HOME="$shadow_home" bash "$shadow_repo/scripts/install.sh" --target agents --category aaa --legacy-global --mode copy 2>"$fixture/verr.txt")" || rc=$?
  err="$(<"$fixture/verr.txt")"
  [[ "$rc" -eq 0 && "$err" == *"[pmo] Excluded"* && ! -e "$shadow_home/.agents/skills/risk-board" ]] \
    || fail "category aaa installed shadowed PMO name: rc=$rc err=$err out=$out"
  rc=0
  out="$(HOME="$shadow_home" bash "$shadow_repo/scripts/install.sh" --target agents --all --legacy-global --mode copy 2>"$fixture/verr.txt")" || rc=$?
  err="$(<"$fixture/verr.txt")"
  [[ "$rc" -eq 0 && "$err" == *"[pmo] Excluded from bulk selection"* && ! -e "$shadow_home/.agents/skills/risk-board" ]] \
    || fail "--all installed shadowed PMO name: rc=$rc err=$err out=$out"

  # D-R4-1: a symlinked HOME and a literal /tmp HOME are both legal as long
  # as the client directory resolves inside HOME's physical path.
  local sym_real="$fixture/symlink-home-real" sym_link="$fixture/symlink-home-link"
  mkdir -p "$sym_real"
  ln -s "$sym_real" "$sym_link"
  rc=0
  out="$(HOME="$sym_link" TMPDIR="$fixture/tmp" bash "$install" --target claude workplace-writer --mode copy 2>"$fixture/verr.txt")" || rc=$?
  err="$(<"$fixture/verr.txt")"
  [[ "$rc" -eq 0 && -f "$sym_real/.claude/skills/workplace-writer/$marker" ]] \
    || fail "symlinked HOME refused with .claude absent: rc=$rc err=$err"
  local sym_real2="$fixture/symlink-home-real2" sym_link2="$fixture/symlink-home-link2"
  mkdir -p "$sym_real2/.claude"
  ln -s "$sym_real2" "$sym_link2"
  rc=0
  out="$(HOME="$sym_link2" TMPDIR="$fixture/tmp" bash "$install" --target claude workplace-writer --mode copy 2>"$fixture/verr.txt")" || rc=$?
  err="$(<"$fixture/verr.txt")"
  [[ "$rc" -eq 0 && -f "$sym_real2/.claude/skills/workplace-writer/$marker" ]] \
    || fail "symlinked HOME refused with .claude present: rc=$rc err=$err"
  local lit_home lit_rc=0
  lit_home="$(mktemp -d /tmp/g02-pmo-home.XXXXXXXX)"
  out="$(HOME="$lit_home" TMPDIR="$fixture/tmp" bash "$install" --target agents workplace-writer --mode copy 2>"$fixture/verr.txt")" || lit_rc=$?
  err="$(<"$fixture/verr.txt")"
  rm -rf -- "$lit_home"
  [[ "$lit_rc" -eq 0 ]] || fail "literal /tmp HOME refused: rc=$lit_rc err=$err"

  # D-R4-4: --dry-run also validates the HOME boundary and refuses an escape.
  rc=0
  out="$(HOME="$bounce_home" TMPDIR="$fixture/tmp" bash "$install" --dry-run --target claude workplace-writer 2>"$fixture/verr.txt")" || rc=$?
  err="$(<"$fixture/verr.txt")"
  [[ "$rc" -eq 1 && "$err" == *"outside HOME"* ]] \
    || fail "dry-run skipped HOME boundary check: rc=$rc err=$err"

  # D-R4-3/D-R4-4: PMO name collection is case-insensitive and includes a
  # broken symlink under skills/pmo/, so lower-case decoys stay excluded.
  local case_repo="$test_home/pmo-case"
  mkdir -p "$case_repo/scripts" "$case_repo/skills/pmo/Risk-Board" \
    "$case_repo/skills/writing/risk-board" "$case_repo/skills/aaa/risk-board" \
    "$case_repo/skills/writing/ghost-skill"
  cp -- "$repo/scripts/install.sh" "$case_repo/scripts/install.sh"
  cp -- "$repo/scripts/skill-names.tsv" "$case_repo/scripts/skill-names.tsv"
  printf -- '---\nname: risk-board\ndescription: decoy\n---\n# decoy\n' \
    > "$case_repo/skills/writing/risk-board/SKILL.md"
  printf -- '---\nname: risk-board\ndescription: decoy\n---\n# decoy\n' \
    > "$case_repo/skills/aaa/risk-board/SKILL.md"
  printf -- '---\nname: ghost-skill\ndescription: decoy\n---\n# decoy\n' \
    > "$case_repo/skills/writing/ghost-skill/SKILL.md"
  ln -s "$case_repo/skills/does-not-exist" "$case_repo/skills/pmo/ghost-skill"
  local case_home="$fixture/case-home"
  mkdir -p "$case_home"
  for selector in risk-board Risk-Board ghost-skill; do
    rc=0
    out="$(HOME="$case_home" bash "$case_repo/scripts/install.sh" --target agents "$selector" --mode copy 2>"$fixture/verr.txt")" || rc=$?
    err="$(<"$fixture/verr.txt")"
    [[ "$rc" -eq 1 && "$err" == *"[pmo]"* && ! -e "$case_home/.agents/skills/$selector" ]] \
      || fail "case-insensitive PMO selector installed: [$selector] rc=$rc err=$err"
  done
  for category in aaa writing; do
    rc=0
    out="$(HOME="$case_home" bash "$case_repo/scripts/install.sh" --target agents --category "$category" --legacy-global --mode copy 2>"$fixture/verr.txt")" || rc=$?
    err="$(<"$fixture/verr.txt")"
    [[ "$rc" -eq 0 && "$err" == *"[pmo] Excluded from bulk selection"* ]] \
      || fail "case-insensitive bulk exclusion failed: [$category] rc=$rc err=$err"
    [[ ! -e "$case_home/.agents/skills/risk-board" && ! -e "$case_home/.agents/skills/ghost-skill" ]] \
      || fail "case-insensitive bulk installed PMO decoy: [$category]"
  done
)

# Leftover staging directories of any transaction state.
staging_leftovers() {
  find "$1" \( -name '.skill-copy.*' -o -name '.skill-backup.*' \) -print 2>/dev/null || true
}

# Deterministic signal-path rollback coverage.
#
# Each wrapper signals the installer and then completes the real work. Bash runs a pending
# INT/TERM trap only after the current foreground command returns, so the signal always lands
# on a known step: no sleeps, no timing luck, no dependence on how long a copy takes.
run_signal_rollback_suite() {
  local suite_root="$test_home/rollback-signal-copy-suite"
  local real_cp real_mv real_mkdir real_mktemp
  real_cp="$(command -v cp)"
  real_mv="$(command -v mv)"
  real_mkdir="$(command -v mkdir)"
  real_mktemp="$(command -v mktemp)"
  local rc leftover

  # 1. INT delivered while copying into the .skill-copy staging directory of a newly created target.
  local h1="$suite_root/int-copy"
  local bin1="$h1/bin"
  mkdir -p "$bin1" "$h1/home/.agents/skills/preexisting"
  printf 'keep-me\n' > "$h1/home/.agents/skills/preexisting/keep"
  make_wrapper "$bin1/cp" "for a in \"\$@\"; do case \"\$a\" in */.codex/skills/.skill-copy.*) kill -INT \"\$PPID\" ;; esac; done
exec \"$real_cp\" \"\$@\""
  rc=0
  HOME="$h1/home" PATH="$bin1:$PATH" bash "$repo/scripts/install.sh" --mode copy --targets agents,codex "$clarifier" >"$h1/out.txt" 2>"$h1/err.txt" || rc=$?
  [[ "$rc" -eq 130 ]] || fail "INT during copy returned $rc (expected 130)"
  grep -q '\[rollback-error\]' "$h1/err.txt" && fail "INT during copy emitted rollback-error: $(<"$h1/err.txt")"
  [[ "$(<"$h1/err.txt")" == *"[rollback]"* ]] || fail "INT during copy missing [rollback] log"
  [[ ! -e "$h1/home/.agents/skills/$clarifier" ]] || fail "INT during copy left first skill in agents"
  [[ ! -e "$h1/home/.codex" ]] || fail "INT during copy left created .codex dir"
  [[ -f "$h1/home/.agents/skills/preexisting/keep" ]] || fail "INT during copy deleted pre-existing file"
  leftover="$(staging_leftovers "$h1/home")"
  [[ -z "$leftover" ]] || fail "INT during copy left staging dir: $leftover"

  # 2. TERM delivered while moving a fully populated staging directory into a newly created target.
  local h2="$suite_root/term-mv"
  local bin2="$h2/bin"
  mkdir -p "$bin2" "$h2/home/.agents/skills/preexisting"
  printf 'keep-me\n' > "$h2/home/.agents/skills/preexisting/keep"
  make_wrapper "$bin2/mv" "for a in \"\$@\"; do case \"\$a\" in */.codex/skills/.skill-copy.*) kill -TERM \"\$PPID\" ;; esac; done
exec \"$real_mv\" \"\$@\""
  rc=0
  HOME="$h2/home" PATH="$bin2:$PATH" bash "$repo/scripts/install.sh" --mode copy --targets agents,codex "$clarifier" >"$h2/out.txt" 2>"$h2/err.txt" || rc=$?
  [[ "$rc" -eq 143 ]] || fail "TERM during mv returned $rc (expected 143)"
  grep -q '\[rollback-error\]' "$h2/err.txt" && fail "TERM during mv emitted rollback-error: $(<"$h2/err.txt")"
  [[ "$(<"$h2/err.txt")" == *"[rollback]"* ]] || fail "TERM during mv missing [rollback] log"
  [[ ! -e "$h2/home/.agents/skills/$clarifier" ]] || fail "TERM during mv left first skill in agents"
  [[ ! -e "$h2/home/.codex" ]] || fail "TERM during mv left created .codex dir"
  [[ -f "$h2/home/.agents/skills/preexisting/keep" ]] || fail "TERM during mv deleted pre-existing file"
  leftover="$(staging_leftovers "$h2/home")"
  [[ -z "$leftover" ]] || fail "TERM during mv left staging dir: $leftover"

  # 3. TERM delivered right after a staging directory is created, before any bookkeeping can follow.
  # The installer may create staging with mkdir or mktemp, so both are wrapped.
  local h3="$suite_root/term-stage-create"
  local bin3="$h3/bin"
  mkdir -p "$bin3" "$h3/home/.agents/skills/preexisting"
  printf 'keep-me\n' > "$h3/home/.agents/skills/preexisting/keep"
  make_wrapper "$bin3/mkdir" "for a in \"\$@\"; do case \"\$a\" in */.codex/skills/.skill-copy.*) \"$real_mkdir\" \"\$@\" || exit 1; kill -TERM \"\$PPID\"; exit 0 ;; esac; done
exec \"$real_mkdir\" \"\$@\""
  make_wrapper "$bin3/mktemp" "for a in \"\$@\"; do case \"\$a\" in */.codex/skills/.skill-copy.*) out=\"\${a//X/z}\"; \"$real_mkdir\" -- \"\$out\" || exit 1; printf '%s\n' \"\$out\"; kill -TERM \"\$PPID\"; exit 0 ;; esac; done
exec \"$real_mktemp\" \"\$@\""
  rc=0
  HOME="$h3/home" PATH="$bin3:$PATH" bash "$repo/scripts/install.sh" --mode copy --targets agents,codex "$clarifier" >"$h3/out.txt" 2>"$h3/err.txt" || rc=$?
  [[ "$rc" -eq 143 ]] || fail "TERM after staging create returned $rc (expected 143)"
  grep -q '\[rollback-error\]' "$h3/err.txt" && fail "TERM after staging create emitted rollback-error: $(<"$h3/err.txt")"
  [[ ! -e "$h3/home/.agents/skills/$clarifier" ]] || fail "TERM after staging create left first skill in agents"
  [[ ! -e "$h3/home/.codex" ]] || fail "TERM after staging create left created .codex dir"
  [[ -f "$h3/home/.agents/skills/preexisting/keep" ]] || fail "TERM after staging create deleted pre-existing file"
  leftover="$(staging_leftovers "$h3/home")"
  [[ -z "$leftover" ]] || fail "TERM after staging create left staging dir: $leftover"

  # 4. TERM delivered while moving a managed copy into the uninstall staging directory.
  local h4="$suite_root/term-uninstall-mv"
  local bin4="$h4/bin"
  mkdir -p "$bin4" "$h4/home"
  HOME="$h4/home" bash "$repo/scripts/install.sh" --mode copy --targets agents,codex "$clarifier"
  make_wrapper "$bin4/mv" "for a in \"\$@\"; do case \"\$a\" in */.agents/skills/.skill-backup.*) kill -TERM \"\$PPID\" ;; esac; done
exec \"$real_mv\" \"\$@\""
  rc=0
  HOME="$h4/home" PATH="$bin4:$PATH" bash "$repo/scripts/install.sh" --uninstall --targets agents,codex "$clarifier" >"$h4/out.txt" 2>"$h4/err.txt" || rc=$?
  [[ "$rc" -eq 143 ]] || fail "TERM during uninstall mv returned $rc (expected 143)"
  grep -q '\[rollback-error\]' "$h4/err.txt" && fail "TERM during uninstall mv emitted rollback-error: $(<"$h4/err.txt")"
  [[ "$(<"$h4/err.txt")" == *"[rollback]"* ]] || fail "TERM during uninstall mv missing [rollback] log"
  [[ -d "$h4/home/.agents/skills/$clarifier" && -f "$h4/home/.agents/skills/$clarifier/$marker" ]] || fail "TERM during uninstall mv did not keep agents copy"
  cmp -s "$skill/SKILL.md" "$h4/home/.agents/skills/$clarifier/SKILL.md" || fail "TERM during uninstall mv altered agents copy"
  [[ -d "$h4/home/.codex/skills/$clarifier" ]] || fail "TERM during uninstall mv removed codex copy"
  leftover="$(staging_leftovers "$h4/home")"
  [[ -z "$leftover" ]] || fail "TERM during uninstall mv left staging dir: $leftover"

  # 5. TERM delivered right after the uninstall staging directory is created, before the move.
  local h5="$suite_root/term-uninstall-stage-create"
  local bin5="$h5/bin"
  mkdir -p "$bin5" "$h5/home"
  HOME="$h5/home" bash "$repo/scripts/install.sh" --mode copy --targets agents,codex "$clarifier"
  make_wrapper "$bin5/mkdir" "for a in \"\$@\"; do case \"\$a\" in */.agents/skills/.skill-backup.*) \"$real_mkdir\" \"\$@\" || exit 1; kill -TERM \"\$PPID\"; exit 0 ;; esac; done
exec \"$real_mkdir\" \"\$@\""
  make_wrapper "$bin5/mktemp" "for a in \"\$@\"; do case \"\$a\" in */.agents/skills/.skill-backup.*) out=\"\${a//X/z}\"; \"$real_mkdir\" -- \"\$out\" || exit 1; printf '%s\n' \"\$out\"; kill -TERM \"\$PPID\"; exit 0 ;; esac; done
exec \"$real_mktemp\" \"\$@\""
  rc=0
  HOME="$h5/home" PATH="$bin5:$PATH" bash "$repo/scripts/install.sh" --uninstall --targets agents,codex "$clarifier" >"$h5/out.txt" 2>"$h5/err.txt" || rc=$?
  [[ "$rc" -eq 143 ]] || fail "TERM after uninstall staging create returned $rc (expected 143)"
  grep -q '\[rollback-error\]' "$h5/err.txt" && fail "TERM after uninstall staging create emitted rollback-error: $(<"$h5/err.txt")"
  [[ -d "$h5/home/.agents/skills/$clarifier" && -f "$h5/home/.agents/skills/$clarifier/$marker" ]] || fail "TERM after uninstall staging create did not keep agents copy"
  cmp -s "$skill/SKILL.md" "$h5/home/.agents/skills/$clarifier/SKILL.md" || fail "TERM after uninstall staging create altered agents copy"
  [[ -d "$h5/home/.codex/skills/$clarifier" ]] || fail "TERM after uninstall staging create removed codex copy"
  leftover="$(staging_leftovers "$h5/home")"
  [[ -z "$leftover" ]] || fail "TERM after uninstall staging create left staging dir: $leftover"
}

run_isolation_suite
run_pmo_isolation_suite
if probe_native_symlinks; then
  run_redirect_suite
  run_symlink_suite
  run_copy_suite explicit --mode copy
  run_strict_copy_suite
  run_strict_symlink_suite
  run_copy_rollback_suite
  run_symlink_rollback_suite
  run_signal_rollback_suite
  printf 'Installer integration passed (native symlinks + copy fallback + strict/drift/rollback).\n'
else
  run_copy_suite auto-fallback
  run_strict_copy_suite
  run_copy_rollback_suite
  run_signal_rollback_suite
  strict_home="$test_home/strict-symlink"
  mkdir -p "$strict_home"
  if HOME="$strict_home" bash "$repo/scripts/install.sh" --mode symlink --targets codex grill >/dev/null 2>&1; then
    fail "strict symlink mode succeeded without native symlink support"
  fi
  [[ ! -e "$strict_home/.codex" ]] || fail "strict symlink mode created client directory on failure"
  (
    export MSYS=winsymlinks:sys
    run_redirect_suite
    run_symlink_suite
    run_strict_symlink_suite
    run_symlink_rollback_suite
  )
  printf 'Installer integration passed (auto copy fallback + MSYS winsymlinks:sys symlink path + strict/drift/rollback; native NTFS symlinks unavailable).\n'
fi
