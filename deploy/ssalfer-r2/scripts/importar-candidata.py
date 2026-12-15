#!/usr/bin/env python3
"""Verify the SSALFER OCI bundle and optionally import it into the named local Engine."""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("db", "backend", "frontend", "tls")

def require(ok, message):
    if not ok:
        raise SystemExit(message)

def run(*args):
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    require(result.returncode == 0, f"Falló {args[0]} {' '.join(args[1:3])}: {result.stderr.strip()}")
    return result.stdout.strip()

def verify(expected):
    require(re.fullmatch(r"[0-9a-f]{64}", expected), "SHA-256 del manifiesto inválido")
    require(__debug__, "La verificación OCI requiere aserciones activas")
    sums = ROOT / "SHA256SUMS"
    require(hashlib.sha256(sums.read_bytes()).hexdigest() == expected, "SHA256SUMS difiere de la revisión aprobada")
    run("sha256sum", "--strict", "-c", "SHA256SUMS")
    spec = importlib.util.spec_from_file_location("oci", ROOT/"scripts/verificar-oci.py")
    oci = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(oci)
    manifest = json.loads((ROOT/"manifests/identidades-oci.json").read_text())
    require(set(manifest) == set(ROLES), "Conjunto de imágenes inesperado")
    for role in ROLES:
        row = manifest[role]
        archive = ROOT/"images"/f"{role}.tar"
        got = oci.inspect(archive)
        require(got == {k:v for k,v in row.items() if k not in ("tag", "deployment_revision", "source_tree", "revision", "layer_revision", "ledger_sha256", "legacy_config_hash")}, f"Identidad OCI inesperada para {role}")
        with tarfile.open(archive) as tar:
            legacy, = json.load(tar.extractfile("manifest.json"))
            top, = json.load(tar.extractfile("index.json"))["manifests"]
            repository = row["tag"] if "/" in row["tag"] else "library/" + row["tag"]
            require(legacy["RepoTags"] == [row["tag"]] and
                    top["annotations"]["io.containerd.image.name"] == "docker.io/" + repository,
                    f"Etiqueta de importación inesperada para {role}")
        print("PASS OCI", role, row["identity"], flush=True)
    return manifest

def load(args, manifest):
    require(args.socket and args.socket.is_absolute() and args.socket.is_socket() and args.engine_id,
            "Para cargar indique socket Unix local absoluto e ID autorizado")
    docker = ("docker","--host",f"unix://{args.socket}")
    def engine():
        require(run(*docker,"info","--format","{{.ID}}") == args.engine_id, "El ID de Engine cambió")
    def image_present(row):
        listed = run(*docker,"image","ls","--no-trunc","--format","{{.ID}}",row["tag"])
        if not listed:
            return False
        require(listed.splitlines() == [row["identity"]], f"Colisión de etiqueta {row['tag']}")
        ref = row["tag"] + "@" + row["identity"]
        for name in (row["tag"], ref):
            image, = json.loads(run(*docker,"image","inspect",name))
            require(image["Id"] == row["identity"] and image["Os"] + "/" + image["Architecture"] == row["platform"]
                    and image["RootFS"]["Layers"] == row["diff_ids"], f"Imagen efectiva inesperada {name}")
        return True
    lock = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        engine()
        store = json.loads(run(*docker,"info","--format","{{json .DriverStatus}}"))
        require(["driver-type","io.containerd.snapshotter.v1"] in store, "Se requiere el almacén containerd")
        for row in manifest.values():
            image_present(row)
        for role in ROLES:
            engine()
            row = manifest[role]
            if not image_present(row):
                run(*docker,"image","load","--input",str(ROOT/"images"/f"{role}.tar"))
            require(image_present(row), f"Falta imagen al terminar la carga de {role}")
            print("PASS ENGINE", role, row["identity"], flush=True)
    finally:
        os.close(lock)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sha256sums-sha256", required=True)
    p.add_argument("--load", action="store_true")
    p.add_argument("--socket",type=Path)
    p.add_argument("--engine-id")
    args = p.parse_args()
    manifest = verify(args.sha256sums_sha256)
    if args.load:
        load(args, manifest)

if __name__ == "__main__":
    main()
