import io
import json
import tempfile
import sqlite3
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

from relay import RelayWorker, backend_for_url, sign_owner, verify_owner
from server import Application, JOBS, Store, digest
from worker import Failure, Worker, source_url


def call(app, method, path, data=None, token="", **extra):
    body = json.dumps(data or {}).encode()
    env = {}
    setup_testing_defaults(env)
    env.update(PATH_INFO="/v1" + path, REQUEST_METHOD=method, CONTENT_LENGTH=str(len(body)),
               HTTP_AUTHORIZATION="Bearer " + token)
    env["wsgi.input"] = io.BytesIO(body)
    env.update(extra)
    headers = []
    result = app(env, lambda status, h: headers.extend([int(status[:3]), dict(h)]))
    try:
        payload = b"".join(result)
    finally:
        if hasattr(result, "close"):
            result.close()
    return headers[0], json.loads(payload) if headers[1]["Content-Type"].startswith("application/json") else payload


class Routing(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name), routing=True)
        self.app = Application(self.store, lambda code: code)
        self.alice = call(self.app, "POST", "/session", {"code": "alice"})[1]["token"]
        self.bob = call(self.app, "POST", "/session", {"code": "bob"})[1]["token"]

    def create(self, text, request="request-12345678"):
        return call(self.app, "POST", "/jobs", {"text": text, "requestId": request, "overseasConsent": True}, self.alice)

    def test_miniapp_confirms_before_overseas_processing_and_creation(self):
        body = {'text': '分享 https://www.instagram.com/p/abc/?ref=private', 'requestId': 'confirm-request'}
        for value in [None, False, 1, 'true']:
            data = {**body, 'overseasConsent': value} if value is not None else body
            self.assertEqual(call(self.app, 'POST', '/jobs', data, self.alice),
                             (409, {'error': 'overseas_confirmation_required'}))
        self.assertEqual(self.store.list_jobs('alice'), [])
        self.assertIsNone(self.store.claim('aws'))
        confirmed = {**body, 'overseasConsent': True}
        status, job = call(self.app, 'POST', '/jobs', confirmed, self.alice)
        self.assertEqual(status, 202)
        self.assertEqual(call(self.app, 'POST', '/jobs', confirmed, self.alice)[1]['id'], job['id'])
        self.assertEqual(self.store.claim('aws')['url'], 'https://www.instagram.com/p/abc')
        domestic = {'text': 'https://www.bilibili.com/opus/123', 'requestId': 'domestic-request'}
        self.assertEqual(call(self.app, 'POST', '/jobs', domestic, self.alice)[0], 202)

    def test_each_overseas_job_uses_a_distinct_alias_for_all_phases(self):
        client = self.app.relay = unittest.mock.Mock()
        relay = RelayWorker(self.store, client)
        ids = set()
        for i in range(2):
            job = self.create('https://x.com/demo/status/123', 'private-request-' + str(i))[1]
            path = '/jobs/' + job['id']
            client.create.return_value = {'id': 'a' * 32, 'state': 'select', 'album': True,
                                          'entries': [{'n': 1, 'kind': 'image', 'preview': 'image'}]}
            relay.step()
            alias = client.create.call_args.args[0]
            self.assertNotIn('alice', alias)
            self.assertNotIn(alias, json.dumps(self.store.list_jobs('alice')))
            ids.add(alias)
            client.preview.return_value = (self.store.root / 'missing.jpg', 'image/jpeg')
            self.assertEqual(self.app.route({'PATH_INFO': '/v1' + path + '/previews/1', 'REQUEST_METHOD': 'GET',
                                             'HTTP_AUTHORIZATION': 'Bearer ' + self.alice})[0], 200)
            self.assertEqual(client.preview.call_args.args[0], alias)
            self.assertEqual(call(self.app, 'POST', path + '/download', {'entries': [1]}, self.alice)[0], 202)
            client.download.return_value = {**client.create.return_value, 'state': 'ready',
                                            'files': [{'entry': 1, 'kind': 'image'}]}
            relay.step()
            self.assertEqual(client.download.call_args.args[0], alias)
            env = {'PATH_INFO': '/v1' + path + '/files/0', 'REQUEST_METHOD': 'GET',
                   'HTTP_AUTHORIZATION': 'Bearer ' + self.alice}
            self.assertEqual(self.app.route(env)[0], 200)
            self.assertEqual(client.file.call_args.args[0], alias)
            self.assertEqual(call(self.app, 'GET', path + '/files/0', token=self.bob)[0], 404)
        self.assertEqual(len(ids), 2)

    def test_web_switch_never_blocks_or_charges_miniapp(self):
        issued = self.store.billing.issue(1, '')[0]
        for i, enabled in enumerate((False, True, True, False)):
            self.store.billing.set_enabled(enabled)
            self.app.payments = unittest.mock.Mock() if i >= 2 else None
            self.assertEqual(call(self.app, 'GET', '/config', token=self.alice), (200, {'enabled': False}))
            body = {'text': 'https://www.bilibili.com/opus/123', 'requestId': f'wx-request-{i}',
                    'accessToken': issued['token'], 'charge': 'wechat'}
            status, job = call(self.app, 'POST', '/jobs', body, self.alice)
            self.assertEqual(status, 202)
            self.assertEqual(call(self.app, 'POST', '/jobs', body, self.alice)[1]['id'], job['id'])
            self.assertEqual(self.store.claim()['charge'], 'free')
            self.store.update(job['id'], state='select', choices=json.dumps({'entries': [{'n': 1, 'kind': 'image'}]}))
            listing = call(self.app, 'GET', '/jobs', token=self.alice)[1]
            self.assertNotIn('billing', listing)
            path = '/jobs/' + job['id']
            view = call(self.app, 'GET', path, token=self.alice)[1]
            self.assertEqual(view['state'], 'select')
            self.assertNotIn('amount', view)
            self.assertEqual(view['entries'][0]['kind'], 'image')
            self.assertEqual(call(self.app, 'POST', path + '/download', {'entries': [1]}, self.bob)[0], 404)
            self.assertEqual(call(self.app, 'POST', path + '/download', {'entries': [1]}, self.alice)[0], 202)
            self.store.update(job['id'], state='ready')
        self.assertEqual(self.store.billing.tokens()[0]['state'], 'available')
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM payment_orders').fetchone()[0], 0)

    def test_retired_miniapp_routes_never_contact_provider(self):
        self.store.billing.set_enabled(True)
        provider = self.app.payments = unittest.mock.Mock()
        provider.prepay.return_value = provider.confirm.return_value = {}
        job = self.create('https://x.com/demo/status/123')[1]
        for method in ('payment', 'payment-status'):
            path = '/jobs/' + job['id'] + '/' + method
            self.assertEqual(call(self.app, 'POST', path, {}, self.alice), (404, {'error': 'not_found'}))
        self.assertEqual(provider.mock_calls, [])

    def test_existing_remote_file_keeps_its_binding_after_upgrade(self):
        job = self.create('https://x.com/demo/status/123')[1]
        with self.store.connect() as db:
            db.execute("UPDATE jobs SET relay_owner='', state='ready', remote_id=?, files=? WHERE id=?",
                       ('b' * 32, json.dumps([{'entry': 1, 'kind': 'image'}]), job['id']))
        self.app.relay = unittest.mock.Mock()
        self.app.route({'PATH_INFO': '/v1/jobs/' + job['id'] + '/files/0', 'REQUEST_METHOD': 'GET',
                        'HTTP_AUTHORIZATION': 'Bearer ' + self.alice})
        self.app.relay.file.assert_called_once_with('alice', 'b' * 32, 0, None)

    def test_platforms_and_short_links_are_classified_before_network_access(self):
        for url in ["https://b23.tv/abc", "https://www.bilibili.com/video/BV17x411w7KC",
                    "https://t.bilibili.com/12345", "https://xhslink.cn/o/6viyRBxisPX",
                    "https://xhslink.com/a/abc", "https://www.xiaohongshu.com/explore/" + "a" * 24]:
            with self.subTest(url=url):
                self.assertEqual(backend_for_url(source_url("分享 " + url)), "local")
        for url in ["https://x.com/alice/status/123", "https://instagram.com/p/abc",
                    "https://vt.tiktok.com/ZSGNEXrxn/", "https://www.tiktok.com/@nasa/photo/7701866987609197837",
                    "https://www.threads.com/share/BBpup13JAV"]:
            self.assertEqual(backend_for_url(source_url(url)), "aws")
        for url in ["https://bilibili.com.evil.test/video/BV17x411w7KC", "https://xhslink.cn@evil.test/o/abc"]:
            with self.assertRaises(Failure):
                source_url(url)

    def test_queue_isolation_idempotence_and_local_work_without_aws(self):
        remote = self.create("https://x.com/alice/status/123")[1]
        local = self.create("https://www.bilibili.com/video/BV17x411w7KC", "domestic-1234")[1]
        self.assertEqual(self.create("https://www.bilibili.com/video/BV17x411w7KC")[1]["id"], remote["id"])
        engine = unittest.mock.Mock()
        engine.probe.return_value = {"title": "local", "height": 720}
        Worker(self.store, engine).step()
        self.assertEqual(call(self.app, "GET", "/jobs/" + local["id"], token=self.alice)[1]["state"], "select")
        self.assertEqual(call(self.app, "GET", "/jobs/" + remote["id"], token=self.alice)[1]["state"], "probe_queued")
        self.assertEqual(call(self.app, "GET", "/jobs/" + local["id"], token=self.bob)[0], 404)
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT backend FROM jobs WHERE id=?", (remote["id"],)).fetchone()[0], "aws")
        self.assertEqual(self.store.claim("aws")["id"], remote["id"])

    def test_foreign_album_choices_and_remote_failure_are_visible(self):
        remote = self.create("https://www.instagram.com/p/abc")[1]
        client = unittest.mock.Mock()
        client.create.return_value = {"id": "b" * 32, "state": "select", "title": "album",
                                      "album": True, "entries": [{"n": 1, "kind": "image"}], "files": []}
        relay = RelayWorker(self.store, client)
        relay.step()
        path = "/jobs/" + remote["id"]
        self.assertEqual(call(self.app, "GET", path, token=self.alice)[1]["state"], "select")
        self.assertEqual(call(self.app, "POST", path + "/download", {"entry": 0, "quality": ""}, self.alice)[0], 202)
        client.download.return_value = {"id": "b" * 32, "state": "failed", "error": "need_login"}
        relay.step()
        self.assertEqual(call(self.app, "GET", path, token=self.alice)[1]["error"], "need_login")

    def test_remote_outage_does_not_break_local_list_or_worker(self):
        remote = self.create("https://www.instagram.com/p/abc")[1]
        client = unittest.mock.Mock()
        client.create.side_effect = Failure("network", 503)
        RelayWorker(self.store, client).step()
        self.assertEqual(call(self.app, "GET", "/jobs", token=self.alice)[0], 200)
        self.assertEqual(call(self.app, "GET", "/jobs/" + remote["id"], token=self.alice)[1]["error"], "network")


    def test_remote_no_media_remains_no_media_at_the_gateway(self):
        remote = self.create('https://x.com/demo/status/123')[1]
        client = unittest.mock.Mock()
        client.create.return_value = {'id': 'b' * 32, 'state': 'failed', 'error': 'no_media'}
        RelayWorker(self.store, client).step()
        job = call(self.app, 'GET', '/jobs/' + remote['id'], token=self.alice)[1]
        self.assertEqual((job['state'], job['error']), ('failed', 'no_media'))
        self.assertFalse(job.get('entries'))


