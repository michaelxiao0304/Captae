import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from server import Store
from relay import RelayWorker
from worker import Worker, Engine


class Scheduling(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name), routing=True)

    def create(self, name, overseas=False):
        link = 'https://x.com/demo/status/123' if overseas else 'https://www.bilibili.com/video/BV17x411w7KC'
        return self.store.create('web:' + name, {'text': link, 'requestId': 'request-' + name})['id']

    def ready_to_download(self, name, overseas=False):
        jid = self.create(name, overseas)
        self.store.update(jid, state='select', remote_id='b'*32,
                          choices=json.dumps({'entries': [{'n': 0, 'kind': 'video'}]}))
        self.store.select('web:' + name, jid, {'entries': [0]})
        return jid

    def test_parallel_claims_one_winner_per_lane_and_backend(self):
        for backend in ('local', 'aws'):
            download = self.ready_to_download(backend, backend == 'aws')
            probe = self.create('second' + backend, backend == 'aws')
            for lane, expected in [('probe', probe), ('download', download)]:
                with ThreadPoolExecutor(max_workers=6) as pool:
                    rows = list(pool.map(lambda _: self.store.claim(backend, lane), range(6)))
                self.assertEqual([r['id'] for r in rows if r], [expected])

    def test_blocked_download_cannot_hold_up_probe_or_start_second_download(self):
        from scheduler import run_pool
        store = self.store
        self.ready_to_download('a')
        self.ready_to_download('b')
        entered, release, stop, probed = (threading.Event() for _ in range(4))
        started = []

        class Slow:
            def probe(self, url, directory):
                probed.set()
                return {'height': 720}

            def download(self, url, directory, entry, quality):
                started.append(directory)
                entered.set()
                release.wait(5)
                (directory / 'video.mp4').write_bytes(b'video')

        with ThreadPoolExecutor(1) as executor:
            pool = executor.submit(run_pool, lambda: Worker(store, Slow()), store, stop, 1, 1)
            try:
                self.assertTrue(entered.wait(2))
                self.create('c')
                self.assertTrue(probed.wait(2))
                self.assertEqual(len(started), 1)
            finally:
                stop.set()
                release.set()
                pool.result(timeout=5)
        self.assertEqual(store.list_jobs('web:c')[0]['state'], 'select')
        self.assertEqual(store.list_jobs('web:a')[0]['state'], 'ready')

    def test_bytes_are_per_job_and_cleared_on_completion(self):
        self.ready_to_download('a')
        self.ready_to_download('b')
        seen = []

        class Stream:
            headers = {'Content-Length': '12'}

            def read(self, size):
                if seen:
                    return b''
                seen.append(True)
                return b'hello!'

        class Direct:
            def download(self, url, directory, entry, quality):
                from contextlib import nullcontext
                with patch('worker.response', return_value=nullcontext(Stream())):
                    Engine.fetch_media(url, directory / 'video.mp4', url, 200, time.monotonic()+10)
                seen.append(store.list_jobs('web:a')[0].get('progress'))
                seen.append(store.list_jobs('web:b')[0].get('progress'))

        store = self.store
        self.assertTrue(Worker(store, Direct()).step('download'))
        self.assertEqual(seen[1], dict(stage='transfer', done=0, total=1, bytes=6, size=12))
        self.assertIsNone(seen[2])
        self.assertNotIn('progress', store.list_jobs('web:a')[0])
        self.assertEqual(store.list_jobs('web:b')[0]['state'], 'download_queued')

    def test_cleanup_cannot_delete_another_consumer_work_directory(self):
        jid = self.ready_to_download('a')
        self.store.claim('local', 'download')
        path = self.store.root / jid
        path.mkdir()
        with self.store.connect() as db:
            db.execute("UPDATE jobs SET expires=0 WHERE id=?", (jid,))
        self.store.cleanup()
        self.assertTrue(path.exists())
        self.store.billing.recover('local')
        self.store.cleanup()
        self.assertFalse(path.exists())

    def test_relay_filters_progress_and_keeps_stable_receipts(self):
        self.ready_to_download('a', True)
        values = []

        class Remote:
            def download(self, *args):
                return dict(id='b'*32, state='downloading', files=[], progress={
                    'stage': 'transfer', 'done': 0, 'total': 1, 'bytes': 5, 'size': 10, 'secret': 'private'})

            def get(self, *args):
                values.append(store.list_jobs('web:a')[0].get('progress'))
                return dict(state='ready', files=[{'entry': 0, 'kind': 'video'}])

        store = self.store
        with patch('relay.time.sleep'):
            worker = RelayWorker(store, Remote())
            self.assertFalse(worker.step('probe'))
            self.assertTrue(worker.step('download'))
        self.assertEqual(values, [dict(stage='transfer', done=0, total=1, bytes=5, size=10)])
        self.assertNotIn('progress', store.list_jobs('web:a')[0])
