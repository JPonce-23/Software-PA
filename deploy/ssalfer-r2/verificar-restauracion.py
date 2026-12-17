#!/usr/bin/python3 -I
import json
from pathlib import Path
import re
import runpy
import secrets
import subprocess
import argparse
import time


directory = Path(__file__).resolve().parent
support = runpy.run_path(str(directory / 'ssalfer-respaldo.py'))
support['check_host']()
require = support['require']
parser = argparse.ArgumentParser()
parser.add_argument('backup', type=Path)
mode = parser.add_mutually_exclusive_group()
mode.add_argument('--ensayo37', action='store_true', help='Migración en memoria')
mode.add_argument('--preparar37', metavar='PREFIJO', help='Crear dos volúmenes nuevos, sin activar')
args = parser.parse_args()
backup = args.backup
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
    names = set(details['config_origins'])
    required = set(support['CONFIG_FILES']).difference(support['LEGACY_COMPOSE'])
    required.update((support['CONSOLIDATED'], 'OCI-SHA256SUMS', 'identidades-oci.json'))
    require(names in (required, required.union(support['LEGACY_COMPOSE'])), 'Inventario inesperado')
    support['verify_files']({name: backup / name for name in names}, digest, approved)
with (backup / 'uploads.tar').open('rb') as src:
    uploads = support['files_in_tar'](src)
db_image = json.loads((backup / 'identidades-oci.json').read_bytes())['db']['identity']
docker = support['docker']
# Perfil comprobado de la release 035 Debian. El rol inicial posee también plpgsql.
owner = 'pa_app'
expected_extensions = {
    'postgres': {'plpgsql': '1.0'},
    'db_integracion_mq_qa': {'plpgsql': '1.0', 'btree_gist': '1.7', 'postgis': '3.6.4'},
    'db_pruebas_alfredo': {
        'plpgsql': '1.0', 'btree_gist': '1.7', 'postgis': '3.6.4',
        'fuzzystrmatch': '1.1', 'postgis_tiger_geocoder': '3.6.4', 'postgis_topology': '3.6.4',
    },
}
migrate = args.ensayo37 or args.preparar37 is not None
if migrate:
    require(db_image == 'sha256:d02cf5ff3c3c78232b8fba1cc62a6569918a78ea3b907f2731c511145b93fb09',
            'Solo se admite el origen R2 validado')
    db_image = support['DB37']
is37 = db_image == support['DB37']
if is37:
    del expected_extensions['db_pruebas_alfredo']['postgis_tiger_geocoder']
    for extensions in expected_extensions.values():
        for name in ('postgis', 'postgis_topology'):
            if name in extensions:
                extensions[name] = '3.7.0'
tag = 'ssalfer-verificacion-035-' + secrets.token_hex(6)
container = None


def local_pg(database):
    return ('exec', '-i', '-u', 'postgres', container, 'psql', '-XAtq', '-w', '-h', '/var/run/postgresql',
            '-U', owner, '-d', database, '-v', 'ON_ERROR_STOP=1')


def sql(database, query):
    return docker(*local_pg(database), '-c', query)