class Delegation(unittest.TestCase):
    def test_existing_database_and_sessions_survive_schema_upgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            with sqlite3.connect(Path(tmp) / "jobs.sqlite3") as db:
                db.execute(JOBS)
                db.execute("CREATE TABLE sessions (token TEXT PRIMARY KEY, owner TEXT NOT NULL, expires INTEGER NOT NULL)")
                db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest("existing-token"), "alice", int(time.time()) + 300))
                db.execute("INSERT INTO jobs(id,owner,request,url,state,created,expires) VALUES(?,?,?,?,?,?,?)",
                           ("c" * 32, "alice", "old-request", "https://x.com/alice/status/123", "select", int(time.time()), int(time.time()) + 300))
            db.close()
            for unused in range(2):
                store = Store(Path(tmp))
                self.assertEqual(store.owner("Bearer existing-token"), "alice")
                self.assertEqual(store.list_jobs("alice")[0]["id"], "c" * 32)
                with store.connect() as db:
                    self.assertEqual(db.execute("SELECT backend,remote_id FROM jobs").fetchone()[:], ("local", ""))

    def test_signature_expiry_and_optional_trust(self):
        key = "test-key-" * 8
        token = sign_owner("alice", key)
        self.assertEqual(verify_owner(token, key), "alice")
        for value, secret in [(token + "x", key), (token, "wrong"), (token, "")]:
            with self.assertRaises(Failure):
                verify_owner(value, secret)
        with patch("relay.time.time", return_value=time.time() + 120):
            with self.assertRaises(Failure):
                verify_owner(token, key)
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            with self.assertRaises(Failure):
                store.owner("Bearer " + token)
            trusted = Store(Path(tmp), delegation_key=key)
            self.assertEqual(trusted.owner("Bearer " + token), "alice")
            normal = trusted.login("bob")
            with self.assertRaises(Failure):
                trusted.owner("Bearer " + normal)
