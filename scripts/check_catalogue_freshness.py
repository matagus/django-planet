#!/usr/bin/env python
"""Fail if a shipped gettext catalogue is missing translatable strings.

Regenerates each locale's ``.po`` with ``django-admin makemessages`` and compares
the set of msgids before and after: new or changed source strings that were never
extracted make the check fail. Metadata churn (POT-Creation-Date, line-number
references) is ignored on purpose, so the check is deterministic.

Run from the repository root inside an environment with Django installed::

    python scripts/check_catalogue_freshness.py

Requires gettext (xgettext/msgmerge) on PATH. Restores the original ``.po`` files
even when the check fails.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCALE_DIR = ROOT / "planet" / "locale"


def msgids(path):
    """Return the set of msgid strings in a .po file (excluding the header)."""
    ids = set()
    for match in re.finditer(r'^msgid ((?:"(?:[^"\\]|\\.)*"\s*)+)', path.read_text(encoding="utf-8"), re.MULTILINE):
        parts = re.findall(r'"((?:[^"\\]|\\.)*)"', match.group(1))
        msgid = "".join(parts).encode().decode("unicode_escape")
        if msgid:  # skip the header entry
            ids.add(msgid)
    return ids


def main():
    po_files = sorted(LOCALE_DIR.rglob("*.po"))
    if not po_files:
        print("No catalogues found under planet/locale/", file=sys.stderr)
        return 1

    originals = {po: po.read_bytes() for po in po_files}
    before = {po: msgids(po) for po in po_files}
    problems = []
    try:
        for po in po_files:
            locale = po.relative_to(LOCALE_DIR).parts[0]
            # cwd is planet/ so makemessages finds locale/; the repo root must stay
            # importable for --settings=tests.settings when run outside hatch envs.
            env = dict(os.environ)
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH", "")]))
            result = subprocess.run(
                ["django-admin", "makemessages", "-l", locale, "--settings=tests.settings"],
                cwd=ROOT / "planet",
                env=env,
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                print(result.stderr, file=sys.stderr)
                return 1
            added = msgids(po) - before[po]
            removed = before[po] - msgids(po)
            problems += [f"{po}: missing translation for new string {s!r}" for s in sorted(added)]
            problems += [f"{po}: obsolete string no longer in sources {s!r}" for s in sorted(removed)]
    finally:
        for po, content in originals.items():
            po.write_bytes(content)

    if problems:
        print("\n".join(problems), file=sys.stderr)
        print(
            f"\n{len(problems)} problem(s). Run 'cd planet/ && django-admin makemessages -l <locale> "
            "--settings=tests.settings', translate, compilemessages, and commit.",
            file=sys.stderr,
        )
        return 1
    print(f"OK: {len(po_files)} catalogue(s) cover all translatable strings.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
