#!/usr/bin/env python
"""Fail if any shipped gettext catalogue has empty or fuzzy entries.

Run from the repository root: ``python scripts/check_catalogues.py``.
Only the Python standard library is required.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def unquote(lines):
    """Join and unescape the quoted strings of a po file entry line block."""
    text = "".join(re.search(r'"(.*)"', line).group(1) for line in lines if '"' in line)
    return text.encode().decode("unicode_escape")


def check_po(path):
    """Return a list of problems (empty or fuzzy translations) in a .po file."""
    problems = []
    blocks = re.split(r"\n\s*\n", path.read_text(encoding="utf-8"))
    for block in blocks:
        lines = block.splitlines()
        msgid_lines, msgstr_lines = [], []
        target = None
        fuzzy = any(line.startswith("#,") and "fuzzy" in line for line in lines)
        for line in lines:
            if line.startswith("msgid "):
                target = msgid_lines
            elif line.startswith("msgstr"):
                target = msgstr_lines
            elif line.startswith("#") or not line.strip():
                target = None
            if target is not None and '"' in line:
                target.append(line)
        msgid = unquote(msgid_lines)
        if not msgid:  # header entry
            continue
        msgstr = unquote(msgstr_lines)
        if fuzzy:
            problems.append(f"{path}: fuzzy entry {msgid!r}")
        if not msgstr:
            problems.append(f"{path}: untranslated entry {msgid!r}")
    return problems


def main():
    po_files = sorted((ROOT / "planet" / "locale").rglob("*.po"))
    if not po_files:
        print("No catalogues found under planet/locale/", file=sys.stderr)
        return 1
    problems = [problem for po in po_files for problem in check_po(po)]
    if problems:
        print("\n".join(problems), file=sys.stderr)
        print(f"\n{len(problems)} problem(s) in {len(po_files)} catalogue(s).", file=sys.stderr)
        return 1
    print(f"OK: {len(po_files)} catalogue(s) fully translated, no fuzzy entries.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
