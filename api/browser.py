"""Optional same-origin browser adapter around the existing authenticated API."""
import json
import re
import secrets
import zipfile
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from worker import Failure
from admin import Admin
from security import scheme, require_same_origin, require_secure
import os

# Only built assets are public; source, lockfiles and dependencies stay private.
ASSETS = {'admin/': ('dist/index.html', 'text/html; charset=utf-8'),
          '': ('dist/index.html', 'text/html; charset=utf-8'),
          'app.js': ('dist/app.js', 'text/javascript; charset=utf-8'),
          'style.css': ('dist/style.css', 'text/css; charset=utf-8'),
          'logo.png': ('logo.png', 'image/png')}
COOKIE = 'captae_browser'


class ZipBuffer:
    """Non-seekable output: retain at most one media chunk plus ZIP headers."""
    def __init__(self):
        self.pending, self.position = [], 0

    def write(self, data):
        self.pending.append(data)
        self.position += len(data)
        return len(data)

    def tell(self):
        return self.position

    def flush(self):
        pass

    def take(self):
        chunks, self.pending = self.pending, []
        return chunks


class WebApplication:
    def __init__(self, api, hosts):
        self.api, self.hosts = api, hosts
        self.admin = Admin(api, os.environ.get('CAPTAE_ADMIN_PASSWORD_HASH', ''))
        self.assets = Path(__file__).resolve().parent.parent / 'web'

    @staticmethod
    def respond(start, status, data, headers=()):
        if isinstance(data, bytes):
            start('200 OK', [('Content-Type', 'image/jpeg'), ('Content-Length', str(len(data))),
                  ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff')])
            return [data]
        body = json.dumps(data).encode()
        start(f'{status} {HTTPStatus(status).phrase}', [('Content-Type', 'application/json'),
              ('Content-Length', str(len(body))), ('Cache-Control', 'no-store'), *headers])
        return [body]

    def browser_token(self, env):
        cookies = SimpleCookie()
        try:
            cookies.load(env.get('HTTP_COOKIE', ''))
            token = cookies[COOKIE].value
            owner = self.api.store.owner('Bearer ' + token)
            if owner.startswith('web:'):
                return token
        except (KeyError, Failure, ValueError, CookieError):
            pass
        return ''

    def archive(self, env, job):
        job_env = {**env, 'PATH_INFO': '/v1/jobs/' + job}
        _, item = self.api.route(job_env)
        if not item['files']:
            raise Failure('not_found', 404)
        files = list(enumerate(item['files']))
        query = env.get('QUERY_STRING', '')
        if query:
            try:
                params = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=1)
                values = params['images'][0]
                if set(params) != {'images'} or not re.fullmatch(r'[0-9]{1,3}(?:,[0-9]{1,3}){0,47}', values):
                    raise ValueError()
                entries = [int(value) for value in values.split(',')]
                files = [(i, f) for i, f in files if f.get('kind') == 'image' and f.get('entry') in entries]
                if len(set(entries)) != len(entries) or len(files) != len(entries):
                    raise ValueError()
            except (KeyError, ValueError):
                raise Failure('bad_selection') from None

        def generate():
            output = ZipBuffer()
            with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_STORED) as bundle:
                for index, file in files:
                    file_env = {**job_env, 'PATH_INFO': job_env['PATH_INFO'] + '/files/' + str(index)}
                    file_env.pop('HTTP_RANGE', None)  # A ZIP must always contain complete files.
                    # Reuse the same ownership check and local/remote file implementation.
                    status = []
                    stream = self.api(file_env, lambda s, h: status.append(s))
                    try:
                        if status[0] != '200 OK':
                            raise OSError('File expired during archive download')
                        name = Path(file['name']).name
                        with bundle.open(name, 'w') as target:
                            for chunk in stream:
                                target.write(chunk)
                                yield from output.take()
                    finally:
                        if hasattr(stream, 'close'):
                            stream.close()
            yield from output.take()
        return generate()

    def __call__(self, env, start):
        path, method = env['PATH_INFO'], env['REQUEST_METHOD']
        if not path.startswith('/captae') and not path.startswith('/v1/promotions'):
            return self.api(env, start)
        try:
            host = env.get('HTTP_HOST', '')
            if urlsplit('//' + host).hostname not in self.hosts and not (
                    env.get('REMOTE_ADDR') in ('127.0.0.1', '::1') and 'HTTP_X_FORWARDED_PROTO' not in env and
                    urlsplit('//' + host).hostname in ('localhost', '127.0.0.1', '::1')):
                raise Failure('forbidden', 403)
            if method == 'GET' and path == '/v1/promotions':
                return self.respond(start, 200, self.admin.promotions.public(env.get('QUERY_STRING', '')))
            if method == 'GET' and path.startswith('/v1/promotions/images/'):
                return self.respond(start, 200, self.admin.promotions.image(path.removeprefix('/v1/promotions/images/')))
            if path.startswith('/captae/admin/api/'):
                status, data, headers = self.admin.route(env)
                return self.respond(start, status, data, headers)
            if path == '/captae/admin' and method == 'GET':
                start('302 Found', [('Location', '/captae/admin/'), ('Content-Length', '0')]); return [b'']
            if path == '/captae' and method == 'GET':
                start('302 Found', [('Location', '/captae/'), ('Content-Length', '0')])
                return [b'']
            asset = ASSETS.get(path.removeprefix('/captae/')) if path.startswith('/captae/') else None
            if asset and method == 'GET':
                body = (self.assets / asset[0]).read_bytes()
                # Only the download page plays a local copy of an authenticated video.
                media_src = "'self' blob:" if path == '/captae/' else "'self'"
                socket_src = ' wss://techsync.cn' if path == '/captae/' and env.get('HTTP_HOST') == 'techsync.cn' else ''
                start('200 OK', [('Content-Type', asset[1]), ('Content-Length', str(len(body))),
                      ('Cache-Control', 'no-cache'), ('X-Content-Type-Options', 'nosniff'),
                      ('Referrer-Policy', 'no-referrer'), ('Content-Security-Policy',
                       f"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self'; connect-src 'self'{socket_src}; media-src {media_src}; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")])
                return [body]
            if not path.startswith('/captae/api/'):
                raise Failure('not_found', 404)
            if method == 'POST': require_same_origin(env)
            token = self.browser_token(env)
            if path == '/captae/api/session' and method == 'POST':
                if token and scheme(env) != 'https':
                    return self.respond(start, 200, {'ok': True})
                token = token or self.api.store.login('web:' + secrets.token_hex(16))
                secure = '; Secure' if scheme(env) == 'https' else ''
                cookie = f'{COOKIE}={token}; Path=/captae; HttpOnly; SameSite=Strict; Max-Age=86400{secure}'
                return self.respond(start, 200, {'ok': True}, [('Set-Cookie', cookie)])
            if not token:
                raise Failure('unauthorized', 401)
            target = '/v1/' + path.removeprefix('/captae/api/')
            if target == '/v1/session':
                raise Failure('not_found', 404)
            if self.api.store.billing.enabled() and target != '/v1/config': require_secure(env)
            forwarded = {**env, 'PATH_INFO': target, 'HTTP_AUTHORIZATION': 'Bearer ' + token}
            archive = re.fullmatch(r'/v1/jobs/([0-9a-f]{32})/archive', target)
            if archive and method == 'GET':
                stream = self.archive(forwarded, archive[1])
                start('200 OK', [('Content-Type', 'application/zip'), ('Cache-Control', 'private, no-store'),
                      ('Content-Disposition', f'attachment; filename="captae-{archive[1][:8]}.zip"')])
                return stream

            def file_headers(status, headers):
                match = re.fullmatch(r'/v1/jobs/([0-9a-f]{32})/files/([0-9]{1,3})', target)
                if match and status in ('200 OK', '206 Partial Content') and env.get('QUERY_STRING') != 'inline=1':
                    mime = dict(headers).get('Content-Type')
                    extension = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif', 'video/mp4': 'mp4'}[mime]
                    headers.append(('Content-Disposition', f'attachment; filename="captae-{match[1][:8]}-{match[2]}.{extension}"'))
                start(status, [*headers, ('X-Content-Type-Options', 'nosniff'), ('Referrer-Policy', 'no-referrer')])
            return self.api(forwarded, file_headers)
        except Failure as error:
            return self.respond(start, error.status, {'error': error.code})
        except FileNotFoundError:
            return self.respond(start, 404, {'error': 'not_found'})
