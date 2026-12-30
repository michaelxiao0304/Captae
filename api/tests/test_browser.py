import hashlib
import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from browser import WebApplication
from server import Application, Store
from worker import Engine


class BrowserFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name))
        self.app = WebApplication(Application(self.store, lambda code: 'wechat-user'), {'example.test'})

    def call(self, method, path, data=None, cookie='', **headers):
        env = {}
        setup_testing_defaults(env)
        body = data if isinstance(data, bytes) else json.dumps(data or {}).encode()
        env.update(REQUEST_METHOD=method, PATH_INFO=path, HTTP_HOST='example.test',
                   HTTP_COOKIE=cookie, HTTP_X_CAPTAE_REQUEST='1', HTTP_ORIGIN='http://example.test',
                   CONTENT_LENGTH=str(len(body)))
        env.update(headers)
        env['wsgi.input'] = io.BytesIO(body)
        captured = []
        result = self.app(env, lambda status, h: captured.extend([int(status[:3]), dict(h)]))
        try:
            payload = b''.join(result)
        finally:
            if hasattr(result, 'close'):
                result.close()
        return captured[0], captured[1], payload

    def session(self):
        status, headers, body = self.call('POST', '/captae/api/session')
        self.assertEqual(status, 200)
        self.assertNotIn(b'token', body)
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        self.assertIn('SameSite=Strict', headers['Set-Cookie'])
        self.assertIn('Path=/captae', headers['Set-Cookie'])
        return headers['Set-Cookie'].split(';')[0]

    def test_zhibo8_is_only_available_to_authenticated_browser_sessions(self):
        self.store.routing = True
        data = {'requestId': 'read-12345', 'text': 'https://m.zhibo8.com/zuqiu/2026/1230-pt1297279-svideo.htm'}
        cookie = self.session()
        status, _, body = self.call('POST', '/captae/api/jobs', data, cookie)
        self.assertEqual(status, 202)
        path = '/v1/jobs/' + json.loads(body)['id']
        mini = 'Bearer ' + self.store.login('wechat-user')
        status, _, body = self.call('POST', '/v1/jobs', {**data, 'web': True}, HTTP_AUTHORIZATION=mini)
        self.assertEqual((status, json.loads(body)['error']), (400, 'unsupported'))
        self.assertEqual(self.call('GET', path, HTTP_AUTHORIZATION=mini)[0], 404)
        self.assertEqual(self.call('POST', path + '/download', {}, HTTP_AUTHORIZATION=mini)[0], 404)
        self.assertEqual(self.call('GET', path + '/files/0', HTTP_AUTHORIZATION=mini)[0], 404)

    def test_browser_identity_isolated_and_reuses_existing_job_contract(self):
        alice, bob = self.session(), self.session()
        status, _, body = self.call('POST', '/captae/api/jobs', {'text': 'https://x.com/demo/status/123', 'requestId': 'request-12345'}, alice)
        self.assertEqual(status, 202)
        job = json.loads(body)
        path = '/captae/api/jobs/' + job['id']
        self.assertEqual(self.call('GET', path, cookie=bob)[0], 404)
        self.assertEqual(self.call('GET', path)[0], 401)
        self.assertEqual(self.call('GET', '/v1/jobs', cookie=alice)[0], 401)
        self.assertEqual(self.call('POST', '/captae/api/session', cookie=alice)[1].get('Set-Cookie'), None)
        directory = self.store.root / job['id']
        directory.mkdir()
        files = [{'name': '1.gif', 'kind': 'image', 'mime': 'image/gif'}, {'name': '2.mp4', 'kind': 'video', 'mime': 'video/mp4'}]
        for file in files:
            (directory / file['name']).write_bytes(file['name'].encode() * 20)
        self.store.update(job['id'], state='ready', files=json.dumps(files))
        status, headers, payload = self.call('GET', path + '/files/0', cookie=alice)
        self.assertEqual(status, 200)
        self.assertEqual(payload, b'1.gif' * 20)
        self.assertIn('attachment', headers['Content-Disposition'])
        status, headers, archive = self.call('GET', path + '/archive', cookie=alice)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Type'], 'application/zip')
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            self.assertEqual(bundle.namelist(), ['1.gif', '2.mp4'])
            self.assertEqual(bundle.read('2.mp4'), b'2.mp4' * 20)
        self.assertEqual(self.call('GET', path + '/archive', cookie=bob)[0], 404)

    def test_image_archive_preserves_original_bytes_and_selects_only_this_batch(self):
        alice, bob = self.session(), self.session()
        _, _, body = self.call('POST', '/captae/api/jobs', {'text': 'https://x.com/demo/status/123', 'requestId': 'images-archive'}, alice)
        job = json.loads(body); directory = self.store.root / job['id']; directory.mkdir()
        files = [{'entry': n, 'name': name, 'kind': kind, 'mime': mime} for n, name, kind, mime in
                 [(1, '1.png', 'image', 'image/png'), (3, '3.mp4', 'video', 'video/mp4'), (2, '2.gif', 'image', 'image/gif')]]
        for file in files: (directory / file['name']).write_bytes(file['name'].encode() * 20)
        self.store.update(job['id'], state='ready', files=json.dumps(files))
        path = '/captae/api/jobs/' + job['id'] + '/archive'
        status, _, payload = self.call('GET', path, cookie=alice, QUERY_STRING='images=2')
        self.assertEqual(status, 200)
        with zipfile.ZipFile(io.BytesIO(payload)) as bundle:
            self.assertEqual(bundle.namelist(), ['2.gif'])
            self.assertEqual(bundle.read('2.gif'), b'2.gif' * 20)
        status, _, payload = self.call('GET', path, cookie=alice, QUERY_STRING='images=1,2')
        with zipfile.ZipFile(io.BytesIO(payload)) as bundle: self.assertEqual(bundle.namelist(), ['1.png', '2.gif'])
        self.assertEqual(self.call('GET', path, cookie=bob, QUERY_STRING='images=1,2')[0], 404)
        self.assertEqual(self.call('GET', path, QUERY_STRING='images=1,2')[0], 401)
        for query in ('images=3', 'images=99', 'images=1,99', 'images=1,1', 'images=', 'images=1&images=2',
                      'images=../1', 'images=true', 'other=1', 'images=1&other=2'):
            self.assertEqual(self.call('GET', path, cookie=alice, QUERY_STRING=query)[0], 400, query)
        self.store.update(job['id'], charge='token', granted=0)
        self.assertEqual(self.call('GET', path, cookie=alice, QUERY_STRING='images=1,2', **{'wsgi.url_scheme':'https'})[0], 404)
        self.store.update(job['id'], granted=1)
        self.assertEqual(self.call('GET', path, cookie=alice, QUERY_STRING='images=1,2', **{'wsgi.url_scheme':'https'})[0], 200)

    def test_cross_origin_and_unknown_hosts_rejected(self):
        self.assertEqual(self.call('POST', '/captae/api/session', HTTP_ORIGIN='https://other.test')[0], 403)
        self.assertEqual(self.call('POST', '/captae/api/session', HTTP_X_CAPTAE_REQUEST='')[0], 403)
        self.assertEqual(self.call('POST', '/captae/api/session', HTTP_HOST='other.test')[0], 403)
        self.assertEqual(self.call('GET', '/captae/../server.py')[0], 404)

    def test_previews_are_available_at_selection_and_are_owner_scoped(self):
        alice, bob = self.session(), self.session()
        _, _, body = self.call('POST', '/captae/api/jobs', {'text': 'https://x.com/demo/status/123', 'requestId': 'preview-12345'}, alice)
        job = json.loads(body)
        directory = self.store.root / job['id']; directory.mkdir()
        (directory / 'preview-1.jpg').write_bytes(b'\xff\xd8preview')
        self.store.update(job['id'], state='select', choices=json.dumps({'entries': [{'n': 1, 'kind': 'image', 'preview': 'image'}]}))
        path = '/captae/api/jobs/' + job['id'] + '/previews/1'
        status, headers, payload = self.call('GET', path, cookie=alice)
        self.assertEqual((status, payload), (200, b'\xff\xd8preview'))
        self.assertNotIn('Content-Disposition', headers)
        self.assertEqual(self.call('GET', path, cookie=bob)[0], 404)
        self.assertEqual(self.call('GET', path)[0], 401)
        self.assertEqual(self.call('GET', path[:-1] + '2', cookie=alice)[0], 404)

    def test_inline_video_supports_ranges_for_mobile_players(self):
        alice = self.session()
        _, _, body = self.call('POST', '/captae/api/jobs', {'text': 'https://x.com/demo/status/123', 'requestId': 'range-12345'}, alice)
        job = json.loads(body)
        directory = self.store.root / job['id']; directory.mkdir()
        (directory / 'video.mp4').write_bytes(b'0123456789')
        self.store.update(job['id'], state='ready', files=json.dumps([{'name': 'video.mp4', 'mime': 'video/mp4', 'kind': 'video'}]))
        path = '/captae/api/jobs/' + job['id'] + '/files/0'
        for value, expected, content_range in [('bytes=0-1', b'01', 'bytes 0-1/10'), ('bytes=-3', b'789', 'bytes 7-9/10'), ('bytes=7-', b'789', 'bytes 7-9/10')]:
            status, headers, payload = self.call('GET', path, cookie=alice, QUERY_STRING='inline=1', HTTP_RANGE=value)
            self.assertEqual((status, payload), (206, expected))
            self.assertEqual(headers['Content-Range'], content_range)
            self.assertNotIn('Content-Disposition', headers)
        self.assertEqual(self.call('GET', path, cookie=alice, HTTP_RANGE='bytes=20-')[0], 416)

    def test_both_pages_use_the_same_versioned_icon_as_the_miniapp(self):
        status, headers, logo = self.call('GET', '/captae/logo.png')
        self.assertEqual((status, headers['Content-Type']), (200, 'image/png'))
        self.assertEqual(logo, (Path(__file__).resolve().parents[2] / 'miniapp/logo.png').read_bytes())
        icon_url = b'/captae/logo.png?v=' + hashlib.sha256(logo).hexdigest()[:8].encode()
        for path in ('/captae/', '/captae/admin/'):
            body = self.call('GET', path)[2]
            self.assertIn('<title>存图咪</title>'.encode(), body)
            for rel in (b'icon', b'apple-touch-icon'):
                self.assertRegex(body, rb'<link rel="' + rel + rb'"[^>]*href="' + re.escape(icon_url) + rb'"')

    def test_frontend_is_served_with_security_headers(self):
        status, headers, body = self.call('GET', '/captae/')
        self.assertEqual(status, 200)
        self.assertIn(b'/captae/app.js', body)
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
        self.assertIn("script-src 'self';", headers['Content-Security-Policy'])
        self.assertIn("style-src 'self' 'unsafe-inline';", headers['Content-Security-Policy'])
        self.assertIn("media-src 'self' blob:;", headers['Content-Security-Policy'])
        self.assertNotIn("blob:", self.call('GET', '/captae/admin/')[1]['Content-Security-Policy'])
        for path in ('app.js', 'style.css', 'admin/'):
            self.assertEqual(self.call('GET', '/captae/' + path)[0], 200)
        for path in ('src/main.tsx', 'package-lock.json', 'node_modules/react/index.js', '../api/server.py'):
            self.assertEqual(self.call('GET', '/captae/' + path)[0], 404)


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'requires FFmpeg')
class AnimatedImage(unittest.TestCase):
    def test_gif_remains_animated_and_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source.gif'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=32x32:rate=2',
                            '-t', '1', '-loop', '0', str(source)], check=True)
            original = source.read_bytes()
            name, mime = Engine.save_image(source, 1, root)
            self.assertEqual((name, mime), ('1.gif', 'image/gif'))
            self.assertEqual((root / name).read_bytes(), original)
            probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-count_frames',
                    '-show_entries', 'stream=nb_read_frames', '-of', 'json', str(root / name)]))
            self.assertEqual(int(probe['streams'][0]['nb_read_frames']), 2)
