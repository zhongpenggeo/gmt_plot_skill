#!/usr/bin/env python3
"""Skill packaging conventions (no PyYAML dependency).

The Agent Skills spec requires kebab-case `name` (lowercase letters, digits,
hyphens), a description under 1024 characters, only known top-level keys, and
a SKILL.md that stays small enough to load on every invocation.  Claude Code
itself is more permissive (colon / underscore names load and the directory name
is canonical), but the portable package rule is the stricter one.

The directories keep their historical `gmt_plot-*` spelling because the
external evaluator matches `gmt_plot-*` in transcripts; the frontmatter uses the
kebab form, which Claude Code registers as an alias and never lets shadow the
directory name.

    python test/check_skills.py

Exit code 1 on any violation.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILLS = ROOT / ".claude" / "skills"
ALLOWED = {"name", "description", "license", "allowed-tools", "metadata", "compatibility"}
KEBAB = re.compile(r"^[a-z0-9-]+$")
MAX_LINES = 500
MAX_DESC = 1024


def frontmatter(text):
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    return text[3:end].strip("\n")


def top_level_keys(block):
    return [m.group(1) for m in re.finditer(r"(?m)^([A-Za-z0-9_-]+):", block)]


def description_value(block):
    m = re.search(r"(?ms)^description:\s*(.*?)(?=^[A-Za-z0-9_-]+:|\Z)", block)
    if not m:
        return ""
    value = m.group(1).strip()
    if value.startswith(">"):
        value = value[1:]
    return " ".join(line.strip() for line in value.splitlines()).strip()


def main():
    errors = []
    for skill in sorted(p for p in SKILLS.iterdir() if p.is_dir()):
        md = skill / "SKILL.md"
        if not md.exists():
            errors.append(f"{skill.name}: missing SKILL.md")
            continue
        text = md.read_text()
        block = frontmatter(text)
        if block is None:
            errors.append(f"{skill.name}: no YAML frontmatter")
            continue
        keys = top_level_keys(block)
        extra = set(keys) - ALLOWED
        if extra:
            errors.append(f"{skill.name}: unexpected frontmatter keys {sorted(extra)}")
        name = re.search(r"(?m)^name:\s*(\S+)\s*$", block)
        if not name:
            errors.append(f"{skill.name}: missing name")
        else:
            value = name.group(1)
            if not KEBAB.match(value):
                errors.append(f"{skill.name}: name {value!r} is not kebab-case")
            if value.startswith("-") or value.endswith("-") or "--" in value:
                errors.append(f"{skill.name}: name {value!r} has bad hyphens")
            if len(value) > 64:
                errors.append(f"{skill.name}: name longer than 64 chars")
            if value != skill.name.replace("_", "-"):
                errors.append(f"{skill.name}: name {value!r} != directory "
                              f"{skill.name!r} (kebab form)")
        desc = description_value(block)
        if not desc:
            errors.append(f"{skill.name}: missing description")
        elif len(desc) > MAX_DESC:
            errors.append(f"{skill.name}: description {len(desc)} chars > {MAX_DESC}")
        if "<" in desc or ">" in desc:
            errors.append(f"{skill.name}: description contains angle brackets")
        lines = len(text.splitlines())
        if lines > MAX_LINES:
            errors.append(f"{skill.name}: SKILL.md {lines} lines > {MAX_LINES}")

    for err in errors:
        print(f"FAIL {err}")
    print(f"skills: {'PASS' if not errors else 'FAIL'} "
          f"({len(list(SKILLS.iterdir()))} skills, kebab names, <= {MAX_LINES} lines)")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())