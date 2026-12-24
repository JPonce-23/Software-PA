"""Check public PyPI pins using OSV's batch API. Never send repository contents."""
import json
from pathlib import Path
import sys
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/security/ss09"))
from verificar_cadena import python_inventory, read_bytes


def check(packages, response):
    results = response["results"]
    if not packages or not isinstance(results, list) or len(results) != len(packages):
        raise ValueError("Incomplete OSV response")
    failed = False
    for (name, version), result in zip(packages, results):
        if not isinstance(result, dict) or set(result) - {"vulns"}:
            raise ValueError("Invalid or paginated OSV response")
        findings = result.get("vulns", [])
        if not isinstance(findings, list):
            raise ValueError("Invalid OSV findings")
        for finding in findings:
            advisory = finding["id"]
            if not isinstance(advisory, str) or not advisory:
                raise ValueError("Missing OSV advisory ID")
            # No ImageMath arithmetic in our validator. Reassess on any version change.
            known = (name, version, advisory) == ("pillow", "13.0.0", "GHSA-rr9w-vmjp-9cg9")
            level = "warning" if known else "error"
            print(f"::{level}::{name}=={version} https://osv.dev/vulnerability/{advisory}")
            failed |= not known
    print(f"OSV checked {len(packages)} pinned distributions")
    return failed


def main():
    files = ("backend/requirements.txt", "backend/requirements-test.txt")
    rows = python_inventory("\n".join(read_bytes(ROOT, f).decode() for f in files))
    packages = [(row["name"], row["declared_version"]) for row in rows]
    queries = [{"package": {"ecosystem": "PyPI", "name": n}, "version": v} for n, v in packages]
    request = Request("https://api.osv.dev/v1/querybatch", json.dumps({"queries": queries}).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=30) as response:
        return check(packages, json.load(response))


if __name__ == "__main__":
    sys.exit(main())
