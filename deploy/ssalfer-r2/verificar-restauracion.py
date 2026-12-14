#!/usr/bin/python3 -I
import json
from pathlib import Path
import re
import runpy
import secrets
import subprocess
import sys
import time


directory = Path(__file__).resolve().parent
support = runpy.run_path(str(directory / 'ssalfer-respaldo.py'))
support['check_host']()
require = support['require']
backup = Path(sys.argv[1])
require(backup.parent == support['DEST'] and backup.resolve() == backup and
        support['STAMP_RE'].fullmatch(backup.name), 'Ruta de respaldo fuera del alcance')
subprocess.run(['/usr/bin/sha256sum', '--check', '--strict', '--status', 'SHA256SUMS'], cwd=backup, check=True)
details = json.loads((backup / 'captura.json').read_bytes())
require(details['format'] == 'ssalfer-035-local-v1' and details['name'] == backup.name, 'Formato inesperado')
require(details.get('scope', 'legacy') in ('legacy', 'data') and
        details['databases'] == list(support['DATABASES']), 'Alcance o bases inesperadas')
digest = support['sha_file'](backup / 'OCI-SHA256SUMS')
approved = support['approved_hashes'](digest)
require(details.get('oci_manifest_sha256', digest) == digest and
        support['sha_file'](backup / 'identidades-oci.json') == approved['manifests/identidades-oci.json'],
        'Manifiestos OCI inesperados')
if 'observed' in details:
    support['verify_files']({name: backup / name for name in details['config_origins']}, digest, approved)
with (backup / 'uploads.tar').open('rb') as src:
    uploads = support['files_in_tar'](src)
db_image = json.loads((backup / 'identidades-oci.json').read_bytes())['db']['identity']
docker = support['docker']
owner = 'ssalfer_validacion_035'
tag = 'ssalfer-verificacion-035-' + secrets.token_hex(6)
container = None


def local_pg(database):
    return ('exec', '-i', '-u', 'postgres', container, 'psql', '-XAtq', '-w', '-h', '/var/run/postgresql',
            '-U', owner, '-d', database, '-v', 'ON_ERROR_STOP=1')


def sql(database, query):
    return docker(*local_pg(database), '-c', query)


try:
    container = docker('run', '-d', '--rm', '--pull=never', '--network=none', '--cpus=1', '--memory=1200m',
                       '--pids-limit=100', '--security-opt=no-new-privileges:true', '--name', tag,
                       '--tmpfs', '/var/lib/postgresql/data:rw,exec,mode=0700,size=768m',
                       '--tmpfs', '/restaurados:rw,noexec,mode=0700,size=128m',
                       '-e', f'POSTGRES_USER={owner}', '-e', f'POSTGRES_DB={owner}',
                       '-e', f'POSTGRES_PASSWORD={secrets.token_urlsafe(24)}', db_image,
                       'postgres', '-c', "listen_addresses=", '-c', 'shared_buffers=32MB',
                       '-c', 'maintenance_work_mem=32MB', timeout=45).decode().strip()
    require(re.fullmatch(r'[0-9a-f]{64}', container), 'ID de restauración inesperado')
    c, = support['inspect'](container)
    require(c['Name'] == '/' + tag and c['Image'] == db_image and c['HostConfig']['NetworkMode'] == 'none'
            and not c['HostConfig']['PortBindings'] and set(c['HostConfig']['Tmpfs']) == {'/var/lib/postgresql/data','/restaurados'}
            and all(m['Type'] == 'tmpfs' for m in c['Mounts']), 'Restauración fuera del aislamiento requerido')
    for _ in range(90):
        try:
            sql(owner, 'SELECT 1')
            if support['inspect'](container)[0]['State']['Status'] == 'running':
                # During image initialization the temporary postmaster can answer too.
                pid = docker('exec', '-u', 'postgres', container, 'cat', '/var/lib/postgresql/data/postmaster.pid').splitlines()[0]
                if pid == b'1':
                    break
        except (RuntimeError, subprocess.TimeoutExpired):
            pass
        time.sleep(2)
    else:
        raise RuntimeError('El clúster aislado no inició')
    with (backup / 'globales.sql').open('rb') as src:
        docker(*local_pg(owner), stdin=src, timeout=90)
    sql(owner, 'DROP DATABASE postgres')
    for database in details['databases']:
        with (backup / f'{database}.dump').open('rb') as src:
            docker('exec', '-i', '-u', 'postgres', container, 'pg_restore', '--exit-on-error', '--create',
                   '-w', '-h', '/var/run/postgresql', '-U', owner, '-d', owner, stdin=src, timeout=260)
        print(f'Base restaurada en aislamiento: {database}', flush=True)
    with (backup / 'uploads.tar').open('rb') as src:
        docker('exec', '-i', '-u', '0', container, 'tar', '-C', '/restaurados', '-xpf', '-', stdin=src, timeout=90)
    with subprocess.Popen(['/usr/bin/docker', 'exec', '-u', '0', container, 'tar', '-C', '/restaurados', '-cpf', '-', '.'],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        archived = support['files_in_tar'](p.stdout)
        while p.stdout.read(65536):
            pass
        require(p.wait(timeout=30) == 0 and archived == uploads, 'Diferencia en uploads restaurados')
    ledger = json.loads(sql(details['databases'][0], 'SELECT json_agg(json_build_array(version,nombre,checksum_sha256) ORDER BY version) FROM public.schema_migrations'))
    require(ledger == details['ledger'] and len(ledger) == 35, 'Ledger restaurado incorrecto')
    docs = json.loads(sql(details['databases'][0], "SELECT coalesce(json_agg(json_build_array(ruta_almacenamiento,tamano_bytes,btrim(hash_sha256))),'[]') FROM public.documento_version"))
    require(len(docs) == details['document_references'], 'Cantidad incorrecta de documentos restaurados')
    for path, size, digest in docs:
        item = archived.get(path, ())
        require(item and item[0] == 'file' and item[-2:] == (size, digest), 'Documento restaurado incorrecto')
    users = json.loads(sql(details['databases'][0], "SELECT json_build_object('cuentas',count(*),'con_hash',count(contrasena_hash)) FROM public.usuario"))
    print(json.dumps({'restauracion':'PASS','alcance':'datos','release':'sin acreditar','ledger':'035','checksums_ledger':len(ledger),'documentos':len(docs),
                      'archivos':sum(v[0]=='file' for v in archived.values()),'usuarios':users}, ensure_ascii=False), flush=True)
finally:
    if container and re.fullmatch(r'[0-9a-f]{64}', container):
        current = json.loads(subprocess.run(['/usr/bin/docker','inspect',container], capture_output=True, text=True).stdout or '[]')
        if current and current[0]['Name'] == '/' + tag:
            docker('stop', '--time', '12', container, timeout=25)
        for _ in range(15):
            probe = subprocess.run(['/usr/bin/docker','inspect',container], capture_output=True)
            if probe.returncode != 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('Persistió el contenedor temporal')
        print('Contenedor temporal retirado', flush=True)
