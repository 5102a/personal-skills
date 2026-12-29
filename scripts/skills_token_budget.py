#!/usr/bin/env python3
"""Measure KR2.2 skill context token budgets read-only.

The tool scans every ``skills/<category>/<skill>/SKILL.md`` entry and reports
the resident frontmatter description, the on-demand SKILL.md and reference
files with the pinned tiktoken encodings. ``o200k_base`` is the primary budget
encoding and ``cl100k_base`` is reported beside it as an annotation; the two
encodings are never mixed.

Tokenizer files are loaded only from a local tiktoken cache whose size and
SHA-256 are verified before loading. The tool never downloads encodings, never
falls back to an estimate, and never writes to the repository. Exit codes:
0 success, 1 primary resident budget exceeded or catalog baseline mismatch
under ``--check``, 2 usage, tokenizer, cache, baseline or skill-tree error.
"""

from __future__ import annotations

import argparse
from collections import deque
from datetime import date, datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile

try:
    import yaml
except ImportError:
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1
PRIMARY_ENCODING = "o200k_base"
ANNOTATION_ENCODING = "cl100k_base"
ENCODINGS = (PRIMARY_ENCODING, ANNOTATION_ENCODING)
RESIDENT_DESCRIPTION_LIMIT = 718
NEW_PATH_FIELDS = frozenset({
    "documents_sha256",
    "directory_sha256",
    "description_tokens",
    "resident_description_total",
    "resident_description_margin",
    "reference_count",
    "reason",
    "expires",
})
PINNED_TIKTOKEN_VERSION = "0.14.0"
PINNED_CACHE = {
    PRIMARY_ENCODING: {
        "file": "fb374d419588a4632f3f557e76b4b70aebbca790",
        "sha256": "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d",
    },
    ANNOTATION_ENCODING: {
        "file": "9b5ad71b2ce5302211f9c61530b329a4922fc6a4",
        "sha256": "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7",
    },
}
FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)^---[ \t]*$", re.M | re.S)
# Mirrors scripts/gate.py ALLOWED_CATEGORIES and validate_skill.validate_name.
ALLOWED_CATEGORIES = ("engineering", "frontend-qa", "git-workflow", "writing", "meta")
SKILL_NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MAX_SKILL_NAME_LENGTH = 48
VALIDATE_SKILL = ROOT / "skills/meta/custom-skill-creator/scripts/validate_skill.py"


class BudgetError(Exception):
    """Environment, tokenizer or skill-tree failure. Exit code 2."""


def configure_standard_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="strict")
            except (AttributeError, OSError, ValueError):
                pass


def resolve_cache_dir() -> Path:
    if "TIKTOKEN_CACHE_DIR" in os.environ:
        value = os.environ["TIKTOKEN_CACHE_DIR"]
    elif "DATA_GYM_CACHE_DIR" in os.environ:
        value = os.environ["DATA_GYM_CACHE_DIR"]
    else:
        value = str(Path(tempfile.gettempdir()) / "data-gym-cache")
    if not value:
        raise BudgetError(
            "tokenizer cache is disabled (cache directory variable is empty); "
            "refusing to download encodings"
        )
    return Path(value)


def verify_cache(cache_dir: Path) -> dict[str, dict[str, object]]:
    records: dict[str, dict[str, object]] = {}
    missing: list[str] = []
    for encoding in ENCODINGS:
        pinned = PINNED_CACHE[encoding]
        cache_file = cache_dir / pinned["file"]
        if not cache_file.is_file():
            missing.append(f"{encoding} ({pinned['file']})")
            continue
        raw = cache_file.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != pinned["sha256"]:
            raise BudgetError(
                f"tokenizer cache checksum mismatch for {encoding}: {cache_file} has "
                f"sha256 {digest}, expected {pinned['sha256']}; refusing to use or re-download it"
            )
        records[encoding] = {
            "cache_file": pinned["file"],
            "cache_sha256": digest,
            "cache_bytes": len(raw),
        }
    if missing:
        raise BudgetError(
            "tokenizer cache is missing offline encoding files: "
            + ", ".join(missing)
            + f" in {cache_dir}; populate the cache offline before running; "
            "this tool never downloads tokenizer files"
        )
    return records


