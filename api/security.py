"""Only trust proxy headers from the loopback listener's reverse proxy."""
from urllib.parse import urlsplit
from worker import Failure

LOOPBACK = ('127.0.0.1', '::1')


def scheme(env):
    if env.get('REMOTE_ADDR') in LOOPBACK:
        return env.get('HTTP_X_FORWARDED_PROTO', env.get('wsgi.url_scheme', 'http'))
    return env.get('wsgi.url_scheme', 'http')


def require_secure(env):
    # Local SSH tunnel/dev listener, never an HTTP request through Nginx.
    local = (env.get('REMOTE_ADDR') in LOOPBACK and
             urlsplit('//' + env.get('HTTP_HOST', '')).hostname in ('localhost', *LOOPBACK) and
             'HTTP_X_FORWARDED_PROTO' not in env)
    if scheme(env) != 'https' and not local: raise Failure('https_required', 403)


def require_same_origin(env):
    origin = env.get('HTTP_ORIGIN')
    if (env.get('HTTP_X_CAPTAE_REQUEST') != '1' or env.get('HTTP_SEC_FETCH_SITE') == 'cross-site' or
            (origin and origin != scheme(env) + '://' + env.get('HTTP_HOST', ''))):
        raise Failure('forbidden', 403)
