#!/usr/bin/python3 -I
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import stat
import subprocess
import tarfile
import tempfile
import time
from zoneinfo import ZoneInfo


ENGINE = '38a3bf79-1712-4ce7-a5d7-a23d15d6395a'
PROJECT = 'ssalfer-prod'
RELEASES = Path('/srv/ssalfer/releases')
INGRESS = Path('/etc/ssalfer/produccion')
DEST = Path('/var/backups/ssalfer')
CONTAINERS = {
    'backend': 'ssalfer-prod-backend',
    'db': 'ssalfer-prod-postgres',
    'frontend': 'ssalfer-prod-frontend',
    'tls': 'ssalfer-prod-proxy',
}
DB37 = 'sha256:c131f01fe8137c8a4c3a1fd850c473a3c98ea29263f0f558e4eeb921ad5cb619'
PG_VOLUME = 'ssalfer-ec379a6-restore-83yjglfl_pg'
UPLOADS_VOLUME = 'ssalfer-ec379a6-restore-83yjglfl_uploads'
DATABASES = ('db_integracion_mq_qa', 'db_pruebas_alfredo', 'postgres')
STAMP_RE = re.compile(r'035-[0-9]{8}T[0-9]{6}Z')
ZONE = ZoneInfo('America/Mexico_City')
PSQL_ENV = 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=8000'
PG = ('exec', '-u', 'postgres', '-e', PSQL_ENV, CONTAINERS['db'])
CONN = ('-w', '-h', '/var/run/postgresql', '-U', 'pa_app')
CONFIG_FILES = {
    'compose.nombres.yml': INGRESS / 'compose.nombres.yml',
    'compose.produccion.yml': RELEASES / 'ec379a6/paquete/compose/compose.produccion.yml',
    'compose.http-continuidad.yml': INGRESS / 'http-continuidad/compose.http-continuidad.yml',
    **{n: INGRESS / 'http-continuidad' / n for n in (
        'default.continuidad.conf.template', 'headers.conf', 'proxy.conf', 'ssalfer_http_temporal.py',
    )},
    **{n: INGRESS / n for n in ('escritura.yml', 'pg_hba.produccion.conf', 'parametros.env')},

}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(*argv, timeout=35, stdout=subprocess.PIPE, stdin=None):
    result = subprocess.run(argv, stdout=stdout, stdin=stdin, stderr=subprocess.DEVNULL, timeout=timeout)
    require(result.returncode == 0, f'Falló {" ".join(argv[:2])}, salida {result.returncode}')
    return result.stdout


def docker(*args, **kwargs):
    return run('/usr/bin/docker', *args, **kwargs)


def inspect(*names):
    return json.loads(docker('inspect', *names))


def select(sql, database='postgres'):
    return json.loads(docker(*PG, 'psql', '-XAtq', *CONN, '-d', database, '-v', 'ON_ERROR_STOP=1', '-c', sql))


def sha_file(path):
    with path.open('rb') as fd:
        return hashlib.file_digest(fd, 'sha256').hexdigest()


def stable_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def check_host():
    require(run('/usr/bin/hostname').strip() == b'patrenes', 'Servidor incorrecto')
    require(docker('info', '--format', '{{.ID}}').decode().strip() == ENGINE, 'Docker Engine incorrecto')


def cluster_state():
    return select("""SELECT json_build_object(
      'databases', (SELECT json_agg(datname ORDER BY datname) FROM pg_database WHERE datallowconn AND NOT datistemplate),
      'users', (SELECT coalesce(json_agg(json_build_array(usename,host(client_addr))), '[]')
                FROM pg_stat_activity WHERE pid<>pg_backend_pid() AND backend_type='client backend'),
      'unexpected_workers', (SELECT count(*) FROM pg_stat_activity WHERE backend_type NOT IN
         ('client backend','autovacuum launcher','autovacuum worker','background writer','checkpointer',
          'walwriter','logical replication launcher','archiver')),
      'prepared', (SELECT count(*) FROM pg_prepared_xacts),
      'slots', (SELECT count(*) FROM pg_replication_slots),
      'subscriptions', (SELECT count(*) FROM pg_subscription),
      'hba', current_setting('hba_file'), 'recovery', pg_is_in_recovery())""")


