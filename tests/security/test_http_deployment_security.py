"""SS-08 configuration/source checks, not nginx/Docker/browser execution.

Reads checked-in text only; no dotenv, interpolation, sockets or app startup.
"""
import ast
from dataclasses import dataclass, field
import hashlib
from html.parser import HTMLParser
import importlib.util
import json
from pathlib import Path
import re
import shlex
import unittest
from urllib.parse import unquote, urlsplit
import yaml

# Compose !reset is a deployment operation, not a plain YAML sequence.
class ComposeLoader(yaml.SafeLoader):
    pass
ComposeLoader.add_constructor('!reset', lambda loader, node: loader.construct_sequence(node))

ROOT=Path(__file__).resolve().parents[2]
WEB=ROOT/'frontend-ssalfer'


@dataclass
class Block:
    words:list
    directives:list=field(default_factory=list)
    children:list=field(default_factory=list)


def parse_config(source):
    """Small lexer for this config's blocks/directives; NOT nginx -t."""
    lexer=shlex.shlex(source,posix=True,punctuation_chars='{};')
    lexer.whitespace_split=True;lexer.commenters='#'
    root=Block([]);stack=[root];pending=[]
    for token in lexer:
        if token==';':
            if not pending:raise AssertionError('empty directive')
            stack[-1].directives.append(pending);pending=[]
        elif token=='{':
            if not pending:raise AssertionError('unnamed block')
            block=Block(pending);stack[-1].children.append(block);stack.append(block);pending=[]
        elif token=='}':
            if pending or len(stack)==1:raise AssertionError('invalid closure')
            stack.pop()
        else:pending.append(token)
    if pending or len(stack)!=1:raise AssertionError('incomplete configuration')
    return root


def values(block,directive):return [row[1:] for row in block.directives if row[0]==directive]


class Resources(HTMLParser):
    def __init__(self):super().__init__();self.resources=[];self.inline=0;self.frames=[]
    def handle_starttag(self,tag,attrs):
        data=dict(attrs)
        if tag=='script':
            if data.get('src'):self.resources.append(('script',data['src']))
            else:self.inline+=1
        if tag=='link' and 'stylesheet' in data.get('rel',''):self.resources.append(('style',data.get('href','')))
        if tag=='img' and data.get('src'):self.resources.append(('image',data['src']))
        if tag in ('iframe','object','embed'):self.frames.append(tag)