def verify_extensions(database):
    # Los casts carecen de propietario. Rechazar clases nuevas hasta verificar su semántica.
    result = json.loads(sql(database, '''
        SELECT json_agg(row_data) FROM (SELECT json_build_array(e.extname, e.extversion, pg_get_userbyid(e.extowner),
               count(d.objid), count(*) FILTER (WHERE CASE d.classid
                 WHEN 'pg_proc'::regclass THEN (SELECT proowner FROM pg_proc WHERE oid=d.objid)
                 WHEN 'pg_class'::regclass THEN (SELECT relowner FROM pg_class WHERE oid=d.objid)
                 WHEN 'pg_type'::regclass THEN (SELECT typowner FROM pg_type WHERE oid=d.objid)
                 WHEN 'pg_language'::regclass THEN (SELECT lanowner FROM pg_language WHERE oid=d.objid)
                 WHEN 'pg_operator'::regclass THEN (SELECT oprowner FROM pg_operator WHERE oid=d.objid)
                 WHEN 'pg_opclass'::regclass THEN (SELECT opcowner FROM pg_opclass WHERE oid=d.objid)
                 WHEN 'pg_opfamily'::regclass THEN (SELECT opfowner FROM pg_opfamily WHERE oid=d.objid)
                 WHEN 'pg_cast'::regclass THEN e.extowner
               END IS DISTINCT FROM e.extowner)) AS row_data
        FROM pg_extension e LEFT JOIN pg_depend d ON d.refclassid='pg_extension'::regclass
             AND d.refobjid=e.oid AND d.deptype='e'
        GROUP BY e.oid) AS members
    '''))
    require({name: version for name, version, *_ in result} == expected_extensions[database],
            f'Extensiones inesperadas en {database}')
    require(all(role == owner and members and not mismatches for _, _, role, members, mismatches in result),
            f'Propietarios inesperados en {database}')


def restore_options(database, dump):
    if not migrate or database == 'postgres':
        return []
    toc = subprocess.check_output(['/usr/bin/pg_restore', '-l', str(dump)]).splitlines(True)
    missing = [line for line in toc if b' ACL public FUNCTION st_memcollect(public.geometry) pa_app' in line]
    require(len(missing) == 1, 'ACL st_memcollect inesperada')
    tiger = [line for line in toc if b'tiger' in line.lower() and not line.startswith(b';')]
    if database == 'db_pruebas_alfredo':
        expected = {b'SCHEMA - tiger pa_app', b'SCHEMA - tiger_data pa_app',
                    b'EXTENSION - postgis_tiger_geocoder', b'COMMENT - EXTENSION postgis_tiger_geocoder'}
        expected.update(b'TABLE DATA tiger ' + name + b' pa_app'
                        for name in (b'geocode_settings', b'pagc_gaz', b'pagc_lex', b'pagc_rules'))
        require(len(tiger) == 8 and {line.split(None, 3)[3].strip() for line in tiger} == expected,
                'Inventario TIGER distinto al ensayado')
        data = subprocess.check_output(['/usr/bin/pg_restore', '-a', '-n', 'tiger', '-f', '-', str(dump)])
        blocks = re.findall(rb'^COPY .*?^\\\.\n', data, re.M | re.S)
        require(len(blocks) == 4 and all(len(b.splitlines()) == 2 for b in blocks),
                'TIGER tiene datos o un formato nuevo; revisar antes de migrar')
    else:
        require(not tiger, 'TIGER inesperado en la base activa')
    filtered = b''.join(row for row in toc if row not in missing + tiger)
    subprocess.run(['/usr/bin/docker', 'exec', '-i', '-u', 'postgres', container,
                    'sh', '-c', 'cat > /tmp/restore.list'], input=filtered, check=True, timeout=30)
    return ['-L', '/tmp/restore.list']


mounts = {'/var/lib/postgresql/data': 'pg', '/restaurados': 'uploads'}
prefix = args.preparar37
storage = ['--tmpfs', '/var/lib/postgresql/data:rw,exec,mode=0700,uid=999,gid=999,size=768m',
           '--tmpfs', '/restaurados:rw,noexec,mode=0700,size=128m']
if args.preparar37 is not None:
    require(re.fullmatch(r'ssalfer37-[0-9a-f]{16}', prefix), 'Prefijo inválido')
    existing = docker('volume', 'ls', '-q').decode().splitlines()
    require(all(prefix + '_' + suffix not in existing for suffix in mounts.values()),
            'Los volúmenes deben ser nuevos')
    storage = []
    print('Volúmenes candidatos (no usar sin PASS):', prefix, flush=True)
    for path, suffix in mounts.items():
        volume = prefix + '_' + suffix
        docker('volume', 'create', '--label', 'ssalfer.stage=' + tag, volume)
        meta, = json.loads(docker('volume', 'inspect', volume))
        require((meta['Labels'] or {}).get('ssalfer.stage') == tag and not meta['Options'],
                'No se puede usar un volumen preexistente')
        storage.extend(['--mount', f'type=volume,source={volume},target={path}'])