def check_cluster(expected_backend_ips):
    state = cluster_state()
    require(state['databases'] == list(DATABASES), 'Cambió el conjunto de bases que se debe respaldar')
    require(state['hba'] == '/etc/ssalfer-pg_hba.conf' and not state['recovery'], 'Cambió el clúster efectivo')
    require(not any(state[k] for k in ('unexpected_workers', 'prepared', 'slots', 'subscriptions')),
            'Hay escritores internos, replicación o transacciones preparadas')
    require(all(role == 'pa_runtime' and ip in expected_backend_ips for role, ip in state['users']),
            'Se detectó un consumidor PostgreSQL ajeno a la barrera')


def check_ledger(expected):
    ledger = select('SELECT json_agg(json_build_array(version,nombre,checksum_sha256) ORDER BY version) FROM public.schema_migrations', DATABASES[0])
    require(len(ledger) == 35 and hashlib.sha256(stable_json(ledger)).hexdigest() == expected,
            'El ledger activo difiere de la liberación 035')
    return ledger


LEGACY_COMPOSE = (
    'compose.produccion.yml', 'compose.http-continuidad.yml', 'escritura.yml', 'compose.nombres.yml',
)
CONSOLIDATED = 'compose.patrenes.yml'


APPROVED = INGRESS / 'aprobadas'


def approved_hashes(digest):
    require(re.fullmatch('[0-9a-f]{64}', digest), 'Identificador de release inválido')
    manifest = APPROVED / digest
    for path in (*APPROVED.parents, APPROVED, manifest):
        info = path.lstat()
        require(info.st_uid == 0 and not info.st_mode & 0o022 and not path.is_symlink(),
                'Custodia de release inválida')
    require(manifest.is_file(), 'Manifiesto no regular')
    content = manifest.read_bytes()
    require(hashlib.sha256(content).hexdigest() == digest, 'Manifiesto no aprobado')
    hashes = {}
    for line in content.decode().splitlines():
        checksum, name = line.split('  ', 1)
        require(re.fullmatch('[0-9a-f]{64}', checksum) and name not in hashes, 'Entrada de manifiesto inválida')
        hashes[name] = checksum
    return hashes


def verify_files(files, digest, hashes):
    for name, path in files.items():
        if name == 'parametros.env':
            continue  # La custodia de secretos es local.
        if name == 'OCI-SHA256SUMS':
            expected = digest
        elif name == 'identidades-oci.json':
            expected = hashes['manifests/identidades-oci.json']
        else:
            expected = hashes['compose/' + name]
        require(not path.is_symlink() and sha_file(path) == expected, f'Archivo no aprobado: {name}')


def release_files(rows, package):
    legacy = [str(CONFIG_FILES[name]) for name in LEGACY_COMPOSE]
    path = INGRESS / CONSOLIDATED
    files = {name: src for name, src in CONFIG_FILES.items() if name not in LEGACY_COMPOSE}
    files['OCI-SHA256SUMS'] = package / 'SHA256SUMS'
    files['identidades-oci.json'] = package / 'manifests/identidades-oci.json'
    files[CONSOLIDATED] = path
    for key, container in rows.items():
        labels = container['Config'].get('Labels') or {}
        paths = labels.get('com.docker.compose.project.config_files', '').split(',')
        if paths == [str(path)]:
            continue
        elif paths == legacy or (key == 'frontend' and paths[:len(legacy)] == legacy):
            files.update({name: CONFIG_FILES[name] for name in LEGACY_COMPOSE})
        else:
            require(key == 'frontend', 'Origen Compose inesperado')
    return files


