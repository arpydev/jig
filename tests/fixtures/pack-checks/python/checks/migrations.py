"""Does every migration have a number, and does any of them drop something?"""
import re
import sys
from pathlib import Path

from pack_check import answer, failed, needs_developer, passed


def count(files, one, many):
    return f"{len(files)} migration {one}" if len(files) == 1 else f"{len(files)} migrations {many}"


def check(request):
    files = sorted(Path("migrations").glob("*.sql"))
    unnumbered = [f.name for f in files if not re.match(r"\d+_", f.name)]
    if unnumbered:
        return failed(count(unnumbered, "has no number", "have no number"), *unnumbered)
    drops = [f.name for f in files if re.search(r"\bdrop\b", f.read_text(encoding="utf-8"), re.IGNORECASE)]
    if drops:
        return needs_developer(count(drops, "drops something", "drop something"), *drops)
    return passed(f"{len(files)} migration{'' if len(files) == 1 else 's'}, none drops anything")


if __name__ == "__main__":
    sys.exit(answer(check))