def load_encoders() -> tuple[dict[str, object], dict[str, object]]:
    if yaml is None:
        raise BudgetError("PyYAML is required for frontmatter parsing; install PyYAML==6.0.3")
    try:
        import tiktoken
    except ImportError as exc:
        raise BudgetError(
            f"tiktoken {PINNED_TIKTOKEN_VERSION} is required for exact token counts; "
            "install it and provide a local encoder cache (no estimate fallback)"
        ) from exc
    version = getattr(tiktoken, "__version__", "unknown")
    if version != PINNED_TIKTOKEN_VERSION:
        raise BudgetError(
            f"tiktoken {PINNED_TIKTOKEN_VERSION} is required; found {version}"
        )
    cache_records = verify_cache(resolve_cache_dir())
    try:
        encoders = {name: tiktoken.get_encoding(name) for name in ENCODINGS}
    except (ImportError, ValueError, RuntimeError) as exc:
        raise BudgetError(f"unable to load tokenizer: {exc}") from exc
    encoder_meta: dict[str, object] = {
        "library": "tiktoken",
        "version": version,
        "encodings": {
            PRIMARY_ENCODING: {"role": "primary", **cache_records[PRIMARY_ENCODING]},
            ANNOTATION_ENCODING: {"role": "annotation", **cache_records[ANNOTATION_ENCODING]},
        },
    }
    return encoders, encoder_meta


def load_link_validator():
    if not VALIDATE_SKILL.is_file():
        raise BudgetError(f"link grammar helper is missing: {VALIDATE_SKILL}")
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location("validate_skill_token_budget", VALIDATE_SKILL)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (OSError, ImportError, AttributeError) as exc:
        raise BudgetError(f"unable to load link grammar helper {VALIDATE_SKILL}: {exc}") from exc
    finally:
        sys.dont_write_bytecode = previous


def token_count(encoder, text: str) -> int:
    return len(encoder.encode(text, disallowed_special=()))


