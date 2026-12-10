"""Return success only when the verified PR diff does not affect PA5 supply."""

import subprocess
import sys


SUPPLY_INPUTS = (
    ".github/workflows/pa5-verify.yml",
    ".github/workflows/publish-pa5-ghcr.yml",
    "backend/native/postgis",
    "deploy/ci",
    "publisher/pa5",
    "docs/security/ss09/native-pa5.json",
    "tests/security/test_pa5_ci_supply.py",
    "tests/security/test_pa5_native_local.py",
    "tests/qa/gdal36_pa5_contract.py",
    ":(exclude,glob,icase)**/*.md",
)
SHARED_COMPOSE = (".env.example", "compose.yaml", ":(glob)docker-compose*.yml")
PA5_SELECTOR = (
    r"^[[:space:]]*(PA5_GHCR_IMAGE[[:space:]]*="
    r"|[^[:space:]#].*(software-pa-libgdal36-candidate|software-pa-native-postgis|PA5_GHCR_IMAGE))"
)
LEGACY_DB_POLICY = r"^[[:space:]]*(platform|pull_policy)[[:space:]]*:"


def unrelated_pr(base, head):
    def git(*args):
        return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)

    def changed(paths, *options):
        return git(
            "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only",
            "-z", *options, "HEAD^1", "HEAD", "--", *paths,
        )

    try:
        # Check both parents of GitHub's PR merge commit before classifying its diff.
        parents = git("show", "-s", "--format=%P", "HEAD").split()
        if parents != [base.encode("ascii"), head.encode("ascii")]:
            return False
        return not (
            changed(SUPPLY_INPUTS)
            or changed(SHARED_COMPOSE, "-G", PA5_SELECTOR)
            or changed(("docker-compose.yml",), "-G", LEGACY_DB_POLICY)
        )
    except (OSError, subprocess.CalledProcessError, UnicodeEncodeError):
        return False


if __name__ == "__main__":
    sys.exit(0 if len(sys.argv) == 3 and unrelated_pr(*sys.argv[1:]) else 1)
