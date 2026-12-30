#!/usr/bin/env python3
"""List skill profiles and optionally verify a flat client directory without changing it."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys

import yaml


ROOT = Path(__file__).resolve().parents[1]
# The registry below is static: importing this module never changes it with the
# state of the checkout it was imported from. Conditional skills are derived per
# root by profiles_for(root), so a caller that reads PROFILES directly (skills_cli)
# never grants or refuses a skill because of another root's directory state.
# The PMO skill is admitted only by the PMO pack, in a group of its own. While it
# is absent the PMO manifest reports the skill as absent instead of listing a
# phantom entry.
PMO_GROUP = "pmo"
PMO_OPTIONAL_SKILL = ("project-portfolio-coordinator", "skills/engineering/project-portfolio-coordinator")
PROFILES: dict[str, tuple[str, ...]] = {
    "personal": ("requirements-clarifier", "workplace-writer"),
    "engineering": ("bug-diagnostician", "test-first-developer", "design-reviewer",
                    "complexity-reviewer", "semantic-decision-optimizer",
                    "worktree-change-classifier", "technical-proposal-writer"),
    "coordination": ("session-coordinator", "worktree-coordinator", "agent-dispatch-coordinator"),
    "frontend": ("js-ts-reviewer", "web-performance-optimizer", "ui-screenshot-comparator"),
    "governance": ("engineering-controls-auditor", "quality-assurance-coordinator", "open-source-maintainer"),
    "manual-git": ("fast-forward-synchronizer", "single-commit-rebaser"),
    "maintainer": ("custom-skill-creator", "skill-evaluator"),
}

# Contracts land before the skill PR. Once either entry exists, require the pair.
DIAGRAM_SKILLS = ("svg-diagram-creator", "excalidraw-diagram-creator")


def inside_repo(root, path):
    """True when path resolves inside the real root; a symlinked root stays valid, an escaping link does not."""
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def link_hops(entry, resolved):
    """Walk one symlink chain hop by hop; every hop must stay inside the real root.

    The final target alone is not enough: a chain that leaves the repository and points back
    in still hands the copy to a path the repository does not own, and a chain that loops
    never resolves at all.
    """
    path = Path(entry)
    for _ in range(64):
        if not path.is_symlink():
            return
        try:
            hop = Path(os.readlink(path))
        except OSError as exc:
            raise ValueError(f"unreadable symlink: {path}") from exc
        hop = Path(os.path.normpath(hop if hop.is_absolute() else path.parent / hop))
        # The hop's own directory is resolved, the final component is not: a legitimate link may
        # spell the root through a symlinked parent, while a chain that leaves the repository
        # stays outside even when it points back in.
        hop = Path(os.path.realpath(hop.parent)) / hop.name
        if not hop.is_relative_to(resolved):
            raise ValueError(f"symlink escapes the repository: {path}")
        path = hop
    raise ValueError(f"symlink loop under the skills tree: {entry}")


def scan_links(root):
    """Reject every symlink under the skills tree that leaves the real repository root.

    Directory and SKILL.md checks only cover the registered entry points; a link deeper in a
    skill (references, scripts, assets, a single file, an extra directory, a dangling entry,
    a multi-hop chain or a loop) would otherwise be followed by a client copy without ever
    being registered. In-repo directory links are followed once per real directory, so a
    skill that links to another in-repo directory is scanned as deeply as its target.
    """
    resolved = Path(os.path.realpath(root))
    top = resolved / "skills"
    if not top.is_dir():
        return
    seen, pending = {str(top)}, [top]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as stream:
                entries = sorted(stream, key=lambda item: item.name)
        except OSError as exc:
            raise ValueError(f"unreadable skills directory: {directory}") from exc
        for item in entries:
            link_hops(item.path, resolved)
            try:
                # strict resolution turns a dangling entry or a loop into a controlled refusal.
                real = Path(os.path.realpath(item.path, strict=True))
            except OSError as exc:
                raise ValueError(f"unresolvable skills entry: {item.path}") from exc
            if not real.is_relative_to(resolved):
                raise ValueError(f"symlink escapes the repository: {item.path}")
            if not item.is_dir(follow_symlinks=True):
                continue
            if item.is_symlink() and (real == directory or directory.is_relative_to(real)):
                raise ValueError(f"symlink loop under the skills tree: {item.path}")
            if str(real) not in seen:
                seen.add(str(real))
                pending.append(real)


def repo_skill(root, relative):
    """The in-repo SKILL.md of one skill directory, or None when it is missing or escapes the root."""
    directory = root / relative
    entry = directory / "SKILL.md"
    if not entry.is_file() or not inside_repo(root, directory) or not inside_repo(root, entry):
        return None
    return entry


def profiles_for(root):
    """Profiles of one root: the static registry plus the conditional skills that root really carries."""
    scan_links(root)
    profiles = dict(PROFILES)
    assigned = {name for names in profiles.values() for name in names}
    if any(repo_skill(root, f"skills/writing/{name}") for name in DIAGRAM_SKILLS):
        profiles["engineering"] = profiles.get("engineering", ()) + tuple(
            name for name in DIAGRAM_SKILLS if name not in assigned)
    # The PMO skill never shares a profile with an ordinary role.
    if PMO_OPTIONAL_SKILL[0] not in assigned and repo_skill(root, PMO_OPTIONAL_SKILL[1]):
        profiles[PMO_GROUP] = (PMO_OPTIONAL_SKILL[0],)
    return profiles


def catalog(root, profiles=None):
    profiles = profiles_for(root) if profiles is None else profiles
    counts = Counter(name for group in profiles.values() for name in group)
    duplicates = sorted(name for name, count in counts.items() if count > 1)
    if duplicates:
        raise ValueError(f"duplicate profile assignments: {duplicates}")
    entries = {}
    for file in sorted((root / "skills").glob("*/*/SKILL.md")):
        # A skill directory or entry that resolves outside the root is never catalogued.
        if not inside_repo(root, file.parent) or not inside_repo(root, file):
            raise ValueError(f"skill path escapes the repository: {file.parent}")
        name = file.parent.name
        if name in entries:
            raise ValueError(f"duplicate catalog entry: {name}")
        header = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*$", file.read_text(encoding="utf-8"), re.M | re.S)
        meta = yaml.safe_load(header[1]) if header else None
        if not isinstance(meta, dict) or meta.get("name") != name:
            raise ValueError(f"invalid skill metadata in {file}")
        description = meta.get("description")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"invalid description in {file}")
        explicit = meta.get("disable-model-invocation", False)
        if explicit is not (name in profiles["manual-git"]):
            raise ValueError(f"{name}: disable-model-invocation must match manual-git membership")
        entries[name] = dict(source=file.parent.relative_to(root).as_posix(),
                             description_chars=len(description), explicit_only=explicit)
    if entries.keys() != counts.keys():
        raise ValueError(f"unassigned skills: {sorted(entries.keys() - counts.keys())}, "
                         f"missing skills: {sorted(counts.keys() - entries.keys())}")
    return entries


def declared_name(file):
    # Foreign skills may use other frontmatter dialects. Only inspect a local
    # YAML header; do not evaluate helpers from other installed packages.
    with file.open("r", encoding="utf-8-sig", errors="replace") as stream:
        if stream.readline().strip() != "---":
            return None
        lines = []
        for line in stream:
            if line.rstrip() == "---":
                try:
                    meta = yaml.safe_load("".join(lines))
                except yaml.YAMLError:
                    return None
                return meta.get("name") if isinstance(meta, dict) else None
            lines.append(line)
    return None


def report(root, profiles=None, installed=None, exact=False, *, skill_names=None):
    if exact and installed is None:
        raise ValueError("--exact requires --installed")
    registry = profiles_for(root)
    entries = catalog(root, registry)
    unknown = sorted(set(profiles or ()) - registry.keys())
    if unknown:
        raise ValueError(f"unknown profiles: {unknown}")
    groups = list(dict.fromkeys(profiles)) if profiles else list(registry)
    requested = set(skill_names or ())
    if requested:
        if profiles:
            raise ValueError("choose either --profile or --skill")
        unknown = requested - entries.keys()
        if unknown:
            raise ValueError(f"unknown skills: {sorted(unknown)}")
        groups = [group for group in groups if requested.intersection(registry[group])]
    # A derived group is only named when it is asked for; the default report names the
    # static registry groups while still covering every skill the root carries.
    named = list(dict.fromkeys(profiles)) if profiles else (groups if requested else list(PROFILES))
    # Only load the trusted implementation next to this script, never a client copy.
    version = runpy.run_path(str(ROOT / "skills/meta/skill-evaluator/scripts/evidence.py"))["skill_version"]
    skills, errors = [], []
    for group in groups:
        for name in registry[group]:
            if requested and name not in requested:
                continue
            entry = entries[name]
            expected = version(root / entry["source"])
            skills.append(dict(profile=group, name=name, **entry, version=expected[1]))
            if installed is not None:
                target = installed / name
                if not (target / "SKILL.md").is_file():
                    errors.append(f"{name}: missing")
                elif version(target) != expected:
                    errors.append(f"{name}: version mismatch")
    if exact:
        # Old copied installations can remain active under the original name.
        migrations = (ROOT / "scripts/skill-names.tsv").read_text(encoding="utf-8").splitlines()
        known = set(entries)
        for line in migrations:
            _, old, new = line.split("\t")
            if new in entries:
                known.add(old)
        selected = {skill["name"] for skill in skills}
        for folder in sorted(installed.iterdir()) if installed.is_dir() else ():
            file = folder / "SKILL.md"
            if not file.is_file() or folder.name in selected:
                continue
            name = folder.name if folder.name in known else declared_name(file)
            if isinstance(name, str) and name in known:
                errors.append(f"{name}: unexpected skill in {folder.name}")
    if errors:
        raise ValueError(", ".join(errors))
    return dict(profiles=named, count=len(skills), skills=skills,
                description_chars=sum(s["description_chars"] for s in skills),
                installed=str(installed) if installed is not None else None, exact=exact)


ROLE_PACK_SCHEMA_VERSION = "personal-skills.role-pack/v1"
ROLE_PACK_SCHEMA = "contracts/role-packs/role-pack.v1.schema.json"
ROLE_PACK_MAX_BYTES = 1024 * 1024
HEX64 = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
KEBAB = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# Shared with the schema: CR, LF, U+0085, U+2028, U+2029, U+FEFF and U+001C-U+001F never appear in restriction text.
TEXT_FORBIDDEN = re.compile(r"[\r\n\x85\u2028\u2029\x1c-\x1f\ufeff]")
# ...and at least one character must sit outside the common whitespace set of both regex engines.
TEXT_VISIBLE = re.compile(r"[^\t\n\v\f\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff\x1c-\x1f]")
# Minimal role packs reference existing profiles only; a skill is never registered twice.
ROLE_PACKS: dict[str, tuple[str, ...]] = {
    "orca-coordinator": ("coordination",),
    "pmo": ("governance",),
    "executor": ("engineering", "manual-git"),
}
ROLE_PACK_RESTRICTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "orca-coordinator": (
        ("no-pmo-skills", "Must not include PMO skills: the governance profile or project-portfolio-coordinator."),
        ("no-executor-skills", "Must not include executor skills: the engineering or manual-git profiles."),
    ),
    "pmo": (
        ("read-only", "PMO uses the pack read-only: no install, sync, dispatch or worktree write is granted."),
        ("no-executor-skills", "Must not include executor skills: the engineering or manual-git profiles."),
    ),
    "executor": (
        ("no-pmo-skills", "Must not include PMO skills: the governance profile or project-portfolio-coordinator."),
        ("no-coordination-skills", "Must not include coordination skills: the coordination profile."),
    ),
}
ROLE_PACK_KEYS = frozenset({"schemaVersion", "role", "sourceCommit", "profiles", "skills",
                            "optionalSkills", "manualRestrictions", "manifestSha256"})
SKILL_KEYS = frozenset({"name", "path", "profile", "explicitOnly", "sha256", "entrySha256"})
SKILL_FIELDS = ("path", "profile", "explicitOnly", "sha256", "entrySha256")
OPTIONAL_KEYS = frozenset({"name", "path", "status"})
RESTRICTION_KEYS = frozenset({"id", "text"})
DIFF_CLASSES = ("added", "removed", "drifted", "duplicate_name", "unauthorized_resource", "missing_restriction")


def require(condition, message):
    if not condition:
        raise ValueError(message)


catalog_for = profiles_for


def role_pack_groups(role, profiles):
    """Profile groups one role compiles from, in order; the PMO pack adds its own group only while it exists."""
    groups = list(ROLE_PACKS[role])
    if role == "pmo" and PMO_GROUP in profiles:
        groups.append(PMO_GROUP)
    return groups


def role_pack_allowed_profiles(role):
    """Profiles a manifest of this role may name; only the PMO pack may name the PMO group."""
    return set(ROLE_PACKS[role]) | ({PMO_GROUP} if role == "pmo" else set())


def role_pack_registry():
    """Profiles a role pack is authorized against.

    A manifest carries no root, and a directory actual side must classify exactly like a
    manifest actual side, so the conditional diagram pair stays admissible in the engineering
    group the role already compiles; every other group keeps its static members.
    """
    table = dict(PROFILES)
    assigned = {name for names in table.values() for name in names}
    table["engineering"] = table["engineering"] + tuple(
        name for name in DIAGRAM_SKILLS if name not in assigned)
    return table


def role_pack_names(role, profiles=None):
    table = PROFILES if profiles is None else profiles
    names = {name for group in ROLE_PACKS[role] for name in table.get(group, ())}
    if role == "pmo":
        names.add(PMO_OPTIONAL_SKILL[0])
    return names


def head_commit(root):
    try:
        return subprocess.check_output(["git", "--no-optional-locks", "rev-parse", "HEAD"], cwd=root,
                                       stderr=subprocess.DEVNULL, timeout=15, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def canonical_json(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def seal_role_pack(manifest):
    body = {key: value for key, value in manifest.items() if key != "manifestSha256"}
    return dict(body, manifestSha256=hashlib.sha256(canonical_json(body)).hexdigest())


def compile_role_pack(repo, role, *, source_commit=None):
    """Build the deterministic offline manifest for one role from a skill catalog."""
    require(isinstance(role, str) and role in ROLE_PACKS, f"unknown role pack: {role}")
    require(source_commit is None or (isinstance(source_commit, str) and COMMIT.fullmatch(source_commit)),
            "source commit must be a 40 digit hex sha")
    repo = Path(repo)
    profiles = catalog_for(repo)
    entries = catalog(repo, profiles)
    groups = role_pack_groups(role, profiles)
    # Only load the trusted implementation next to this script, never a client copy.
    version = runpy.run_path(str(ROOT / "skills/meta/skill-evaluator/scripts/evidence.py"))["skill_version"]
    skills = []
    for group in groups:
        for name in profiles[group]:
            source = repo / entries[name]["source"]
            with (source / "SKILL.md").open("rb") as stream:
                entry_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
            skills.append(dict(name=name, path=entries[name]["source"], profile=group,
                               explicitOnly=entries[name]["explicit_only"],
                               sha256=version(source)[1], entrySha256=entry_sha256))
    commit = head_commit(repo) if source_commit is None else source_commit
    return require_role_pack_consistency(validate_role_pack(seal_role_pack(dict(
        schemaVersion=ROLE_PACK_SCHEMA_VERSION, role=role, sourceCommit=commit, profiles=groups,
        skills=skills,
        optionalSkills=[dict(name=PMO_OPTIONAL_SKILL[0], path=PMO_OPTIONAL_SKILL[1],
                             status="present" if PMO_OPTIONAL_SKILL[0] in entries else "absent")]
        if role == "pmo" else [],
        manualRestrictions=[dict(id=key, text=text) for key, text in ROLE_PACK_RESTRICTIONS[role]]))))


def role_pack_bytes(manifest):
    return canonical_json(manifest) + b"\n"


def validate_role_pack(data):
    """Reject anything the v1 contract does not describe exactly; returns the validated manifest."""
    require(isinstance(data, dict), "role pack must be a JSON object")
    missing = sorted(ROLE_PACK_KEYS - data.keys())
    unknown = sorted(data.keys() - ROLE_PACK_KEYS)
    require(not missing and not unknown, f"invalid role pack: missing fields {missing}, unknown fields {unknown}")
    require(data["schemaVersion"] == ROLE_PACK_SCHEMA_VERSION, "unsupported role pack schemaVersion")
    role = data["role"]
    require(isinstance(role, str) and role in ROLE_PACKS, f"unknown role pack: {role!r}")
    commit = data["sourceCommit"]
    require(commit is None or (isinstance(commit, str) and COMMIT.fullmatch(commit)),
            "sourceCommit must be null or a 40 digit hex sha")
    profiles = data["profiles"]
    require(isinstance(profiles, list) and profiles and
            all(isinstance(p, str) and len(p) <= 48 and KEBAB.fullmatch(p) for p in profiles)
            and len(set(profiles)) == len(profiles), "profiles must be unique profile names of at most 48 characters")
    skills = data["skills"]
    require(isinstance(skills, list), "skills must be a list")
    for item in skills:
        require(isinstance(item, dict) and item.keys() == SKILL_KEYS, f"invalid skill entry: {item!r}")
        name, path = item["name"], item["path"]
        require(isinstance(name, str) and len(name) <= 48 and KEBAB.fullmatch(name), f"invalid skill name: {name!r}")
        require(isinstance(path, str) and len(path) <= 112 and
                re.fullmatch(r"skills/[a-z0-9]+(?:-[a-z0-9]+)*" + re.escape(f"/{name}"), path),
                f"{name}: path must be skills/<category>/{name} of at most 112 characters")
        require(isinstance(item["profile"], str) and len(item["profile"]) <= 48 and KEBAB.fullmatch(item["profile"]),
                f"{name}: invalid profile")
        require(type(item["explicitOnly"]) is bool, f"{name}: explicitOnly must be a boolean")
        require(all(isinstance(item[key], str) and HEX64.fullmatch(item[key]) for key in ("sha256", "entrySha256")),
                f"{name}: sha256 and entrySha256 must be 64 digit hex")
    optional = data["optionalSkills"]
    require(isinstance(optional, list), "optionalSkills must be a list")
    for item in optional:
        require(isinstance(item, dict) and item.keys() == OPTIONAL_KEYS, f"invalid optional skill entry: {item!r}")
        require(item == dict(name=PMO_OPTIONAL_SKILL[0], path=PMO_OPTIONAL_SKILL[1], status=item.get("status"))
                and item["status"] in ("present", "absent"), "invalid optionalSkills entry")
    require(len(optional) == (1 if role == "pmo" else 0), f"{role}: optionalSkills must list only the PMO optional skill")
    restrictions = data["manualRestrictions"]
    require(isinstance(restrictions, list), "manualRestrictions must be a list")
    for item in restrictions:
        require(isinstance(item, dict) and item.keys() == RESTRICTION_KEYS, f"invalid manual restriction: {item!r}")
        require(isinstance(item["id"], str) and len(item["id"]) <= 48 and KEBAB.fullmatch(item["id"]),
                f"invalid manual restriction id: {item.get('id')!r}")
        require(isinstance(item["text"], str) and 1 <= len(item["text"]) <= 240 and TEXT_VISIBLE.search(item["text"])
                and not TEXT_FORBIDDEN.search(item["text"]), f"{item.get('id')!r}: invalid restriction text")
    require(isinstance(data["manifestSha256"], str) and HEX64.fullmatch(data["manifestSha256"]),
            "manifestSha256 must be 64 digit hex")
    require(data == seal_role_pack(data), "manifestSha256 does not match the manifest content")
    return data


def role_pack_inconsistencies(data):
    """Semantic findings of one structurally valid manifest, as structured diff rows.

    Structure, format and the manifest digest stay in validate_role_pack: a manifest that is
    well formed but contradicts itself must still reach the field-level comparison, so these
    findings are reported as drift instead of replacing the difference report with a refusal.
    """
    role, profiles = data["role"], data["profiles"]
    skills, optional = data["skills"], data["optionalSkills"]
    declared = set(profiles)
    rows = []
    for item in skills:
        if item["profile"] not in declared:
            rows.append(dict(scope="skills", name=item["name"], field="profile",
                             reason=f"profile {item['profile']} is not declared in profiles"))
        if item["explicitOnly"] != (item["profile"] == "manual-git"):
            rows.append(dict(scope="skills", name=item["name"], field="explicitOnly",
                             reason="explicitOnly must match manual-git membership"))
    for item in optional:
        if item["status"] != "present":
            continue
        listed = [row for row in skills if row["name"] == item["name"]]
        if not listed or any(row["path"] != item["path"] for row in listed):
            rows.append(dict(scope="optionalSkills", name=item["name"], field="path",
                             reason="optionalSkills path must equal the listed skill path"))
    if role == "pmo":
        listed = [item for item in skills if item["name"] == PMO_OPTIONAL_SKILL[0]]
        if not (all(item["profile"] == PMO_GROUP for item in listed)
                and bool(listed) == (PMO_GROUP in profiles) == (optional[0]["status"] == "present")):
            rows.append(dict(scope="optionalSkills", name=PMO_OPTIONAL_SKILL[0], field="status",
                             reason="optionalSkills status, skills and profiles must describe the same state"))
    # A pack that keeps its groups but drops a mandatory member is not self-consistent either:
    # every static group the role requires, and every static group the pack declares, owes all
    # of its registered members. Conditional skills stay outside this completeness rule.
    listed_names = {item["name"] for item in skills}
    for group in dict.fromkeys([*ROLE_PACKS[role], *(name for name in profiles if name in PROFILES)]):
        if group not in declared:
            rows.append(dict(scope="profiles", field="profiles",
                             reason=f"role {role} requires profile {group}"))
            continue
        missing = [name for name in PROFILES[group] if name not in listed_names]
        if missing:
            rows.append(dict(scope="skills", field="skills", profile=group,
                             reason=f"profile {group} requires skills {missing}"))
    return rows


def require_role_pack_consistency(data):
    """The compiler never emits a manifest that contradicts itself."""
    rows = role_pack_inconsistencies(data)
    require(not rows, "inconsistent role pack: " + "; ".join(
        f"{row.get('name') or row['scope']}: {row['reason']}" for row in rows))
    return data


def unique_keys(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "duplicate JSON keys in role pack")
    return data


def load_role_pack(file):
    file = Path(file)
    require(file.is_file() and file.stat().st_size <= ROLE_PACK_MAX_BYTES, f"role pack is missing or too large: {file}")
    def reject_constant(value):
        raise ValueError(f"invalid JSON constant {value} in role pack")

    try:
        data = json.loads(file.read_text(encoding="utf-8"), object_pairs_hook=unique_keys, parse_constant=reject_constant)
    except RecursionError as exc:
        raise ValueError("role pack JSON is nested too deeply") from exc
    return validate_role_pack(data)


def role_pack_allowed(role, name, profiles=None):
    if role == "pmo":
        return name in role_pack_names(role, profiles)
    # A non-PMO pack never carries PMO skills, whatever path or profile they claim.
    return name in role_pack_names(role, profiles) and name not in role_pack_names("pmo", profiles)


def role_pack_skill_profile(role, name, profiles=None):
    """Profile a role pack must declare for an authorized skill name."""
    table = PROFILES if profiles is None else profiles
    for group in ROLE_PACKS[role]:
        if name in table.get(group, ()):
            return group
    if role == "pmo" and name == PMO_OPTIONAL_SKILL[0]:
        return PMO_GROUP
    return None


def diff_role_pack(expected, actual):
    """Compare an authorized baseline manifest with a manifest or a skill catalog directory."""
    expected = load_role_pack(expected) if isinstance(expected, (str, Path)) else validate_role_pack(expected)
    role = expected["role"]
    if isinstance(actual, (str, Path)) and Path(actual).is_dir():
        actual = compile_role_pack(Path(actual), role)
    elif isinstance(actual, (str, Path)):
        actual = load_role_pack(actual)
    else:
        actual = validate_role_pack(actual)
    require(actual["role"] == role, f"role mismatch: expected {role}, actual {actual['role']}")
    # Both sides are authorized against the same registry, whatever carrier the actual side uses.
    registry = role_pack_registry()

    def index(skills):
        rows = {}
        for item in skills:
            rows.setdefault(item["name"], []).append(item)
        return rows

    differences = {kind: [] for kind in DIFF_CLASSES}
    for side, manifest in (("expected", expected), ("actual", actual)):
        for name, rows in sorted(index(manifest["skills"]).items()):
            if len(rows) > 1:
                differences["duplicate_name"].append(dict(side=side, name=name, count=len(rows)))
    wanted, found = index(expected["skills"]), index(actual["skills"])
    reported = set()
    allowed_profiles = role_pack_allowed_profiles(role)
    # Top-level profiles and every skill's declared profile are authorized per role, on both sides.
    for side, manifest in (("expected", expected), ("actual", actual)):
        for profile in manifest["profiles"]:
            if profile not in allowed_profiles:
                differences["unauthorized_resource"].append(dict(
                    side=side, scope="profiles", profile=profile, role=role,
                    reason=f"profile {profile} is not granted to role {role}"))
    # Both sides are held to the same allowed set; a tampered baseline is never trusted.
    for side, rows_by_name in (("expected", wanted), ("actual", found)):
        seen_profiles = set()
        for name, rows in sorted(rows_by_name.items()):
            if not role_pack_allowed(role, name, registry):
                differences["unauthorized_resource"].append(dict(side=side, name=name, path=rows[0]["path"], role=role))
                reported.add(name)
                continue
            registered = role_pack_skill_profile(role, name, registry)
            for row in rows:
                profile = row["profile"]
                if (profile in allowed_profiles and profile == registered) or (name, profile) in seen_profiles:
                    continue
                seen_profiles.add((name, profile))
                reason = (f"profile {profile} is not granted to role {role}" if profile not in allowed_profiles
                          else f"{name} belongs to profile {registered}, not {profile}")
                differences["unauthorized_resource"].append(dict(
                    side=side, scope="skills", name=name, profile=profile, role=role, reason=reason))
    for name, rows in sorted(found.items()):
        if role_pack_allowed(role, name, registry) and name not in wanted:
            differences["added"].append(dict(name=name, path=rows[0]["path"]))
            reported.add(name)
    for name in sorted(set(wanted) - set(found)):
        if role_pack_allowed(role, name, registry):
            differences["removed"].append(dict(name=name, path=wanted[name][0]["path"]))
            reported.add(name)
    for name in sorted(set(wanted) & set(found)):
        for field in SKILL_FIELDS:
            if wanted[name][0][field] != found[name][0][field]:
                differences["drifted"].append(dict(name=name, field=field,
                                                   expected=wanted[name][0][field], actual=found[name][0][field]))
    if expected["profiles"] != actual["profiles"]:
        differences["drifted"].append(dict(scope="profiles", field="profiles",
                                           expected=expected["profiles"], actual=actual["profiles"]))
    if role == "pmo":
        before, after = expected["optionalSkills"][0], actual["optionalSkills"][0]
        if before["status"] != after["status"] and PMO_OPTIONAL_SKILL[0] not in reported:
            kind = "added" if after["status"] == "present" else "removed"
            differences[kind].append(dict(name=PMO_OPTIONAL_SKILL[0], path=PMO_OPTIONAL_SKILL[1]))
    # A manifest that contradicts itself is drift, never a silent alignment and never a refusal
    # that would hide the field-level differences above.
    for side, manifest in (("expected", expected), ("actual", actual)):
        for row in role_pack_inconsistencies(manifest):
            differences["drifted"].append(dict(side=side, **row))
    # The canonical restrictions cannot be overridden by the baseline; extra baseline ones add to them.
    required = dict(ROLE_PACK_RESTRICTIONS[role])
    for item in expected["manualRestrictions"]:
        required.setdefault(item["id"], item["text"])
    for side, restrictions in (("expected", expected["manualRestrictions"]), ("actual", actual["manualRestrictions"])):
        present = {}
        for item in restrictions:
            present.setdefault(item["id"], []).append(item["text"])
        for key, text in sorted(required.items()):
            if key not in present:
                differences["missing_restriction"].append(dict(side=side, id=key, reason="absent"))
            elif present[key] != [text]:
                differences["missing_restriction"].append(dict(side=side, id=key, reason="changed"))
    return dict(schemaVersion=ROLE_PACK_SCHEMA_VERSION, role=role,
                status="aligned" if not any(differences.values()) else "drifted", differences=differences,
                expectedManifestSha256=expected["manifestSha256"], actualManifestSha256=actual["manifestSha256"],
                sourceCommitChanged=expected["sourceCommit"] != actual["sourceCommit"])


class SingleValueAction(argparse.Action):
    """Reject an empty value and any second occurrence of a single-value option before conversion."""

    def __init__(self, option_strings, dest, *, as_path=False, **kwargs):
        self.as_path = as_path
        super().__init__(option_strings, dest, **kwargs)

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error(f"{option_string} may be given at most once")
        if not isinstance(values, str) or values == "":
            parser.error(f"{option_string} requires a non-empty value")
        setattr(namespace, self.dest, Path(values) if self.as_path else values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--skill", action="append", help="repeat a canonical skill name for a union")
    selection.add_argument("--profile", action="append", choices=[*PROFILES, PMO_GROUP],
                           help="repeat for a union, default all; pmo exists only while the root carries that skill")
    parser.add_argument("--installed", type=Path, help="compare selected versions with this flat directory")
    parser.add_argument("--exact", action="store_true", help="also reject unselected entries from this catalog")
    role_pack = parser.add_mutually_exclusive_group()
    role_pack.add_argument("--compile-role-pack", action=SingleValueAction, choices=ROLE_PACKS, metavar="ROLE",
                           help="print the deterministic role pack manifest for " + ", ".join(ROLE_PACKS))
    role_pack.add_argument("--diff-role-pack", action=SingleValueAction, as_path=True, metavar="MANIFEST",
                           help="compare an authorized role pack manifest; exit 1 on any difference")
    parser.add_argument("--role-pack-actual", action=SingleValueAction, as_path=True, metavar="PATH",
                        help="actual manifest or catalog directory for --diff-role-pack, default this repository")
    parser.add_argument("--source-commit", action=SingleValueAction,
                        help="--compile-role-pack only: record this commit as sourceCommit instead of the local HEAD")
    args = parser.parse_args()
    try:
        if args.compile_role_pack is not None or args.diff_role_pack is not None:
            if args.skill or args.profile or args.installed or args.exact:
                parser.error("role pack options cannot be combined with --skill, --profile, --installed or --exact")
            if args.diff_role_pack is not None:
                if args.source_commit is not None:
                    parser.error("--source-commit requires --compile-role-pack")
                actual = args.role_pack_actual if args.role_pack_actual is not None else ROOT
                result = diff_role_pack(args.diff_role_pack, actual)
                print(json.dumps(result, sort_keys=True))
                return 1 if result["status"] != "aligned" else 0
            if args.role_pack_actual is not None:
                parser.error("--role-pack-actual requires --diff-role-pack")
            manifest = compile_role_pack(ROOT, args.compile_role_pack, source_commit=args.source_commit)
            sys.stdout.buffer.write(role_pack_bytes(manifest))
            sys.stdout.buffer.flush()
            return 0
        if args.role_pack_actual is not None or args.source_commit is not None:
            parser.error("--role-pack-actual and --source-commit require a role pack option")
        result = report(ROOT, args.profile, args.installed, args.exact, skill_names=args.skill)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        parser.error(str(exc))
    print(json.dumps(result))


if __name__ == "__main__":
    sys.exit(main())
