#!/usr/bin/env python3
"""Check repository Markdown inline links, fences, and Django command references.

External URLs and runtime behavior are not checked. Uses only the standard library.
"""

import json
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent


def markdown_text(text):
    """Blank fenced examples while preserving line numbers for error locations."""
    fence = None
    lines = []
    for line in text.splitlines(keepends=True):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line.rstrip("\r\n"))
        if fence is None and marker:
            fence = marker.group(1)
            lines.append("\n" if line.endswith("\n") else "")
        elif fence is not None:
            if (
                marker
                and marker.group(1)[0] == fence[0]
                and len(marker.group(1)) >= len(fence)
                and not marker.group(2).strip()
            ):
                fence = None
            lines.append("\n" if line.endswith("\n") else "")
        else:
            lines.append(line)
    return "".join(lines), fence is not None


def anchors(text):
    found = set()
    counts = {}
    for line in markdown_text(text)[0].splitlines():
        heading = re.match(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
        if heading:
            title = re.sub(r"\[([^\]]*)\]\([^)]+\)", r"\1", heading.group(1))
            slug = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
            count = counts.get(slug, 0)
            found.add(slug + (f"-{count}" if count else ""))
            counts[slug] = count + 1
    return found


def main():
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
    ).decode().split("\0")
    docs = sorted({ROOT / name for name in paths if name.endswith(".md")})
    docs = [path for path in docs if path.is_file()]
    errors = []
    links = 0
    commands = set()
    for path in docs:
        original = path.read_text(encoding="utf-8")
        text, unclosed = markdown_text(original)
        if unclosed:
            errors.append(f"{path.relative_to(ROOT)}: unbalanced code fence")
        for match in re.finditer(r"\[[^\]]*\]\(([^)]+)\)", text):
            target = match.group(1).split(' "')[0].strip("<>")
            if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("//"):
                continue
            links += 1
            file, _, anchor = unquote(target).partition("#")
            dest = (path.parent / file).resolve() if file else path
            line = text[:match.start()].count("\n") + 1
            location = f"{path.relative_to(ROOT)}:{line}"
            if not dest.exists():
                errors.append(f"{location}: missing {target}")
            elif anchor and dest.suffix == ".md":
                if anchor not in anchors(dest.read_text(encoding="utf-8")):
                    errors.append(f"{location}: missing anchor {target}")
        commands.update(re.findall(
            r"(?:python(?:3)? manage\.py|scripts/production manage|just manage) ([a-z_]+)",
            original,
        ))
    builtins = {"test", "migrate", "changepassword", "makemigrations", "check"}
    for command in sorted(commands - builtins):
        if not list((ROOT / "ptr_django").glob(f"*/management/commands/{command}.py")):
            errors.append(f"Missing management command: {command}")
    print(json.dumps({
        "markdown_files": len(docs),
        "local_links_checked": links,
        "management_commands_checked": sorted(commands),
        "errors": errors,
    }, ensure_ascii=False, indent=2))
    return bool(errors)


if __name__ == "__main__":
    raise SystemExit(main())