def check(digest=None):
    check_host()
    if digest is None:
        pointer = INGRESS / 'release'
        require(pointer.is_symlink() and pointer.lstat().st_uid == 0, 'Selección de release no autorizada')
        selected = pointer.readlink()
        require(selected.parent == APPROVED, 'Selección de release inválida')
        digest = selected.name
    hashes = approved_hashes(digest)
    package = RELEASES / digest / 'paquete'
    rows = dict(zip(CONTAINERS, inspect(*CONTAINERS.values())))
    config = release_files(rows, package)
    verify_files(config, digest, hashes)
    raw = config['identidades-oci.json'].read_bytes()
    require(hashlib.sha256(raw).hexdigest() == hashes['manifests/identidades-oci.json'], 'Cambió OCI')
    identities = json.loads(raw)
    ledger_hash = identities['db']['ledger_sha256']
    pg_volume, uploads_volume = PG_VOLUME, UPLOADS_VOLUME
    if identities['db']['identity'] == DB37:
        prefix = identities['db'].get('volume_prefix', '')
        require(re.fullmatch(r'ssalfer37-[0-9a-f]{16}', prefix), 'Prefijo de volúmenes inválido')
        pg_volume, uploads_volume = prefix + '_pg', prefix + '_uploads'
        require(select("SELECT to_json(postgis_lib_version())", DATABASES[0]) == '3.7.0',
                'PostGIS activo incompatible con el manifiesto')
    command = ('compose', '-p', PROJECT, '--env-file', str(config['parametros.env']), '-f', str(config[CONSOLIDATED]))
    model = json.loads(docker(*command, 'config', '--format', 'json'))
    service_hashes = dict(line.split() for line in docker(*command, 'config', '--hash', '*').decode().splitlines())
    observed = {}
    compose = [str(CONFIG_FILES[name]) for name in LEGACY_COMPOSE]
    for key, c in rows.items():
        files = (c['Config'].get('Labels') or {}).get('com.docker.compose.project.config_files', '').split(',')
        healthy = c['State'].get('Health', {}).get('Status') == 'healthy' and c['State']['Status'] == 'running'
        service = {'frontend': 'frontend_ssalfer', 'tls': 'tls_proxy'}.get(key, key)
        approved = identities[key]['identity']
        require(model['services'][service]['image'].endswith('@' + approved),
                f'Compose y OCI incompatibles: {key}')
        actual_hash = c['Config']['Labels'].get('com.docker.compose.config-hash')
        matches_config = actual_hash == service_hashes[service]
        observed[key] = {'image': c['Image'], 'compose': files, 'healthy': healthy, 'config_hash': actual_hash}
        if key == 'frontend':
            host = c['HostConfig']
            require(not c['Mounts'] and not host['Privileged'] and not host.get('Devices')
                    and not host.get('VolumesFrom') and not host.get('CapAdd')
                    and host['NetworkMode'] == 'ssalfer-prod-internal'
                    and not host.get('PidMode') and not host.get('PortBindings'),
                    'Frontend fuera del aislamiento previsto')
            transition = compose + [str(CONFIG_FILES['compose.produccion.yml'].with_name('compose.ficha-trenes.yml')),
                                    str(INGRESS / 'compose.rutas.yml')]
            expected_paths = files == [str(config[CONSOLIDATED])] and matches_config
            if files == transition:
                # La etiqueta antigua usa la imagen sin digest. Validar la excepción aprobada.
                expected_paths = all(Path(f).is_file() and not Path(f).is_symlink()
                                     and sha_file(Path(f)) == hashes.get('compose/' + Path(f).name)
                                     for f in files[-2:]) and actual_hash == identities[key].get('legacy_config_hash')
            observed[key]['matches'] = healthy and c['Image'] == approved and expected_paths
            if not observed[key]['matches']:
                print('ADVERTENCIA: respaldo de datos sin acreditar el frontend activo', flush=True)
            continue
        require(c['Image'] == approved and healthy and matches_config,
                f'Identidad o estado inesperado de {key}')
    db, api = rows['db'], rows['backend']
    require(not db['HostConfig']['PortBindings'] and not db['HostConfig']['Privileged'], 'PostgreSQL fuera del aislamiento previsto')
    require(any(m.get('Name') == pg_volume and m['Destination'] == '/var/lib/postgresql/data' and m['RW']
                for m in db['Mounts']), 'Volumen PostgreSQL incorrecto')
    mounts = [m for m in api['Mounts'] if m['Destination'] == '/app/uploads']
    require(len(mounts) == 1 and mounts[0].get('Name') == uploads_volume and mounts[0]['RW'], 'Volumen uploads incorrecto')
    mount = mounts[0]
    source = Path(mount['Source'])
    require(source == Path('/var/lib/docker/volumes') / uploads_volume / '_data', 'Ruta de uploads inesperada')
    for c in inspect(*docker('ps', '-q').decode().split()):
        if c['Id'] == api['Id']:
            continue
        for other in c['Mounts']:
            p = Path(other['Source'])
            require(not other['RW'] or not (p.is_relative_to(source) or source.is_relative_to(p)),
                    'Otro contenedor puede escribir en uploads')
    ips = {n['IPAddress'] for n in api['NetworkSettings']['Networks'].values() if n['IPAddress']}
    require(ips, 'El backend carece de IP interna')
    check_cluster(ips)
    check_ledger(ledger_hash)
    documents_ready()
    require(all(p.is_file() for p in config.values()), 'Falta configuración para recuperación')
    return api['Id'], observed, config, digest, hashes, ledger_hash


