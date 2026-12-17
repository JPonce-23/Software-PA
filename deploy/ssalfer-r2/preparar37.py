"""Build a local, content-addressed release. Never starts the application."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DB = 'postgis/postgis:15-3.7@sha256:c131f01fe8137c8a4c3a1fd850c473a3c98ea29263f0f558e4eeb921ad5cb619'
LEDGER = 'c70a286630ebca9c9153b8e69123199bb271e497595512a50158c7419cf8b8d0'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def build():
    command('docker', 'buildx', 'version')
    if 'image: ' + DB not in (ROOT / 'docker-compose.yml').read_text():
        raise ValueError('Revisar digest PostGIS')
    ledger = [[p.name[:3], p.stem[4:], sha(p)] for p in sorted((ROOT / 'backend/db/migrations').glob('*.sql'))]
    if hashlib.sha256(json.dumps(ledger, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest() != LEDGER:
        raise ValueError('Se requiere el esquema 035 aprobado')
    refs = {'db': DB}
    for key, folder, dockerfile in [('backend', 'backend', 'Dockerfile'),
                                    ('frontend', 'frontend-ssalfer', 'deploy/Dockerfile'),
                                    ('tls', 'deploy/tls', 'Dockerfile')]:
        tag = 'ssalfer37/' + key
        subprocess.run(['docker', 'build', '--platform=linux/amd64', '-t', tag,
                        '-f', folder + '/' + dockerfile, folder], cwd=ROOT, check=True)
        refs[key] = tag + '@' + command('docker', 'image', 'inspect', tag, '--format', '{{.Id}}')
    return refs


def verify(refs):
    for ref in refs.values():
        if command('docker', 'image', 'inspect', ref, '--format', '{{.Id}}') != ref.split('@')[1]:
            raise ValueError('Se requiere Docker con almacén containerd y la imagen pública fijada')

    run = ['docker', 'run', '--rm', '--pull=never', '--network=none', '--entrypoint']
    subprocess.run([*run, 'python', refs['backend'], '-c',
                    'import ssl,sys;print(ssl.OPENSSL_VERSION);sys.exit(tuple(map(int,ssl.OPENSSL_VERSION.split()[1].split("."))) < (3,5,9))'],
                   check=True)
    for key in ('frontend', 'tls'):
        version = subprocess.check_output([*run, 'nginx', refs[key], '-v'], stderr=subprocess.STDOUT, text=True)
        numbers = re.search(r'nginx/(\d+)[.](\d+)[.](\d+)', version)
        if not numbers or tuple(map(int, numbers.groups())) < (1, 30, 7):
            raise ValueError(f'NGINX anterior al mínimo de R2: {version}')


def package(target, hba, refs, prefix):
    if not re.fullmatch('ssalfer37-[0-9a-f]{16}', prefix):
        raise ValueError('Identificador de volúmenes inesperado')
    verify(refs)
    compose = (HERE / 'compose.patrenes.yml').read_text()
    ids = {key: {'identity': value.split('@')[1]} for key, value in refs.items()}
    ids['db'].update(ledger_sha256=LEDGER, volume_prefix=prefix)
    names = {'backend': 'backend', 'frontend_ssalfer': 'frontend', 'tls_proxy': 'tls', 'db': 'db'}
    for name, key in names.items():
        marker = '  ' + name + ':\n'
        if compose.count(marker) != 1:
            raise ValueError(name)
        start = compose.index(marker)
        i = compose.index('    image: ', start)
        j = compose.index('\n', i)
        compose = compose[:i] + '    image: ' + refs[key] + ('\n    user: postgres' if key == 'db' else '') + compose[j:]
    for variable, suffix in [('PG', 'pg'), ('UPLOADS', 'uploads')]:
        compose, count = re.subn(r'    name: "\$\{PA_NEW_' + variable + r'_VOLUME:[^\n]+', '    name: ' + prefix + '_' + suffix, compose)
        if count != 1:
            raise ValueError(variable)
    if 'PA_NEW_' in compose or 'software-pa-' in compose:
        raise ValueError('Quedan referencias a R2')
    target.mkdir(mode=0o700)
    config = target / 'compose'
    shutil.copytree(HERE / 'http-continuidad', config)
    shutil.copyfile(hba, config / 'pg_hba.produccion.conf')
    (config / 'compose.patrenes.yml').write_text(compose)
    (target / 'manifests').mkdir()
    (target / 'manifests/identidades-oci.json').write_text(json.dumps(ids, sort_keys=True, indent=2)+'\n')
    (target / 'operacion').mkdir()
    for filename in ('ssalfer-respaldo.py', 'verificar-restauracion.py'):
        shutil.copyfile(HERE / filename, target / 'operacion' / filename)
    manifest = target / 'SHA256SUMS'
    manifest.write_text(''.join(f'{sha(p)}  {p.relative_to(target)}\n' for p in sorted(target.rglob('*')) if p.is_file()))
    print('SHA256SUMS', sha(manifest))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path)
    parser.add_argument('hba', type=Path)
    parser.add_argument('prefix')
    args = parser.parse_args()
    package(args.target, args.hba, build(), args.prefix)
