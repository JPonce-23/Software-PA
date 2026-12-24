"""Smoke checks executed on stdin inside each built image, without a database."""
from importlib.metadata import distributions
from pathlib import Path
import os
import sys

from packaging.utils import canonicalize_name


def pins(path):
    lines = Path(path).read_text().splitlines()
    return {canonicalize_name(name): version for name, version in
            (line.strip().split("==") for line in lines if line.strip() and not line.startswith("#"))}


mode = sys.argv[1]
assert mode in ("runtime", "test")
assert os.getuid() != 0
runtime = pins("requirements.txt")
tests = pins("requirements-test.txt")
assert runtime and tests and runtime.keys().isdisjoint(tests)
installed = {canonicalize_name(d.name): d.version for d in distributions()}
expected = runtime if mode == "runtime" else runtime | tests
assert expected.items() <= installed.items(), expected.items() - installed.items()
if mode == "runtime":
    assert installed.keys().isdisjoint(tests), installed.keys() & tests.keys()
    from app.main import app
    from io import BytesIO
    from pypdf import PdfWriter
    from app.services.document_validation import validate_document

    assert app.url_path_for("health") == "/health"
    pdf = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(pdf)
    assert validate_document(pdf.getvalue(), ".pdf", None, max_file_bytes=1024**2) == "application/pdf"
else:
    import pytest
    import httpx2
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    with TestClient(FastAPI()) as client:
        assert client.get("/openapi.json").status_code == 200

print(f"{mode}: {len(expected)} verified dependencies")