class HttpDeploymentTests(unittest.TestCase):
    def setUp(self):
        self.text=(WEB/'deploy/nginx.conf').read_text()
        self.conf=parse_config(self.text)
        self.server=next(b for b in self.conf.children if b.words==['server'])
        self.locations={tuple(b.words[1:]):b for b in self.server.children if b.words[0]=='location'}
        self.api=self.locations[('/api/',)]
        self.headers={row[0]:row[1:] for row in values(self.server,'add_header')}
        self.compose={name:yaml.load((ROOT/name).read_text(), Loader=ComposeLoader) for name in (
            'docker-compose.yml','docker-compose.dev.yml','docker-compose.prod.yml','docker-compose.ssalfer.yml')}

    def test_security_headers_are_unique_server_directives(self):
        rows=values(self.server,'add_header')
        self.assertEqual(len(rows),len(self.headers))
        self.assertEqual(self.headers['X-Content-Type-Options'],['nosniff','always'])
        self.assertEqual(self.headers['Cache-Control'],['$cache_policy','always'])
        self.assertEqual(self.headers['Referrer-Policy'],['no-referrer','always'])
        self.assertEqual(self.headers['X-Frame-Options'],['SAMEORIGIN','always'])
        self.assertEqual(self.headers['Permissions-Policy'],['camera=(), microphone=(), geolocation=()','always'])

    def test_header_inheritance_model_covers_success_and_error_statuses(self):
        policies = {b.words[2]: dict(b.directives) for b in self.conf.children if b.words[0] == "map"}
        self.assertEqual(policies["$cache_policy"], {
            "default": "private, no-store", "200": "$asset_policy", "304": "$asset_policy",
        })
        self.assertEqual(policies["$asset_policy"]["default"], "private, no-store")
        for location in self.locations.values():
            self.assertFalse(values(location,'add_header'),'child would replace server headers on nginx1.27')
            for status in (200,401,403,404,413,500,502):
                with self.subTest(location=location.words,status=status):
                    modeled={name:row[0] for name,row in self.headers.items() if row[-1]=='always'}
                    policy = policies[modeled["Cache-Control"]]
                    value = policy.get(str(status), policy["default"])
                    if value == "$asset_policy":
                        value = policies[value]["default"]
                    self.assertEqual(value, "private, no-store")
                    self.assertEqual(modeled['X-Content-Type-Options'],'nosniff')
                    self.assertIn('Content-Security-Policy-Report-Only',modeled)

    def test_only_versioned_files_with_reviewed_bytes_are_cacheable(self):
        pins = {
            "/js/vendor/exceljs-4.4.0-ssalfer.min.js": "cd738e64c8d89615473b662ba0bc8fdd8b07d6baa29837b3225986529bba7a57",
            "/js/vendor/html2canvas-1.4.1.min.js": "e87e550794322e574a1fda0c1549a3c70dae5a93d9113417a429016838eab8cb",
            "/js/vendor/leaflet-1.9.4/leaflet.js": "db49d009c841f5ca34a888c96511ae936fd9f5533e90d8b2c4d57596f4e5641a",
            "/js/vendor/xlsx-0.20.3.mini.min.js": "0cb353f830d7288385492c83d277b058ddeac664ca51cf1393aa1fd3e2b70939",
        }
        block = next(b for b in self.conf.children if b.words == ["map", "$uri", "$asset_policy"])
        self.assertIn(["map", "$status", "$cache_policy"], [b.words for b in self.conf.children])
        self.assertEqual(dict(block.directives), {"default": "private, no-store",
                          **{path: "public, max-age=86400" for path in pins}})
        for path, digest in pins.items():
            self.assertEqual(hashlib.sha256((WEB / path.lstrip("/")).read_bytes()).hexdigest(), digest)

    def test_gzip_is_limited_to_public_assets(self):
        self.assertFalse(values(self.server, 'gzip'))
        self.assertFalse(values(self.conf, 'gzip'))
        compressed = [location for location in self.locations.values() if values(location, 'gzip')]
        self.assertEqual(len(compressed), 1)
        assets = compressed[0]
        self.assertEqual(assets.words[:2], ['location', '~*'])
        self.assertEqual(values(assets, 'gzip'), [['on']])
        self.assertEqual(values(assets, 'gzip_vary'), [['on']])
        self.assertFalse(values(assets, 'proxy_pass'))
        pattern = re.compile(assets.words[2], re.I)
        for path in ('/js/mapa.js', '/styles/shared.css', '/img/icon.svg'):
            self.assertRegex(path, pattern)
        for path in ('/api/documentos/1/anexo.js', '/api/proyectos', '/dashboard.html', '/health'):
            self.assertNotRegex(path, pattern)

    def test_health_uses_content_type_without_losing_headers(self):
        health=self.locations[('=','/health')]
        self.assertEqual(values(health,'default_type'),[['text/plain']])
        self.assertEqual(values(health,'access_log'),[['off']])
        self.assertFalse(values(health,'add_header'))

    def test_proxy_pass_and_peer_headers_preserve_ss04(self):
        self.assertEqual(values(self.api,'proxy_pass'),[['http://backend:8000/api/']])
        self.assertEqual(values(self.api,'proxy_http_version'),[['1.1']])
        forwarded={row[0]:row[1] for row in values(self.api,'proxy_set_header')}
        self.assertEqual(forwarded,{'Connection':'','Host':'$host','X-Real-IP':'$remote_addr',
            'X-Forwarded-For':'$proxy_add_x_forwarded_for','X-Forwarded-Proto':'$scheme'})
        self.assertNotIn('real_ip_header',self.text)
        for name in ('docker-compose.yml','docker-compose.dev.yml'):
            command=self.compose[name]['services']['backend']['command']
            self.assertIn('--no-proxy-headers',command)
            self.assertIn('--no-access-log',command)
            self.assertIn('/app/logging.json',command)
        self.assertIn('"--no-proxy-headers"',(ROOT/'backend/Dockerfile').read_text())

    def test_forwarded_spoof_is_not_restored_as_client_identity(self):
        spec=importlib.util.spec_from_file_location('ss08_peer',ROOT/'backend/app/services/request_origin.py')
        origin=importlib.util.module_from_spec(spec);spec.loader.exec_module(origin)
        spoof='192.0.2.199';actual='198.51.100.7';peer='10.0.0.2'
        appended=f'{spoof}, {actual}'
        self.assertEqual(origin.resolve_client_ip(peer,[appended],[peer]),actual)
        self.assertEqual(origin.resolve_client_ip(peer,[appended],[]),peer)

    def test_private_api_is_not_cached_or_stored_and_has_canonical_headers(self):
        self.assertEqual(values(self.api,'proxy_cache'),[['off']])
        self.assertEqual(values(self.api,'proxy_store'),[['off']])
        self.assertEqual(values(self.api,'proxy_intercept_errors'),[['off']])
        hidden={r[0].lower() for r in values(self.api,'proxy_hide_header')}
        self.assertEqual(hidden,{'cache-control','x-content-type-options'})
        self.assertNotIn('proxy_ignore_headers',self.text)
        self.assertNotIn('expires ',self.text)
        for protected in ('content-disposition','content-type','set-cookie','x-total-count'):
            self.assertNotIn(protected,hidden)

    def test_document_download_contract_and_authorization_are_preserved(self):
        tree=ast.parse((ROOT/'backend/app/routers/documents.py').read_text())
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='download_version')
        code=ast.unparse(node)
        self.assertIn('require_document_access(db, user, version.id_documento)',code)
        # Authorize before constructing the descriptor response. Never restore
        # resolve/is_file + a later FileResponse open to satisfy this contract.
        authorization=next(i for i,n in enumerate(node.body)
            if isinstance(n,ast.Expr) and isinstance(n.value,ast.Call)
            and isinstance(n.value.func,ast.Name) and n.value.func.id=='require_document_access')
        response_index=next(i for i,n in enumerate(node.body) if isinstance(n,ast.Return))
        self.assertLess(authorization,response_index)
        response=node.body[response_index].value
        self.assertIsInstance(response,ast.Call)
        self.assertEqual(ast.unparse(response.func),'DescriptorDownloadResponse')
        self.assertFalse(response.args)
        self.assertEqual({kw.arg:ast.unparse(kw.value) for kw in response.keywords},{
            'relative':'version.ruta_almacenamiento','document_id':'version.id_documento',
            'size':'version.tamano_bytes','sha256':'version.hash_sha256',
            'filename':'version.nombre_original'})
        self.assertNotIn('safe_version_path',code)
        self.assertNotIn('FileResponse',code)
        path = '/documentos/versiones/{id_version}/descarga'
        self.assertCountEqual([ast.unparse(d) for d in node.decorator_list],
                              [f'router.get({path!r})', f'router.head({path!r})'])
        self.assertIn('status_code=404',code)

        download_tree=ast.parse((ROOT/'backend/app/services/document_download.py').read_text())
        response_class=next(n for n in download_tree.body if isinstance(n,ast.ClassDef)
            and n.name=='DescriptorDownloadResponse')
        methods={n.name:n for n in response_class.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
        init=methods['__init__']
        initialize=next(n for n in ast.walk(init) if isinstance(n,ast.Call)
            and ast.unparse(n.func)=='super().__init__')
        kwargs={kw.arg:kw.value for kw in initialize.keywords}
        self.assertEqual(ast.literal_eval(kwargs['media_type']),'application/octet-stream')
        headers={ast.literal_eval(k):v for k,v in zip(kwargs['headers'].keys,kwargs['headers'].values)}
        self.assertEqual(ast.literal_eval(headers['X-Content-Type-Options']),'nosniff')
        self.assertEqual(ast.literal_eval(headers['Cache-Control']),'private, no-store')
        self.assertEqual(ast.unparse(headers['Content-Disposition']),'disposition')
        disposition=next(n.value for n in init.body if isinstance(n,ast.Assign)
            and any(isinstance(t,ast.Name) and t.id=='disposition' for t in n.targets))
        for branch in (disposition.body,disposition.orelse):
            self.assertIsInstance(branch,ast.JoinedStr)
            self.assertTrue(branch.values[0].value.startswith('attachment;'))

        # Static wiring only; descriptor races, confinement, SHA/size failures,
        # binary bytes and closure are exercised by test_document_starlette_pending.
        serve=ast.unparse(methods['_serve'])
        self.assertLess(serve.index('_worker(open_verified'),serve.index("await transmit({'type': 'http.response.start'"))
        self.assertIn('_worker(owned.read_at',serve)
        self.assertIn('_worker(owned.close)',serve)
        opener=next(n for n in download_tree.body if isinstance(n,ast.FunctionDef) and n.name=='open_verified')
        opener_code=ast.unparse(opener)
        for contract in ('_open_root(root)','dir_fd=root_fd','dir_fd=document_fd',
                         'os.O_NOFOLLOW','os.O_NONBLOCK','os.fstat(leaf_fd)',
                         'info.st_size != expected_size','hmac.compare_digest(checksum.hexdigest(), expected_sha)'):
            self.assertIn(contract,opener_code)
        for method in methods.values():
            for call in (n for n in ast.walk(method) if isinstance(n,ast.Call)):
                self.assertNotIn(ast.unparse(call.func),('FileResponse','open','os.open','anyio.open_file'))
        self.assertNotIn('uploads',self.text)
        self.assertNotIn('alias ',self.text)

    def test_no_unverified_tls_redirect_or_enforced_csp(self):
        self.assertEqual(values(self.server,'listen'),[['80']])
        self.assertNotIn('Strict-Transport-Security',self.headers)
        self.assertNotIn('Content-Security-Policy',self.headers)
        self.assertNotIn('ssl_certificate',self.text)
        self.assertNotIn('return 301 https',self.text)
        self.assertEqual(values(self.server,'server_tokens'),[['off']])

    def test_csp_candidate_covers_observed_resource_classes_without_blocking(self):
        policy=self.headers['Content-Security-Policy-Report-Only'][0]
        directives={part.split()[0]:part.split()[1:] for part in policy.split(';') if part.strip()}
        for key in ('script-src','style-src','img-src','font-src','connect-src','worker-src','frame-src'):
            self.assertIn("'self'",directives[key])
        self.assertIn("'unsafe-inline'",directives['style-src'])
        self.assertNotIn("'unsafe-inline'",directives['script-src'])
        self.assertIn('https://tile.openstreetmap.org',directives['img-src'])
        for token in ('data:','blob:'):self.assertIn(token,directives['img-src'])
        self.assertIn('blob:',directives['frame-src'])
        self.assertNotIn('report-uri',directives)
        self.assertNotIn('report-to',directives)
        self.assertNotIn('upgrade-insecure-requests',directives)

    def test_html_inventory_matches_pages_inline_scripts_and_hashes(self):
        inventory=json.loads((ROOT/'docs/security/ss08/inventario-recursos.json').read_text())
        actual={str(p.relative_to(WEB)) for p in [*WEB.glob('*.html'),*(WEB/'pages').rglob('*.html')]}
        self.assertEqual(actual,{p['path'] for p in inventory['pages']})
        total=0
        for page in inventory['pages']:
            path=WEB/page['path'];self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),page['sha256'])
            parser=Resources();parser.feed(path.read_text());total+=parser.inline
            self.assertFalse(parser.frames,'review frame policy before changing this assertion')
            for kind,url in parser.resources:
                self.assertFalse(urlsplit(url).scheme,'external source requires CSP review')
        self.assertEqual(total,inventory['summary']['inline_script_blocks'])
        self.assertGreater(total,0,'RO must not be mistaken for inline-compatible enforcement')

    def test_image_contains_all_existing_html_resources_but_not_operational_docs(self):
        docker=(WEB/'deploy/Dockerfile').read_text()
        copies=[shlex.split(line)[1:] for line in docker.splitlines() if line.startswith('COPY ')]
        published=set()
        for words in copies:
            *sources,destination=words
            if not destination.startswith('/usr/share/nginx/html'):continue
            for source in sources:
                path=WEB/source
                if path.is_dir():published.update(str(p.relative_to(WEB)) for p in path.rglob('*') if p.is_file())
                else:published.add(source)
        self.assertNotIn('.', {word for row in copies for word in row[:-1]})
        for denied in ('DEPLOY.md','ENTREGA.md','TESTING.md','deploy/nginx.conf','deploy/Dockerfile'):
            self.assertNotIn(denied,published)
        for page in [*WEB.glob('*.html'),*(WEB/'pages').rglob('*.html')]:
            self.assertIn(str(page.relative_to(WEB)),published)
            parser=Resources();parser.feed(page.read_text())
            for kind,url in parser.resources:
                parsed=urlsplit(url)
                if parsed.scheme or not parsed.path:continue
                target=(WEB/unquote(parsed.path).lstrip('/')) if parsed.path.startswith('/') else page.parent/unquote(parsed.path)
                if target.is_file():self.assertIn(str(target.resolve().relative_to(WEB.resolve())),published)
        self.assertIn('Index.html',published)
        self.assertIn('js/vendor/leaflet-1.9.4/leaflet.js',published)

    def test_ports_volumes_and_networks_are_declared_without_expansion(self):
        for doc in self.compose.values():
            for service in doc['services'].values():
                for port in service.get('ports',[]):
                    self.assertTrue(port.startswith('127.0.0.1:') or port in ('80:80','443:443'),port)
                self.assertNotIn('privileged',service)
                self.assertNotIn('network_mode',service)
                self.assertNotIn('/var/run/docker.sock',str(service.get('volumes',[])))
        base=self.compose['docker-compose.yml']['services']
        self.assertIn('uploads_data:/app/uploads',base['backend']['volumes'])
        self.assertIn('postgres_data_pg15_debian37:/var/lib/postgresql/data',base['db']['volumes'])
        self.assertFalse(self.compose['docker-compose.ssalfer.yml']['services']['frontend_ssalfer'].get('volumes'))
        self.assertNotIn('networks',self.compose['docker-compose.yml'])

    def test_ss10_logging_and_compose_environment_remain_separate(self):
        config=json.loads((ROOT/'backend/logging.json').read_text())
        self.assertEqual(config['formatters']['safe']['()'],'app.safe_logging.SafeJSONFormatter')
        base=self.compose['docker-compose.yml']
        self.assertEqual(base['x-default-logging']['options']['max-size'],'${DOCKER_LOG_MAX_SIZE:-10m}')
        self.assertEqual(base['x-default-logging']['options']['max-file'],'${DOCKER_LOG_MAX_FILES:-3}')
        environment=base['services']['backend']['environment']
        self.assertNotIn('POSTGRES_ADMIN_PASSWORD',environment)
        for key in ('AUTH_TRUSTED_PROXY_IPS','IMPORT_MAX_RECORD_BYTES','DOCUMENT_INSPECTION_ENTRIES','REPORT_MAX_ROWS'):
            self.assertIn(key,environment)

    def test_access_log_template_uses_only_generated_safe_metadata(self):
        row=values(self.conf,'log_format')[0]
        self.assertEqual(row[:2],['ssalfer_safe','escape=json'])
        template=''.join(row[2:]);variables=set(re.findall(r'\$\w+',template))
        self.assertEqual(variables,{'$request_id','$status','$body_bytes_sent','$request_time'})
        sentinel='SS08_QUERY_COOKIE_PERSON_SENTINEL_7842'
        replacements={'$request_id':'a'*32,'$status':'403','$body_bytes_sent':'29','$request_time':'0.012',
                      '$request':sentinel,'$args':sentinel,'$http_cookie':sentinel,'$remote_addr':sentinel}
        rendered=template
        for key,value in replacements.items():rendered=rendered.replace(key,value)
        self.assertNotIn(sentinel,rendered)
        record=json.loads(rendered)
        self.assertEqual(record,dict(component='ssalfer_proxy',request_id='a'*32,status=403,bytes=29,duration=0.012))
        self.assertEqual(values(self.server,'access_log'),[['/var/log/nginx/access.log','ssalfer_safe']])

    def test_upload_limits_are_scoped_to_document_and_gis_routes(self):
        self.assertEqual(values(self.server,'client_max_body_size'),[['1m']])
        self.assertIn('client_max_body_size 26m;',self.text)
        self.assertIn('client_max_body_size 101m;',self.text)
        self.assertFalse(values(self.api,'proxy_read_timeout'))
        environment=self.compose['docker-compose.yml']['services']['backend']['environment']
        self.assertEqual(environment['MAX_UPLOAD_BYTES'],'${MAX_UPLOAD_BYTES:-26214400}')
        self.assertEqual(environment['IMPORT_MAX_FILE_SIZE_MB'],'${IMPORT_MAX_FILE_SIZE_MB:-100}')
        # Candidate arithmetic, not real upload: largest documented default +
        # bounded multipart fixture overhead. Actual overrides need QA review.
        for file_bytes,outer_bytes in ((25*1024**2,26*1024**2),(100*1024**2,101*1024**2)):
            boundary=b'--SS08-SYNTHETIC-BOUNDARY\r\nContent-Disposition: form-data; name="archivo"; filename="sintetico.bin"\r\n\r\n'
            overhead=len(boundary)+len(b'\r\n--SS08-SYNTHETIC-BOUNDARY--\r\n')+65536
            self.assertLess(file_bytes+overhead,outer_bytes)
            self.assertGreater(file_bytes+overhead,1024**2)


if __name__=='__main__':unittest.main()
