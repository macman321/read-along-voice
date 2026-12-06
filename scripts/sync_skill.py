#!/usr/bin/env python3
"""The agent skill is written once, in openclaw-skill/. `openclaw skills install git:macman321/read-along-voice`
needs SKILL.md at the repository root, so this keeps a copy there (and of the helpers it calls).

  python scripts/sync_skill.py           copy openclaw-skill/ to the root
  python scripts/sync_skill.py --check   change nothing; exit 1 if a copy is missing or different
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPIES = [
    ("openclaw-skill/SKILL.md", "SKILL.md"),
    ("openclaw-skill/scripts/read-aloud.sh", "scripts/read-aloud.sh"),
    ("openclaw-skill/scripts/read_aloud.py", "scripts/read_aloud.py"),
]


def drift(root: Path = ROOT) -> list[str]:
    """The copies that are missing or differ from their source."""
    return [to for source, to in COPIES if not (root / to).exists() or (root / to).read_bytes() != (root / source).read_bytes()]


def main(argv: list[str]) -> int:
    if "--check" in argv:
        stale = drift()
        if stale:
            print(f"Out of date: {', '.join(stale)}. Fix: edit the files in openclaw-skill/, then run: python scripts/sync_skill.py", file=sys.stderr)
            return 1
        print("The root copies of the skill match openclaw-skill/.")
        return 0
    for source, to in COPIES:
        shutil.copyfile(ROOT / source, ROOT / to)
        shutil.copymode(ROOT / source, ROOT / to)
    print(f"Copied {', '.join(to for _, to in COPIES)} from openclaw-skill/.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
