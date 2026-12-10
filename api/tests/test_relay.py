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
        return call(self.app, "POST", "/jobs", {"text": text, "requestId": request}, self.alice)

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