def durable_write(path, data):
    with path.open('xb') as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def archive(path, *argv, timeout=300):
    with path.open('xb') as out:
        run(*argv, stdout=out, timeout=timeout)
        out.flush()
        os.fsync(out.fileno())
    require(path.stat().st_size > 0, 'Se generó un archivo vacío de respaldo')


def documents_ready():
    pending = select("""SELECT to_json((SELECT count(*) FROM public.documento_operacion WHERE estado NOT IN ('confirmada','rechazada')) +
        (SELECT count(*) FROM public.documento_recuperacion WHERE estado='pendiente'))""", DATABASES[0])
    require(pending == 0, 'Hay operaciones documentales sin finalizar')
    return select("""SELECT coalesce(json_agg(json_build_array(ruta_almacenamiento,tamano_bytes,btrim(hash_sha256))),'[]')
        FROM public.documento_version""", DATABASES[0])


def write_counters():
    return select("""SELECT json_agg(json_build_array(datname,tup_inserted,tup_updated,tup_deleted,stats_reset) ORDER BY datname)
      FROM pg_stat_database WHERE datname IN ('db_integracion_mq_qa','db_pruebas_alfredo','postgres')""")


def files_in_tar(stream):
    result = {}
    with tarfile.open(fileobj=stream, mode='r|*') as bundle:
        for item in bundle:
            rel = PurePosixPath(item.name)
            key = rel.as_posix()
            if key == '.' and item.isdir():
                continue
            require(not rel.is_absolute() and '..' not in rel.parts and key not in result,
                    'Entrada inesperada en el archivo de uploads')
            meta = (item.mode, item.uid, item.gid)
            if item.isdir():
                result[key] = ('dir', *meta)
            else:
                require(item.isfile(), 'El archivo de uploads no es un archivo regular')
                with bundle.extractfile(item) as fd:
                    result[key] = ('file', *meta, item.size, hashlib.file_digest(fd, 'sha256').hexdigest())
    return result


def process_identity(pid):
    try:
        return Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19]
    except FileNotFoundError:
        return None


