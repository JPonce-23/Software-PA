"""Return success only for a verified, frontend-only PR merge diff."""

import re
import subprocess
import sys


NAME = rb"[A-Za-z0-9_-]+"
HTML = re.compile(rb"frontend-ssalfer/(?:Index|dashboard|pages/" + NAME + rb")\.html")
FRONTEND = (
    HTML,
    re.compile(rb"frontend-ssalfer/js/(?:api/|utils/)?" + NAME + rb"\.js"),
    re.compile(rb"frontend-ssalfer/styles/" + NAME + rb"\.css"),
    re.compile(rb"tests/frontend-ssalfer/(?:helpers/)?" + NAME + rb"\.cjs"),
)
INVENTORY = b"docs/security/ss08/inventario-recursos.json"
CONFIG = {b"frontend-ssalfer/js/config.js", b"frontend-ssalfer/js/env.js"}
SUPPLY_NAMES = re.compile(rb"pa5|supply|exceljs|sheetjs", re.IGNORECASE)
TEXT_CHANGE = re.compile(rb":(?:000000|100644) (?:000000|100644) [0-9a-f]+ [0-9a-f]+ [AMD]")


def frontend_only(diff):
    fields = diff.split(b"\0")
    if len(fields) < 3 or len(fields) % 2 == 0 or fields[-1]:
        return False

    paths = set()
    for change, path in zip(fields[0:-1:2], fields[1:-1:2]):
        if not TEXT_CHANGE.fullmatch(change):
            return False
        if path != INVENTORY and (
            path in CONFIG or SUPPLY_NAMES.search(path)
            or not any(pattern.fullmatch(path) for pattern in FRONTEND)
        ):
            return False
        paths.add(path)

    return INVENTORY not in paths or any(HTML.fullmatch(path) for path in paths)


def frontend_only_pr(base, head):
    def git(*args):
        return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)

    try:
        # GitHub's PR checkout is a merge commit. Check both parents before using its diff.
        parents = git("show", "-s", "--format=%P", "HEAD").split()
        if parents != [base.encode("ascii"), head.encode("ascii")]:
            return False
        return frontend_only(git("diff", "--raw", "--no-renames", "-z", "HEAD^1", "HEAD", "--"))
    except (OSError, subprocess.CalledProcessError, UnicodeEncodeError):
        return False


if __name__ == "__main__":
    sys.exit(0 if len(sys.argv) == 3 and frontend_only_pr(*sys.argv[1:]) else 1)
