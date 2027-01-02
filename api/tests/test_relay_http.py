"""Opt-in two-server API test with real HTTP, streamed files and delegated auth."""
import http.client
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from wsgiref.simple_server import WSGIRequestHandler, make_server

from relay import RelayClient, RelayWorker
from server import Application, Store
from test_relay import call
from worker import Worker


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class PlainConnection(http.client.HTTPConnection):
    def __init__(self, host, port, address, timeout):
        super().__init__(host, port, timeout=timeout)


@unittest.skipUnless(os.environ.get("CAPTAE_TEST_RELAY_HTTP"), "requires loopback HTTP")
class RelayHTTP(unittest.TestCase):
    def test_two_workers_keep_one_user_contract_and_stream_remote_files(self):
        for owner in ('web:alice', 'wx-alice'):
            for enabled in (False, True):
                with self.subTest(owner=owner, enabled=enabled): self.exercise(owner, enabled)

    def exercise(self, owner, enabled):
        class Engine:
            def probe(self, url, directory):
                return {"title": url, "media": [{"kind": "image", "url": "https://example.test/fixture.jpg"} for _ in range(3)]}

            def album(self, url, directory, media, entry):
                (directory / "1.jpg").write_bytes(b"\xff\xd8fixture-image")
                return [{"name": "1.jpg", "kind": "image", "mime": "image/jpeg"}]

        with tempfile.TemporaryDirectory() as tmp:
            key = "loopback-secret-" * 4
            origin_store = Store(Path(tmp) / "origin", delegation_key=key)
            origin = make_server("127.0.0.1", 0, Application(origin_store, lambda code: code), handler_class=Quiet)
            stop = threading.Event()
            def process():
                worker = Worker(origin_store, Engine())
                while not stop.is_set():
                    worker.step()
                    stop.wait(0.01)
            threads = [threading.Thread(target=origin.serve_forever), threading.Thread(target=process)]
            for thread in threads:
                thread.start()
            try:
                def previews(info, entries, url, directory, run):
                    (directory / 'preview-1.jpg').write_bytes(b'\xff\xd8preview')
                    entries[0]['preview'] = 'image'
                with patch("relay.Connection", PlainConnection), patch('worker.make_previews', previews):
                    relay = RelayClient("https://127.0.0.1:" + str(origin.server_port), key)
                    store = Store(Path(tmp) / "gateway", routing=True)
                    app = Application(store, lambda code: code, relay)
                    store.billing.set_enabled(enabled)
                    charged = enabled and owner == 'web:alice'
                    alice, bob = store.login(owner), store.login('web:bob')
                    domestic_worker, remote_worker = Worker(store, Engine()), RelayWorker(store, relay)
                    jobs = []
                    for request, url, worker in [
                        ("local-request", "https://www.bilibili.com/opus/123456", domestic_worker),
                        ("foreign-request", "https://www.instagram.com/p/abcd", remote_worker),
                        ("tiktok-request", "https://www.tiktok.com/@nasa/photo/7701866987609197837", remote_worker),
                    ]:
                        token = store.billing.issue(1, '')[0]['token'] if charged else ''
                        body = {"text": url, "requestId": request}
                        if charged: body['accessToken'] = token
                        if owner == 'wx-alice' and worker is remote_worker: body['overseasConsent'] = True
                        status, job = call(app, "POST", "/jobs", body, alice)
                        self.assertEqual(status, 202)
                        path = "/jobs/" + job["id"]
                        worker.step()
                        self.assertEqual(call(app, "GET", path, token=alice)[1]["state"], "select")
                        self.assertEqual(call(app, 'GET', path + '/previews/1', token=alice), (200, b'\xff\xd8preview'))
                        self.assertEqual(call(app, 'GET', path + '/previews/1', token=bob)[0], 404)
                        self.assertEqual(call(app, "POST", path + "/download", {"entries": [1,3]}, alice)[0], 202)
                        worker.step()
                        self.assertEqual(call(app, "GET", path, token=alice)[1]["state"], "ready")
                        self.assertEqual(call(app, "GET", path + "/files/0", token=alice), (200, b"\xff\xd8fixture-image"))
                        self.assertEqual(call(app, 'GET', path + '/files/0', token=alice, HTTP_RANGE='bytes=0-1'), (206, b'\xff\xd8'))
                        self.assertEqual(call(app, "GET", path + "/files/0", token=bob)[0], 404)
                        self.assertEqual([f['entry'] for f in call(app, 'GET', path, token=alice)[1]['files']], [1,3])
                        self.assertEqual(call(app, 'POST', path + '/download', {'entries': [2]}, alice)[0], 202)
                        self.assertEqual(call(app, 'GET', path + '/files/0', token=alice), (200, b'\xff\xd8fixture-image'))
                        worker.step()
                        self.assertEqual([f['entry'] for f in call(app, 'GET', path, token=alice)[1]['files']], [1,3,2])
                        self.assertEqual(call(app, 'GET', path + '/files/2', token=alice), (200, b'\xff\xd8fixture-image'))
                        jobs.append(job["id"])
                    self.assertEqual(len(call(app, "GET", "/jobs", token=alice)[1]["jobs"]), 3)
                    self.assertEqual(origin_store.list_jobs(owner), [])
                    with origin_store.connect() as db:
                        self.assertEqual(db.execute('SELECT count(DISTINCT owner) FROM jobs').fetchone()[0], 2)
                    self.assertEqual(call(Application(origin_store, lambda code: code), 'POST', '/session', {'code': 'any'})[0], 403)
                    if charged:
                        self.assertTrue(all(t['state'] == 'used' for t in store.billing.tokens()))
                    self.assertEqual(origin_store.list_jobs("bob"), [])
                    self.assertFalse((store.root / jobs[1]).exists(), "foreign files must stream without a gateway disk copy")
                    bad = RelayClient("https://127.0.0.1:" + str(origin.server_port), "wrong-secret-" * 4)
                    with self.assertRaisesRegex(Exception, "network"):
                        bad.create("alice", "https://www.instagram.com/p/abcd", "bad-key-request")
            finally:
                stop.set()
                origin.shutdown()
                origin.server_close()
                for thread in threads:
                    thread.join()
