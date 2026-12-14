"""Retain the production API docs policy in the temporary HTTP runtime."""
from urllib.parse import urlsplit
from ipaddress import IPv4Address, IPv4Network

from app.config import AUTH_SETTINGS
from app.main import app

origin, = AUTH_SETTINGS.allowed_origins
ip = IPv4Address(urlsplit(origin).hostname)
private = any(ip in IPv4Network(prefix) for prefix in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
if (not private or origin != f'http://{ip}' or AUTH_SETTINGS.cookie_secure
        or AUTH_SETTINGS.environment != 'test'):
    raise RuntimeError('El perfil temporal requiere un único origen HTTP de IPv4 privada')

docs_paths = {app.openapi_url, app.docs_url, app.redoc_url, app.swagger_ui_oauth2_redirect_url}
app.router.routes[:] = [route for route in app.router.routes if getattr(route, 'path', None) not in docs_paths]
app.openapi_url = app.docs_url = app.redoc_url = app.swagger_ui_oauth2_redirect_url = None