def watch():
    marker = DEST / '.backend-detenido'
    while marker.is_file():
        try:
            state = json.loads(marker.read_bytes())
        except FileNotFoundError:
            return
        if process_identity(state['owner']) != state['process_identity']:
            with (DEST / '.captura.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                recover()
            return
        time.sleep(2)


def recover():
    marker = DEST / '.backend-detenido'
    if not marker.is_file():
        return
    check_host()
    state = json.loads(marker.read_bytes())
    current, = inspect(CONTAINERS['backend'])
    require(current['Id'] == state['id'], 'Cambió el ID del backend; se requiere intervención')
    if current['State']['Running']:
        time.sleep(max(0, min(70, state['stop_deadline'] - time.time())))
        current, = inspect(CONTAINERS['backend'])
        require(current['Id'] == state['id'], 'Cambió el ID del backend al reanudar')
    if not current['State']['Running']:
        docker('start', current['Id'], timeout=75)
    for _ in range(45):
        if all(c['State'].get('Health', {}).get('Status') == 'healthy' for c in inspect(*(v for k, v in CONTAINERS.items() if k != 'frontend'))):
            marker.unlink()
            return
        time.sleep(2)
    raise RuntimeError('El backend se reanudó pero aún falta restablecer la salud del proyecto')


def retention_keep(stamps, now):
    keep = set()
    days = set()
    weeks = set()
    current_week = now.date() - dt.timedelta(days=now.weekday())
    for name in sorted(stamps, reverse=True):
        day = dt.datetime.strptime(name, '035-%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc).astimezone(ZONE).date()
        age = (now.date() - day).days
        week = (current_week - (day - dt.timedelta(days=day.weekday()))).days // 7
        if age < 0:
            keep.add(name)
        elif age < 7 and day not in days:
            keep.add(name)
            days.add(day)
        elif age >= 7 and 1 <= week <= 4 and week not in weeks:
            keep.add(name)
            weeks.add(week)
    return keep


def prune_backups(now):
    validated = {}
    legacy = set()
    expected = {*CONFIG_FILES, 'OCI-SHA256SUMS', 'identidades-oci.json', 'globales.sql', 'uploads.tar', 'captura.json',
                *(f'{name}.dump' for name in DATABASES)}
    mixed = expected | {CONSOLIDATED}
    layouts = (expected, expected - {'compose.nombres.yml'}, mixed, mixed.difference(LEGACY_COMPOSE))
    for directory in DEST.iterdir():
        if not STAMP_RE.fullmatch(directory.name) or directory.is_symlink() or not directory.is_dir():
            continue
        files = directory / 'SHA256SUMS'
        metadata = directory / 'captura.json'
        if not files.is_file() or not metadata.is_file() or files.is_symlink() or metadata.is_symlink():
            continue
        try:
            item = json.loads(metadata.read_bytes())
            entries = [line.split('  ', 1) for line in files.read_text().splitlines()]
        except (OSError, ValueError):
            continue
        if item.get('format') != 'ssalfer-035-local-v1' or item.get('name') != directory.name:
            continue
        if any(len(pair) != 2 or not re.fullmatch(r'[0-9a-f]{64}', pair[0]) for pair in entries):
            continue
        members = {name for _, name in entries}
        if len(entries) != len(members) or members not in layouts:
            continue
        if {p.name for p in directory.iterdir()} != members | {'SHA256SUMS'}:
            continue
        if any(p.is_symlink() or not p.is_file() for p in directory.iterdir()):
            continue
        verified = subprocess.run(['/usr/bin/sha256sum', '--check', '--strict', '--status', 'SHA256SUMS'],
                                  cwd=directory, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if verified.returncode == 0:
            validated[directory.name] = directory
            if 'scope' not in item:
                legacy.add(directory.name)
    keep = retention_keep(validated, now)
    if legacy:
        keep.add(max(legacy))
    for name in sorted(set(validated) - keep):
        shutil.rmtree(validated[name])
        print(f'Retención aplicada a {name}', flush=True)


def capture(prune=True):
    require(DEST.is_dir() and DEST.resolve() == DEST, 'Se requiere el directorio de respaldo administrado')
    s = DEST.stat()
    require(s.st_uid == os.geteuid() and stat.S_IMODE(s.st_mode) == 0o700, 'Permisos de respaldo incorrectos')
    with (DEST / '.captura.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        marker = DEST / '.backend-detenido'
        require(not marker.exists(), 'Existe una reanudación pendiente')
        api, observed, config, digest, hashes, ledger_hash = check()
        now = dt.datetime.now(dt.timezone.utc)
        tag = now.strftime('035-%Y%m%dT%H%M%SZ')
        with tempfile.TemporaryDirectory(prefix='.captura-', dir=DEST) as tmp:
            stage = Path(tmp) / tag
            stage.mkdir()
            durable_write(marker, stable_json({'id': api, 'stop_deadline': time.time() + 70,
                                               'owner': os.getpid(), 'process_identity': process_identity(os.getpid())}))
            subprocess.Popen(['/usr/bin/python3', '-I', str(Path(__file__).resolve()), 'watch'],
                             stdin=subprocess.DEVNULL, start_new_session=True)
            try:
                print('Inicia la barrera temporal del backend', flush=True)
                docker('stop', '--time', '50', api, timeout=65)
                stopped, = inspect(api)
                require(stopped['State']['Status'] == 'exited' and stopped['State']['ExitCode'] in (0, 143),
                        'El backend no terminó de forma ordenada')
                check_cluster(set())
                counters = write_counters()
                ledger = check_ledger(ledger_hash)
                documents = documents_ready()
                point = dt.datetime.now(dt.timezone.utc).isoformat()
                archive(stage / 'globales.sql', '/usr/bin/docker', *PG, 'pg_dumpall', *CONN, '--globals-only')
                for db in DATABASES:
                    archive(stage / f'{db}.dump', '/usr/bin/docker', *PG, 'pg_dump', *CONN,
                            '--format=custom', '--create', '--lock-wait-timeout=5s', '--dbname', db)
                read_uploads = ('/usr/bin/docker', 'cp', '-a', f'{api}:/app/uploads/.', '-')
                archive(stage / 'uploads.tar', *read_uploads)
                with (stage / 'uploads.tar').open('rb') as stream:
                    uploaded = files_in_tar(stream)
                with subprocess.Popen(read_uploads, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as probe:
                    try:
                        readback = files_in_tar(probe.stdout)
                        while probe.stdout.read(65536):
                            pass
                        require(probe.wait(timeout=30) == 0 and uploaded == readback,
                                'Los archivos del TAR difieren del volumen')
                    finally:
                        if probe.poll() is None:
                            probe.kill()
                for path, size, document_digest in documents:
                    item = uploaded.get(path, ())
                    require(item and item[0] == 'file' and item[-2:] == (size, document_digest), 'No coincide un documento referenciado en PostgreSQL')
                check_cluster(set())
                require(counters == write_counters(), 'Se detectaron escrituras PostgreSQL durante la captura')
                require(inspect(api)[0]['State']['Status'] == 'exited', 'Se perdió la barrera del backend')
                for name, path in config.items():
                    durable_write(stage / name, path.read_bytes())
            finally:
                recover()
                print('Backend reanudado, DB y proxy saludables', flush=True)
            verify_files({name: stage / name for name in config}, digest, hashes)
            for db in DATABASES:
                with (stage / f'{db}.dump').open('rb') as fd:
                    docker('exec', '-i', '-u', 'postgres', CONTAINERS['db'], 'pg_restore', '--exit-on-error',
                           '--file=/dev/null', stdin=fd, timeout=240)
            durable_write(stage / 'captura.json', stable_json({
                'format': 'ssalfer-035-local-v1', 'name': tag, 'consistent_point': point,
                'scope': 'data', 'frontend_observed': observed['frontend'], 'observed': observed,
                'docker_engine': ENGINE, 'project': PROJECT, 'ledger': ledger, 'databases': DATABASES,
                'uploads_files': sum(v[0] == 'file' for v in uploaded.values()), 'document_references': len(documents),
                'oci_path': str(config['OCI-SHA256SUMS'].parent), 'oci_manifest_sha256': digest,
                'config_origins': {n: str(p) for n, p in config.items()},
            }) + b'\n')
            manifest = ''.join(f'{sha_file(p)}  {p.name}\n' for p in sorted(stage.iterdir())).encode()
            durable_write(stage / 'SHA256SUMS', manifest)
            subprocess.run(['/usr/bin/sha256sum', '--check', '--strict', '--status', 'SHA256SUMS'], cwd=stage, check=True)
            stage.rename(DEST / tag)
            for directory in (DEST / tag, DEST):
                fd = os.open(directory, os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            print(f'Respaldo verificado {DEST / tag}', flush=True)
            if prune:
                prune_backups(now.astimezone(ZONE))


def select_release(digest):
    require(os.geteuid() == 0, 'Selección reservada al administrador')
    # La captura crea el bloqueo como operador. Nunca crearlo como root.
    with (DEST / '.captura.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not (DEST / '.backend-detenido').exists(), 'Reanudación pendiente')
        check(digest)
        with tempfile.TemporaryDirectory(dir=INGRESS) as tmp:
            link = Path(tmp) / 'release'
            link.symlink_to(APPROVED / digest)
            os.replace(link, INGRESS / 'release')
        fd = os.open(INGRESS, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def interrupt(_signum, _frame):
    raise InterruptedError('Ventana interrumpida')


def main():
    parser = argparse.ArgumentParser(description='Respaldo local consistente de SSALFER R2 035')
    parser.add_argument('action', choices=('check', 'capture', 'scheduled', 'recover', 'watch', 'select'))
    parser.add_argument('digest', nargs='?')
    args = parser.parse_args()
    if (args.action == 'select') != (args.digest is not None):
        parser.error('Solo select requiere el SHA-256 aprobado')
    os.umask(0o077)
    if args.action == 'select':
        select_release(args.digest)
    elif args.action == 'check':
        check()
        print('Origen 035, tres bases, volúmenes y paquete OCI verificados en solo lectura')
    elif args.action == 'watch':
        watch()
    elif args.action == 'recover':
        if (DEST / '.backend-detenido').is_file():
            with (DEST / '.captura.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                recover()
    else:
        if args.action == 'scheduled' and dt.datetime.now(ZONE).hour != 2:
            return
        signal.signal(signal.SIGTERM, interrupt)
        capture(prune=args.action == 'scheduled')


if __name__ == '__main__':
    main()