if is37:
    storage.extend(['--user', 'postgres'])


try:
    container = docker('run', '-d', '--rm', '--pull=never', '--network=none', '--cpus=1', '--memory=1200m',
                       '--pids-limit=100', '--security-opt=no-new-privileges:true', '--name', tag,
                       *storage,
                       '-e', f'POSTGRES_USER={owner}', '-e', f'POSTGRES_DB={owner}',
                       '-e', f'POSTGRES_PASSWORD={secrets.token_urlsafe(24)}', db_image,
                       'postgres', '-c', "listen_addresses=", '-c', 'shared_buffers=32MB',
                       '-c', 'maintenance_work_mem=32MB', timeout=45).decode().strip()
    require(re.fullmatch(r'[0-9a-f]{64}', container), 'ID de restauración inesperado')
    c, = support['inspect'](container)
    require(c['Name'] == '/' + tag and c['Image'] == db_image and c['HostConfig']['NetworkMode'] == 'none'
            and not c['HostConfig']['PortBindings'], 'Restauración fuera del aislamiento requerido')
    if args.preparar37 is not None:
        require(len(c['Mounts']) == 2 and all(m['Type'] == 'volume' and
                m['Name'] == prefix + '_' + mounts[m['Destination']] for m in c['Mounts']),
                'Volúmenes incorrectos')
    else:
        require(set(c['HostConfig']['Tmpfs']) == set(mounts)
                and all(m['Type'] == 'tmpfs' for m in c['Mounts']), 'Se requiere tmpfs')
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
    # pg_dumpall crea también el rol inicial. Conservar su ALTER ROLE y todas las ACL.
    globals_sql = (backup / 'globales.sql').read_bytes().splitlines(keepends=True)
    create_owner = b'CREATE ROLE pa_app;\n'
    require(globals_sql.count(create_owner) == 1, 'Declaración del rol inicial inesperada')
    globals_sql.remove(create_owner)
    subprocess.run(['/usr/bin/docker', *local_pg(owner)], input=b''.join(globals_sql),
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=90)
    if is37:
        require(not any(line.startswith(b'ALTER ROLE pa_app ') and b'PASSWORD ' in line
                        for line in globals_sql), 'Revisar cambio de credencial del propietario')
        sql(owner, 'ALTER ROLE pa_app PASSWORD NULL')
    sql(owner, 'DROP DATABASE postgres')
    for database in details['databases']:
        dump = backup / f'{database}.dump'
        options = restore_options(database, dump)
        with dump.open('rb') as src:
            docker('exec', '-i', '-u', 'postgres', container, 'pg_restore', '--exit-on-error', '--create', *options,
                   '-w', '-h', '/var/run/postgresql', '-U', owner, '-d', owner, stdin=src, timeout=260)
        verify_extensions(database)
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
    if is37:
        require(sql(details['databases'][0], """
            SELECT count(*)=2 AND NOT bool_or(has_function_privilege('pa_runtime',oid,'EXECUTE'))
              FROM pg_proc WHERE pronamespace='public'::regnamespace
               AND proname IN ('st_fromflatgeobuf','st_fromflatgeobuftotable')""").strip() == b't',
                'Revisar privilegios de FlatGeobuf')
        sql('postgres', 'DROP DATABASE pa_app')
    if args.preparar37 is not None:
        docker('exec', '-u', '0', container, 'chown', '10001:10001', '/restaurados')
        docker('exec', '-u', '0', container, 'chmod', '0700', '/restaurados')
        docker('exec', '-u', '10001:10001', container, 'test', '-w', '/restaurados')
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
