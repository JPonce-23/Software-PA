#!/usr/bin/env python3
"""Comprueba SHA-256, metadatos y Diff IDs de un TAR de imagen OCI."""
import gzip
import hashlib
import json
import re
import tarfile
from pathlib import Path

def sha(f):
    return hashlib.file_digest(f, "sha256").hexdigest()

def inspect(path):
    with path.open("rb") as f:
        archive_digest = sha(f)
    with tarfile.open(path) as tar:
        def read(desc, metadata=False):
            expected = desc["digest"]
            assert re.fullmatch(r"sha256:[a-f0-9]{64}", expected)
            entry = tar.getmember("blobs/sha256/" + expected[7:])
            assert entry.isfile() and entry.size == desc["size"]
            with tar.extractfile(entry) as data:
                assert sha(data) == expected[7:]
            return json.load(tar.extractfile(entry)) if metadata else entry

        top, = json.load(tar.extractfile("index.json"))["manifests"]
        root = read(top, True)
        if "manifests" in root:
            plat, = [d for d in root["manifests"] if d.get("platform") == {"os": "linux", "architecture": "amd64"}]
            others = [d for d in root["manifests"] if d != plat]
        else:
            plat, others = top, []
        manifest = read(plat, True)
        config = read(manifest["config"], True)
        assert (config["os"], config["architecture"]) == ("linux", "amd64")
        diffids = config["rootfs"]["diff_ids"]
        for layer, diffid in zip(manifest["layers"], diffids, strict=True):
            entry = read(layer)
            with tar.extractfile(entry) as stream:
                if layer["mediaType"].endswith(("+gzip", ".gzip")):
                    with gzip.GzipFile(fileobj=stream) as data:
                        assert "sha256:" + sha(data) == diffid
                else:
                    assert layer["mediaType"].endswith(".tar")
                    assert "sha256:" + sha(stream) == diffid
        attestations = []
        for attestation in others:
            data = read(attestation, True)
            read(data["config"])
            for layer in data["layers"]:
                read(layer)
            attestations.append(attestation["digest"])
        cfg = config["config"]
        for value in cfg.get("Env", []):
            key, _, payload = value.partition("=")
            assert not (
                re.search(r"PASSWORD|SECRET_KEY|TOKEN|PRIVATE_KEY", key, re.I) and payload
            ), key
        return {
            "identity": top["digest"], "manifest": plat["digest"], "config": manifest["config"]["digest"],
            "archive_sha256": archive_digest, "diff_ids": diffids, "layers": manifest["layers"],
            "attestations": attestations, "platform": "linux/amd64", "runtime_user": cfg.get("User"),
        }

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.archive), indent=2))
