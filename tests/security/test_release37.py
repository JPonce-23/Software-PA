"""Offline checks for the Patrenes release, with no access to Docker or secrets."""
import importlib.util
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

import yaml

OPS = Path(__file__).resolve().parents[2] / 'deploy/ssalfer-r2'
spec = importlib.util.spec_from_file_location('release37', OPS / 'preparar37.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
backup = runpy.run_path(str(OPS / 'ssalfer-respaldo.py'))


class Release37Tests(unittest.TestCase):
    def test_rejects_reuse_of_legacy_volume_names(self):
        for name in ('', backup['PG_VOLUME'], backup['UPLOADS_VOLUME'], '../ssalfer37-0000000000000000'):
            with self.assertRaises(ValueError):
                release.package(None, None, {}, name)

    def test_generated_compose_and_recovery_inventory_agree(self):
        prefix = 'ssalfer37-1234567890abcdef'
        refs = {'db': release.DB}
        for key in ('backend', 'frontend', 'tls'):
            refs[key] = 'ssalfer37/' + key + '@sha256:' + release.sha(OPS / 'preparar37.py')
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'package'
            hba = Path(folder) / 'hba'
            hba.write_text('local all pa_app trust\n')
            with patch.object(release, 'verify'):
                release.package(target, hba, refs, prefix)
            compose = yaml.safe_load((target / 'compose/compose.patrenes.yml').read_text())
            metadata = json.loads((target / 'manifests/identidades-oci.json').read_text())
            self.assertEqual(metadata['db']['identity'], backup['DB37'])
            self.assertEqual(metadata['db']['volume_prefix'], prefix)
            self.assertEqual(compose['services']['db']['user'], 'postgres')
            for name in ('pg', 'uploads'):
                self.assertEqual(compose['volumes'][name], {'external': True, 'name': prefix + '_' + name})
            for key, name in {'db':'db', 'frontend':'frontend_ssalfer', 'tls':'tls_proxy', 'backend':'backend'}.items():
                service = compose['services'][name]
                self.assertEqual(service['image'], refs[key])
                self.assertEqual(service['pull_policy'], 'never')
                self.assertEqual(service['image'].split('@')[1], metadata[key]['identity'])
                self.assertEqual(service.get('ports', []), ['172.16.1.215:80:80'] if key=='tls' else [])
            self.assertFalse((target / 'compose/parametros.env').exists())
            for line in (target / 'SHA256SUMS').read_text().splitlines():
                digest, name = line.split('  ', 1)
                self.assertEqual(release.sha(target / name), digest)
