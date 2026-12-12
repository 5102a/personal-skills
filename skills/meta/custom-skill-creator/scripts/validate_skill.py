#!/usr/bin/env python3
"""Validate a custom skill against a portable skill contract."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import unquote

import yaml


FORBIDDEN_DOC_NAMES = {
    "README.md",
    "CHANGELOG.md",
    "INSTALLATION_GUIDE.md",
    "QUICK_REFERENCE.md",
}

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill_dir", type=Path)
    parser.add_argument(
        "--forbid-term",
        action="append",
        default=[],
        help="Context-specific term that must not appear in text files. Repeat as needed.",
    )
    return parser.parse_args()


class FrontmatterLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node)
            if not isinstance(key, str) or key in keys:
                raise yaml.YAMLError("mapping keys must be unique strings")
            keys.add(key)
        return super().construct_mapping(node, deep=deep)


def parse_frontmatter(text: str) -> tuple[str | None, str | None, str | None]:
    block = re.match(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", text, re.M | re.S)
    if not block:
        return None, None, "missing YAML frontmatter block"
    try:
        data = yaml.load(block.group(1), Loader=FrontmatterLoader)
    except (yaml.YAMLError, RecursionError, ValueError, OverflowError):
        return None, None, "invalid YAML frontmatter"
    if not isinstance(data, dict) or any(
        not isinstance(data.get(key), str) or not data[key].strip()
        for key in ("name", "description")
    ):
        return None, None, "frontmatter requires non-empty string name and description"
    return data["name"], data["description"], None


def validate_name(name: str) -> bool:
    return len(name) <= 48 and bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name))


def resource_links(text: str, *, include_inline: bool = True) -> list[str]:
    links = []
    fence = ""
    markdown = r"\[[^\]]*\]\(\s*(<[^>]+>|[^)\s]+)[^)]*\)"
    inline = r"`((?:references|scripts|assets)/[\w./-]+\.[\w-]+)`"
    for line in text.splitlines():
        opening = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if opening:
            marker, rest = opening.groups()
            if not fence:
                fence = marker
            elif marker.startswith(fence) and not rest.strip():
                fence = ""
            continue
        if fence or line.startswith(("    ", "\t")):
            continue
        if not include_inline:
            line = re.sub(r"`+[^`]*`+", "", line)
        for match in re.finditer(markdown + "|" + inline if include_inline else markdown, line):
            target = next(group for group in match.groups() if group).strip("<>").split("#", 1)[0]
            if target and not target.startswith("//") and not re.match(r"^[a-z][a-z\d+.-]*:", target, re.I):
                links.append(unquote(target))
    return list(dict.fromkeys(links))


def invalid_resource_links(skill_dir: Path, text: str) -> list[str]:
    root = skill_dir.resolve()
    invalid = []
    documents = [(root / "SKILL.md", text)]
    references = root / "references"
    if references.is_dir() and not references.is_symlink() and references.resolve().is_relative_to(root):
        for reference in sorted(references.rglob("*.md")):
            if not reference.is_symlink() and reference.is_file() and reference.resolve().is_relative_to(root):
                try:
                    documents.append((reference, reference.read_text(encoding="utf-8")))
                except (OSError, UnicodeError):
                    invalid.append(str(reference.relative_to(root)))
    for source, body in documents:
        for link in resource_links(body, include_inline=source.name == "SKILL.md" and source.parent == root):
            try:
                destination = (source.parent / link).resolve()
                if destination.is_relative_to(root) and (
                    destination.is_file() or (link.endswith("/") and destination.is_dir())
                ):
                    continue
            except (OSError, RuntimeError, ValueError):
                pass
            invalid.append(link if source.parent == root else f"{source.relative_to(root).as_posix()} -> {link}")
    return invalid


def is_draft(text: str) -> bool:
    return any(marker in text for marker in (
        "<!-- skill-scaffold: draft -->",
        "<trigger condition>",
        "<boundary condition>",
        "<smallest workflow that fulfils the request>",
        "<observable outcome and failure conditions>",
    ))


def guidance_issues(text: str) -> list[str]:
    body = re.sub(r"\A---[ \t]*\r?\n.*?^---[ \t]*(?:\r?\n|\Z)", "", text, count=1, flags=re.M | re.S)
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    body = re.sub(r"^ {0,3}(?:`{3,}|~{3,}).*?^ {0,3}(?:`{3,}|~{3,})[ \t]*$", "", body, flags=re.M | re.S)
    # A heading counts only when it introduces content before the next heading.
    sections = re.split(r"(?=^ {0,3}#{1,6}[ \t])", body, flags=re.M)
    populated = []
    for section in sections:
        heading, separator, content = section.partition("\n")
        if re.match(r"^ {0,3}#{1,6}[ \t]", heading):
            if separator and re.search(r"\w", content):
                populated.append(section)
        else:
            populated.append(section)
    guidance = "\n".join(populated)
    checks = (
        (r"不适用|不要使用|不适合|边界|不(?:用|使用)(?:本|此)技能|Do Not Use|When not to use|Boundary",
         "SKILL.md lacks explicit non-trigger/boundary guidance"),
        (r"验收|验证|自检|检查清单|检查输出|校验|Verify|Verification|Validation|Checklist|断言",
         "SKILL.md lacks explicit verification/checklist section"),
    )
    return [message for pattern, message in checks if not re.search(pattern, guidance, re.I)]


def main() -> int:
    args = parse_args()
    skill_dir = args.skill_dir
    skill_md = skill_dir / "SKILL.md"
    files = [path for path in skill_dir.rglob("*") if path.is_file()]
    forbidden = [path.as_posix() for path in files if path.name in FORBIDDEN_DOC_NAMES]
    text_files = []
    for path in files:
        try:
            text_files.append((path, path.read_text(encoding="utf-8")))
        except UnicodeDecodeError:
            continue
    coupling_hits = [
        {"file": path.as_posix(), "term_index": index}
        for path, text in text_files
        for index, term in enumerate(args.forbid_term, 1)
        if term in text
    ]
    text = skill_md.read_text(encoding="utf-8") if skill_md.is_file() else ""
    name, description, error = parse_frontmatter(text)
    issues = []
    if error:
        issues.append(error)
    elif not validate_name(name) or name != skill_dir.resolve().name:
        issues.append("name must match a kebab-case directory of up to 48 characters")
    if description is not None and not 20 <= len(description) <= 600:
        issues.append("description must contain 20 to 600 characters")
    if is_draft(text):
        issues.append("replace the scaffold placeholders and remove the draft marker")
    elif not error:
        issues.extend(guidance_issues(text))
    broken_links = invalid_resource_links(skill_dir, text)
    if broken_links:
        issues.append("missing resource or resource outside the skill directory")
    report = {
        "skill_dir": skill_dir.as_posix(),
        "frontmatter": error is None,
        "issues": issues,
        "invalid_resource_count": len(broken_links),
        "has_references": (skill_dir / "references").is_dir(),
        "has_assets_templates": (skill_dir / "assets" / "templates").is_dir(),
        "has_scripts": (skill_dir / "scripts").is_dir(),
        "forbidden_docs": forbidden,
        "generic_coupling_hits": coupling_hits,
        "skill_md_lines": len(text.splitlines()),
    }
    report["status"] = (
        "pass" if not issues and not forbidden and not coupling_hits else "fail"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