def read_utf8(path: Path, label: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise BudgetError(f"unable to read {label} as UTF-8: {exc}") from exc


def reachable_files(skill_dir: Path, resource_links, docs: dict[str, str]) -> list[str]:
    root = skill_dir.resolve()
    seen = {"SKILL.md"}
    queue = deque(["SKILL.md"])
    while queue:
        source = queue.popleft()
        body = docs[source]
        source_dir = (root / source).parent
        for link in resource_links(body, include_inline=True):
            try:
                resolved = (source_dir / link).resolve()
            except (OSError, RuntimeError, ValueError):
                continue
            if not resolved.is_relative_to(root) or not resolved.is_file():
                continue
            rel = resolved.relative_to(root).as_posix()
            if rel in seen:
                continue
            seen.add(rel)
            if rel in docs:
                queue.append(rel)
    return sorted(seen)


def is_reference(rel: str) -> bool:
    return rel.startswith("references/") and rel.endswith(".md")


def parse_skill_metadata(skill_file: Path, text: str, name: str) -> tuple[str, dict[str, str], str]:
    match = FRONTMATTER_RE.match(text)
    if not match:
        raise BudgetError(f"missing YAML frontmatter: {skill_file}")
    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        raise BudgetError(f"invalid YAML frontmatter in {skill_file}: {exc}") from exc
    if not isinstance(meta, dict):
        raise BudgetError(f"frontmatter must be a mapping: {skill_file}")
    declared = meta.get("name")
    description = meta.get("description")
    if declared != name:
        raise BudgetError(f"frontmatter name {declared!r} does not match directory {name!r}: {skill_file}")
    if not isinstance(description, str) or not description.strip():
        raise BudgetError(f"frontmatter requires a non-empty string description: {skill_file}")
    return description, {str(key): value for key, value in meta.items()}, match.group(0)


def scan_skill(skill_file: Path, repo: Path, encoders: dict[str, object], resource_links) -> dict[str, object]:
    skill_dir = skill_file.parent
    name = skill_dir.name
    rel_dir = skill_dir.relative_to(repo).as_posix()
    text = read_utf8(skill_file, f"{rel_dir}/SKILL.md")
    description, _meta, frontmatter_raw = parse_skill_metadata(skill_file, text, name)

    files: dict[str, str] = {}
    file_tokens: dict[str, dict[str, int]] = {}
    docs: dict[str, str] = {"SKILL.md": text}
    # Walk without following symlinks: a symlinked entry is never a legitimate
    # regular file of the measured tree and must not be silently skipped.
    walk_errors: list[str] = []

    def onerror(exc: OSError) -> None:
        walk_errors.append(f"{getattr(exc, 'filename', '')}: {exc}")

    for dirpath, dirnames, filenames in os.walk(skill_dir, followlinks=False, onerror=onerror):
        dirnames.sort()
        base = Path(dirpath)
        for filename in sorted(filenames):
            path = base / filename
            if path.is_symlink() or not path.is_file():
                continue
            rel = path.relative_to(skill_dir).as_posix()
            body = text if rel == "SKILL.md" else read_utf8(path, f"{rel_dir}/{rel}")
            files[rel] = body
            file_tokens[rel] = {enc_name: token_count(encoder, body) for enc_name, encoder in encoders.items()}
            if is_reference(rel):
                docs[rel] = body

    reachable = reachable_files(skill_dir, resource_links, docs)
    all_refs = sorted(rel for rel in files if is_reference(rel))
    reachable_refs = sorted(rel for rel in reachable if is_reference(rel))
    unreferenced_refs = sorted(set(all_refs) - set(reachable_refs))

    reference_entries = [
        {"path": rel, "tokens": file_tokens[rel], "reachable": rel in set(reachable_refs)}
        for rel in all_refs
    ]
    references_tokens = {
        enc_name: sum(file_tokens[rel][enc_name] for rel in all_refs)
        for enc_name in ENCODINGS
    }
    skill_md_tokens = dict(file_tokens["SKILL.md"])
    on_demand_total = {
        enc_name: skill_md_tokens[enc_name]
        + sum(file_tokens[rel][enc_name] for rel in reachable_refs)
        for enc_name in ENCODINGS
    }
    directory_tokens = {
        enc_name: sum(file_tokens[rel][enc_name] for rel in files)
        for enc_name in ENCODINGS
    }
    return {
        "name": name,
        "category": skill_dir.relative_to(repo).parts[1],
        "path": rel_dir,
        "documents_sha256": hashlib.sha256(
            json.dumps(docs, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
        "directory_sha256": hashlib.sha256(
            json.dumps(files, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
        "description_chars": len(description),
        "description_utf8_bytes": len(description.encode("utf-8")),
        "description_tokens": {
            enc_name: token_count(encoder, description)
            for enc_name, encoder in encoders.items()
        },
        "frontmatter_tokens": {
            enc_name: token_count(encoder, frontmatter_raw)
            for enc_name, encoder in encoders.items()
        },
        "skill_md_bytes": len(text.encode("utf-8")),
        "skill_md_lines": len(text.splitlines()),
        "skill_md_tokens": skill_md_tokens,
        "references": reference_entries,
        "references_tokens": references_tokens,
        "reachable_references": reachable_refs,
        "unreferenced_references": unreferenced_refs,
        "on_demand_total": on_demand_total,
        "directory_tokens": directory_tokens,
        "walk_errors": walk_errors,
    }


def methodology_document() -> dict[str, object]:
    return {
        "name": "kr2.2-skill-token-budget",
        "primary_encoding": PRIMARY_ENCODING,
        "annotation_encoding": ANNOTATION_ENCODING,
        "tokenizer": "tiktoken",
        "pinned_tokenizer_version": PINNED_TIKTOKEN_VERSION,
        "count_rule": (
            "len(encoder.encode(text, disallowed_special=())) on raw UTF-8 decoded text; "
            "no Unicode normalization, markdown rendering, chat template, system prompt or client wrapper"
        ),
        "resident_description": "YAML frontmatter description scalar of SKILL.md",
        "on_demand_skill_md": "entire SKILL.md file including frontmatter",
        "references": "references/**/*.md files under each skill",
        "reachable_references": (
            "references transitively reachable from SKILL.md through the repository resource-link grammar "
            "(validate_skill.resource_links with include_inline=True)"
        ),
        "unreferenced_references": "references not transitively reachable from SKILL.md",
        "on_demand_total": (
            "SKILL.md tokens plus reachable reference tokens; a static upper-bound proxy, "
            "not observed client loading"
        ),
        "resident_excludes": "system prompts, tool schemas, client wrappers, chat templates",
        "offline_requirement": {
            "cache_env_priority": ["TIKTOKEN_CACHE_DIR", "DATA_GYM_CACHE_DIR", "tempdir/data-gym-cache"],
            "pinned_files": {
                encoding: dict(spec) for encoding, spec in PINNED_CACHE.items()
            },
            "network_download": "forbidden; missing or mismatched cache exits 2 without loading or estimating",
        },
        "encoding_roles": {
            PRIMARY_ENCODING: "primary budget metric; enforced by --check",
            ANNOTATION_ENCODING: "annotation metric; reported alongside and never enforced",
        },
        "honest_boundaries": [
            "static token estimate is not the real client injection amount",
            "real on-demand loading rate and per-task injection volume have n=0 observations",
        ],
    }


def build_report(
    repo: Path,
    encoders: dict[str, object],
    encoder_meta: dict[str, object],
    *,
    max_resident: int | None = None,
) -> dict[str, object]:
    if yaml is None:
        raise BudgetError("PyYAML is required for frontmatter parsing; install PyYAML==6.0.3")
    for encoding in ENCODINGS:
        if encoding not in encoders:
            raise BudgetError(f"missing encoder for {encoding}")
    repo = repo.resolve()
    skills_root = repo / "skills"
    # Symlinked entries are never measured and never followed; baseline_changes
    # reports them as drift. An empty measurable list caused by symlinks stays
    # empty instead of failing with exit code 2.
    symlinked_root = skills_root.is_symlink()
    if not symlinked_root and not skills_root.is_dir():
        raise BudgetError(f"skills directory not found: {skills_root}")
    skill_files: list[Path] = []
    symlink_skipped = symlinked_root
    if not symlinked_root:
        for category in sorted(skills_root.iterdir()):
            if category.is_symlink():
                symlink_skipped = True
                continue
            if not category.is_dir():
                continue
            for skill_dir in sorted(category.iterdir()):
                if skill_dir.is_symlink():
                    symlink_skipped = True
                    continue
                if not skill_dir.is_dir():
                    continue
                entry = skill_dir / "SKILL.md"
                if entry.is_symlink():
                    symlink_skipped = True
                    continue
                if entry.is_file():
                    skill_files.append(entry)
    if not skill_files and not symlink_skipped:
        raise BudgetError(f"no skills found under {skills_root} (expected skills/*/*/SKILL.md)")

    resource_links = load_link_validator().resource_links
    skills: list[dict[str, object]] = []
    seen_names: dict[str, str] = {}
    for skill_file in skill_files:
        name = skill_file.parent.name
        if name in seen_names:
            raise BudgetError(
                f"duplicate skill name {name!r}: {seen_names[name]} and {skill_file.parent.relative_to(repo).as_posix()}"
            )
        seen_names[name] = skill_file.parent.relative_to(repo).as_posix()
        skills.append(scan_skill(skill_file, repo, encoders, resource_links))

    def total(field: str, encoding: str) -> int:
        return sum(skill[field][encoding] for skill in skills)

    resident_total = {
        encoding: sum(skill["description_tokens"][encoding] for skill in skills)
        for encoding in ENCODINGS
    }
    skill_md_total = {encoding: total("skill_md_tokens", encoding) for encoding in ENCODINGS}
    references_total = {encoding: total("references_tokens", encoding) for encoding in ENCODINGS}
    on_demand_total = {encoding: total("on_demand_total", encoding) for encoding in ENCODINGS}
    directory_total = {encoding: total("directory_tokens", encoding) for encoding in ENCODINGS}
    frontmatter_total = {encoding: total("frontmatter_tokens", encoding) for encoding in ENCODINGS}
    unreferenced: list[dict[str, object]] = []
    for skill in skills:
        for entry in skill["references"]:
            if not entry["reachable"]:
                unreferenced.append({
                    "skill": skill["name"],
                    "path": entry["path"],
                    "tokens": dict(entry["tokens"]),
                })

    max_static: dict[str, dict[str, object]] = {}
    for encoding in ENCODINGS:
        if skills:
            best = max(skills, key=lambda skill: (skill["on_demand_total"][encoding], skill["name"]))
            max_static[encoding] = {"skill": best["name"], "tokens": best["on_demand_total"][encoding]}
        else:
            max_static[encoding] = {"skill": None, "tokens": 0}

    limit = RESIDENT_DESCRIPTION_LIMIT if max_resident is None else max_resident
    limit_source = "default" if max_resident is None else "override:--max-resident"
    primary_value = resident_total[PRIMARY_ENCODING]
    annotation_value = resident_total[ANNOTATION_ENCODING]
    evaluation = {
        "primary": {
            "encoding": PRIMARY_ENCODING,
            "metric": "resident_description_total",
            "value": primary_value,
            "limit": limit,
            "margin": limit - primary_value,
            "within_threshold": primary_value <= limit,
            "enforced": True,
        },
        "annotation": {
            "encoding": ANNOTATION_ENCODING,
            "metric": "resident_description_total",
            "value": annotation_value,
            "limit": limit,
            "margin": limit - annotation_value,
            "within_threshold": annotation_value <= limit,
            "enforced": False,
            "note": "annotation only; reported beside the primary metric and never fails --check",
        },
        "check_passed": primary_value <= limit,
    }
    totals = {
        "skill_count": len(skills),
        "description_chars": sum(skill["description_chars"] for skill in skills),
        "description_utf8_bytes": sum(skill["description_utf8_bytes"] for skill in skills),
        "description_tokens": resident_total,
        "frontmatter_tokens": frontmatter_total,
        "skill_md_bytes": sum(skill["skill_md_bytes"] for skill in skills),
        "skill_md_tokens": skill_md_total,
        "references_files": sum(len(skill["references"]) for skill in skills),
        "references_tokens": references_total,
        "on_demand_total": on_demand_total,
        "skill_md_plus_all_references": {
            encoding: skill_md_total[encoding] + references_total[encoding]
            for encoding in ENCODINGS
        },
        "directory_tokens": directory_total,
        "skills_with_references": sum(1 for skill in skills if skill["references"]),
        "skills_without_references": sum(1 for skill in skills if not skill["references"]),
        "unreferenced_reference_count": len(unreferenced),
    }
    return {
        "schema": SCHEMA,
        "methodology": methodology_document(),
        "encoder": encoder_meta,
        "skills": skills,
        "totals": totals,
        "resident_description_total": resident_total,
        "max_single_skill_static": max_static,
        "unreferenced_references": unreferenced,
        "thresholds": {
            "primary_encoding": PRIMARY_ENCODING,
            "annotation_encoding": ANNOTATION_ENCODING,
            "resident_description_max": limit,
            "resident_description_max_source": limit_source,
            "annotation_enforced": False,
        },
        "evaluation": evaluation,
    }


def validate_transitions(expected: dict, transitions: object) -> None:
    if not isinstance(transitions, dict):
        raise BudgetError("token baseline transitions must be a mapping")
    today = datetime.now(timezone.utc).date()
    for path, item in transitions.items():
        if path not in expected or not re.fullmatch(r"skills/[a-z0-9-]+/[a-z0-9-]+", path):
            raise BudgetError(f"unknown transition path: {path}")
        if not isinstance(item, dict) or set(item) != {
            "documents_sha256", "description_tokens", "reason", "expires"
        }:
            raise BudgetError(f"invalid transition fields: {path}")
        digest = item["documents_sha256"]
        for value in (expected[path], digest):
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise BudgetError(f"invalid transition digest: {path}")
        if digest == expected[path]:
            raise BudgetError(f"unchanged transition digest: {path}")
        counts = item["description_tokens"]
        if (not isinstance(counts, dict) or set(counts) != set(ENCODINGS)
                or any(type(n) is not int or n <= 0 for n in counts.values())):
            raise BudgetError(f"invalid transition description tokens: {path}")
        if not isinstance(item["reason"], str) or not item["reason"].strip():
            raise BudgetError(f"missing transition reason: {path}")
        try:
            expires = date.fromisoformat(item["expires"])
        except (TypeError, ValueError) as exc:
            raise BudgetError(f"invalid transition expiry: {path}") from exc
        if expires.isoformat() != item["expires"] or expires < today:
            raise BudgetError(f"invalid or expired transition: {path}")


def validate_new_path_transitions(expected: dict, new_paths: object) -> None:
    """Structurally validate the absent -> target registrations. Exit code 2."""
    if not isinstance(new_paths, dict):
        raise BudgetError("token baseline new_path_transitions must be a mapping")
    today = datetime.now(timezone.utc).date()
    for path, item in new_paths.items():
        parts = path.split("/") if isinstance(path, str) else []
        if (len(parts) != 3 or parts[0] != "skills" or parts[1] not in ALLOWED_CATEGORIES
                or len(parts[2]) > MAX_SKILL_NAME_LENGTH or not SKILL_NAME_RE.fullmatch(parts[2])):
            raise BudgetError(f"invalid new path transition path: {path}")
        if path in expected:
            raise BudgetError(f"new path transition already pinned by the baseline: {path}")
        if not isinstance(item, dict) or set(item) != NEW_PATH_FIELDS:
            raise BudgetError(f"invalid new path transition fields: {path}")
        for field in ("documents_sha256", "directory_sha256"):
            value = item[field]
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise BudgetError(f"invalid new path transition digest: {path}")
        for field, minimum in (("description_tokens", 1), ("resident_description_total", 0)):
            counts = item[field]
            if (not isinstance(counts, dict) or set(counts) != set(ENCODINGS)
                    or any(type(n) is not int or n < minimum for n in counts.values())):
                raise BudgetError(f"invalid new path transition {field}: {path}")
        if type(item["reference_count"]) is not int or item["reference_count"] < 0:
            raise BudgetError(f"invalid new path transition reference count: {path}")
        if not isinstance(item["reason"], str) or not item["reason"].strip():
            raise BudgetError(f"missing new path transition reason: {path}")
        try:
            expires = date.fromisoformat(item["expires"])
        except (TypeError, ValueError) as exc:
            raise BudgetError(f"invalid new path transition expiry: {path}") from exc
        if expires.isoformat() != item["expires"] or expires < today:
            raise BudgetError(f"invalid or expired new path transition: {path}")
        margin = item["resident_description_margin"]
        if type(margin) is not int:
            raise BudgetError(f"invalid new path transition margin: {path}")
        declared = item["resident_description_total"][PRIMARY_ENCODING]
        if margin != RESIDENT_DESCRIPTION_LIMIT - declared:
            raise BudgetError(f"inconsistent new path transition margin: {path}")


def has_symlinked_component(repo: Path, path: str) -> bool:
    """True when any component of the registered path is a symlink."""
    current = repo
    for part in path.split("/"):
        current = current / part
        if current.is_symlink():
            return True
    return False


def audit_skill_tree(skill_dir: Path) -> tuple[list[str], list[str]]:
    """Symlinked entries and traversal errors under the skill directory, root included.

    Traversal errors (unreadable subdirectories) make the tree unverifiable, so
    they are recorded instead of being silently skipped by ``os.walk``.
    """
    symlinks = ["."] if skill_dir.is_symlink() else []
    errors: list[str] = []

    def onerror(exc: OSError) -> None:
        errors.append(f"{getattr(exc, 'filename', '')}: {exc}")

    for dirpath, dirnames, filenames in os.walk(skill_dir, followlinks=False, onerror=onerror):
        base = Path(dirpath)
        for name in sorted(dirnames) + sorted(filenames):
            candidate = base / name
            if candidate.is_symlink():
                symlinks.append(candidate.relative_to(skill_dir).as_posix())
    return symlinks, errors


def new_path_mismatch(repo: Path, path: str, item: dict, actual: dict | None,
                      report: dict[str, object], validator) -> bool:
    """True when the registered path is in a state other than absent or exact target."""
    if item["resident_description_margin"] < 0:
        return True
    skill_dir = repo / path
    if has_symlinked_component(repo, path):
        return True
    if actual is None:
        # Absent must be proven: no directory entry of any kind, dangling symlinks included.
        return os.path.lexists(skill_dir)
    symlinks, traversal_errors = audit_skill_tree(skill_dir)
    if symlinks or traversal_errors or actual.get("walk_errors"):
        return True
    if actual["documents_sha256"] != item["documents_sha256"]:
        return True
    if actual["directory_sha256"] != item["directory_sha256"]:
        return True
    if actual["description_tokens"] != item["description_tokens"]:
        return True
    if report["resident_description_total"] != item["resident_description_total"]:
        return True
    if len(actual["references"]) != item["reference_count"]:
        return True
    if actual["unreferenced_references"]:
        return True
    return bool(validator.invalid_resource_links(
        skill_dir, read_utf8(skill_dir / "SKILL.md", path)
    ))


def symlinked_skill_entries(repo: Path) -> list[str]:
    """Paths of every symlinked entry at or under skills/, without following any of them."""
    skills_root = repo / "skills"
    if skills_root.is_symlink():
        return ["skills"]
    if not skills_root.is_dir():
        return []
    found: list[str] = []
    for category in sorted(skills_root.iterdir()):
        if category.is_symlink():
            found.append(category.relative_to(repo).as_posix())
            continue
        if not category.is_dir():
            continue
        for candidate in sorted(category.iterdir()):
            if candidate.is_symlink() or (candidate / "SKILL.md").is_symlink():
                found.append(candidate.relative_to(repo).as_posix())
    return found


def baseline_changes(repo: Path, report: dict[str, object]) -> list[str]:
    baseline = repo / "tests/token-baseline.json"
    # Keep standalone --repo probes usable without a repository contract.
    if repo != ROOT and not baseline.exists() and not (repo / "scripts/skills_token_budget.py").exists():
        return []
    if baseline.is_symlink() or not baseline.is_file():
        raise BudgetError(f"missing or non-regular token baseline: {baseline}")

    def unique_entries(pairs):
        entries = dict(pairs)
        if len(entries) != len(pairs):
            raise BudgetError(f"duplicate token baseline key: {baseline}")
        return entries

    try:
        expected = json.loads(read_utf8(baseline, "token baseline"), object_pairs_hook=unique_entries)
    except json.JSONDecodeError as exc:
        raise BudgetError(f"invalid token baseline: {exc}") from exc
    if not isinstance(expected, dict):
        raise BudgetError(f"token baseline must be a path-to-digest mapping: {baseline}")
    transitions = expected.pop("transitions", {})
    validate_transitions(expected, transitions)
    new_paths = expected.pop("new_path_transitions", {})
    validate_new_path_transitions(expected, new_paths)
    actual = {item["path"]: item for item in report["skills"]}
    registered = set(new_paths)
    changed = {path for path in expected.keys() ^ actual.keys() if path not in registered}
    for path in expected.keys() & actual.keys():
        item = actual[path]
        if item["documents_sha256"] == expected[path]:
            continue
        target = transitions.get(path)
        if (not target or item["documents_sha256"] != target["documents_sha256"]
                or item["description_tokens"] != target["description_tokens"]
                or item["unreferenced_references"]
                or load_link_validator().invalid_resource_links(
                    repo / path, read_utf8(repo / path / "SKILL.md", path)
                )):
            changed.add(path)
    if new_paths:
        validator = load_link_validator()
        for path, item in new_paths.items():
            if new_path_mismatch(repo, path, item, actual.get(path), report, validator):
                changed.add(path)
    changed.update(symlinked_skill_entries(repo))
    return sorted(changed)


def format_tokens(tokens: dict[str, int]) -> str:
    return ", ".join(f"{encoding}={tokens[encoding]}" for encoding in ENCODINGS)


def format_summary(report: dict[str, object]) -> str:
    encoder = report["encoder"]
    totals = report["totals"]
    evaluation = report["evaluation"]
    thresholds = report["thresholds"]
    primary = evaluation["primary"]
    annotation = evaluation["annotation"]
    lines = [
        f"Skill token budget (tiktoken {encoder['version']}; primary={PRIMARY_ENCODING}, "
        f"annotation={ANNOTATION_ENCODING})",
        f"Skills: {totals['skill_count']}; references files: {totals['references_files']}; "
        f"unreferenced references: {totals['unreferenced_reference_count']}",
        f"Resident description total: {format_tokens(report['resident_description_total'])}",
        f"SKILL.md total: {format_tokens(totals['skill_md_tokens'])}",
        f"References total: {format_tokens(totals['references_tokens'])}",
        f"On-demand static total (SKILL.md + reachable references): {format_tokens(totals['on_demand_total'])}",
        f"All SKILL.md + all references: {format_tokens(totals['skill_md_plus_all_references'])}",
        f"Directory total: {format_tokens(totals['directory_tokens'])}",
    ]
    for encoding in ENCODINGS:
        best = report["max_single_skill_static"][encoding]
        lines.append(f"Max single-skill static ({encoding}): {best['skill']} {best['tokens']}")
    lines.append(
        f"Threshold: resident description <= {thresholds['resident_description_max']} "
        f"({thresholds['resident_description_max_source']})"
    )
    primary_state = "PASS" if primary["within_threshold"] else "FAIL"
    annotation_state = "within" if annotation["within_threshold"] else "over"
    lines.append(
        f"  primary {PRIMARY_ENCODING}: {primary['value']} <= {primary['limit']} -> "
        f"{primary_state} (enforced)"
    )
    lines.append(
        f"  annotation {ANNOTATION_ENCODING}: {annotation['value']} vs {annotation['limit']} -> "
        f"{annotation_state} (reported only, not enforced)"
    )
    lines.append(f"Check result: {'PASS' if evaluation['check_passed'] else 'FAIL'} "
                 f"(primary {PRIMARY_ENCODING})")
    if report["unreferenced_references"]:
        lines.append("Unreferenced references:")
        for item in report["unreferenced_references"]:
            lines.append(
                f"  {item['skill']}/{item['path']}: {format_tokens(item['tokens'])}"
            )
    lines.append("Per skill (description | SKILL.md | on-demand static):")
    for skill in report["skills"]:
        lines.append(
            f"  {skill['name']}: {format_tokens(skill['description_tokens'])} | "
            f"{format_tokens(skill['skill_md_tokens'])} | {format_tokens(skill['on_demand_total'])}"
        )
    return "\n".join(lines)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--repo", type=Path, default=ROOT,
                        help="repository root to scan read-only (default: this repository)")
    parser.add_argument("--json", action="store_true",
                        help="print the stable machine-readable JSON report")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="check catalog fingerprints and the fixed primary resident limit")
    mode.add_argument("--max-resident", type=int, default=None,
                      help="override the primary resident limit in report mode only")
    args = parser.parse_args(argv)
    if args.max_resident is not None and args.max_resident < 0:
        parser.error("--max-resident must be >= 0")
    return args


def main(argv: list[str] | None = None) -> int:
    configure_standard_streams()
    args = parse_args(argv)
    try:
        encoders, encoder_meta = load_encoders()
        report = build_report(args.repo, encoders, encoder_meta, max_resident=args.max_resident)
        if args.check:
            changed = baseline_changes(args.repo.resolve(), report)
            if changed:
                report["evaluation"]["check_passed"] = False
                print(f"error: token baseline mismatch: {', '.join(changed)}", file=sys.stderr)
    except (BudgetError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_summary(report))
    if args.check and not report["evaluation"]["check_passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
