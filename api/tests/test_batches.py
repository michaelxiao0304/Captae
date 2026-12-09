"""Batch selection must preserve receipts, thumbnails, authorization and stable file indexes."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from server import Store, Application
from worker import Worker, Failure

class BatchDownloads(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)); self.owner = 'web:batch-user'
        self.store.billing.set_enabled(True)
        token = self.store.billing.issue(1, '')[0]['token']
        self.job = self.store.create(self.owner, {'text': 'https://x.com/demo/status/123', 'requestId': 'batch-request', 'accessToken': token})['id']
        self.entries = [{'n': n, 'kind': 'image', 'preview': 'image'} for n in (1, 2, 3)]
        self.store.update(self.job, state='select', choices=json.dumps({'entries': self.entries, 'album': True}),
                          media=json.dumps([{'kind': 'image', 'url': f'https://pbs.twimg.com/{n}.jpg'} for n in (1,2,3)]))
        directory = self.store.root / self.job; directory.mkdir(); (directory / 'preview-1.jpg').write_bytes(b'preview')
        self.downloads = []
        outer = self
        class Engine:
            def album(self, url, directory, media, entry):
                outer.downloads.append(entry)
                name = f'{entry}.jpg'; (directory / name).write_bytes(b'image' + str(entry).encode())
                return [{'name': name, 'kind': 'image', 'mime': 'image/jpeg'}]
        self.engine = Engine(); self.worker = Worker(self.store, self.engine)

    def job_view(self): return self.store.list_jobs(self.owner)[0]

    def test_multiple_batches_keep_completed_files_and_charge_only_once(self):
        self.store.select(self.owner, self.job, {'entries': [1,3]})
        self.worker.step()
        first = self.job_view()
        self.assertEqual(first['state'], 'ready')
        self.assertEqual([f['entry'] for f in first['files']], [1,3])
        self.assertEqual(len(first['entries']), 3)
        self.assertTrue((self.store.root / self.job / 'preview-1.jpg').is_file())
        self.store.select(self.owner, self.job, {'entries': [2]})
        self.assertEqual(self.job_view()['files'], first['files'])
        app = Application(self.store, lambda code: self.owner)
        auth = 'Bearer ' + self.store.login(self.owner)
        self.assertEqual(app.route({'PATH_INFO': '/v1/jobs/' + self.job + '/files/0', 'REQUEST_METHOD': 'GET', 'HTTP_AUTHORIZATION': auth})[0], 200)
        self.worker.step()
        final = self.job_view()
        self.assertEqual([f['entry'] for f in final['files']], [1,3,2])
        self.assertEqual(final['files'][:2], first['files'])
        self.store.select(self.owner, self.job, {'entries': [1,2,3]})
        self.assertFalse(self.worker.step())
        self.assertEqual(self.downloads, [1,3,2])
        self.assertEqual(len(self.store.billing.tokens()), 1)
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM billing_events WHERE event='token_consumed'").fetchone()[0], 1)

    def test_failed_entry_does_not_delete_completed_files_or_previews_and_can_retry(self):
        original = self.engine.album
        def fail_second(url, directory, media, entry):
            if entry == 2: raise Failure('network')
            return original(url, directory, media, entry)
        self.engine.album = fail_second
        self.store.select(self.owner, self.job, {'entries': [1,2,3]}); self.worker.step()
        job = self.job_view()
        self.assertEqual([f['entry'] for f in job['files']], [1,3])
        self.assertEqual(job['downloadErrors'], {'2':'network'})
        self.assertTrue((self.store.root / self.job / 'preview-1.jpg').is_file())
        self.engine.album = original
        self.store.select(self.owner, self.job, {'entries': [2]}); self.worker.step()
        self.assertEqual(len(self.job_view()['files']), 3)
        self.assertEqual(self.job_view()['downloadErrors'], {})

    def test_selection_validation_idempotency_and_ownership(self):
        for entries in ([], [True], [1,1], [99], '1,2'):
            with self.assertRaises(Failure): self.store.select(self.owner, self.job, {'entries': entries})
        self.store.select(self.owner, self.job, {'entries': [1,2]})
        self.store.select(self.owner, self.job, {'entries': [2,1]})
        with self.assertRaises(Failure): self.store.select(self.owner, self.job, {'entries': [3]})
        with self.assertRaises(Failure): self.store.select('web:other', self.job, {'entries': [1]})

    def test_cumulative_size_limit_applies_across_batches(self):
        self.store.select(self.owner, self.job, {'entries': [1]}); self.worker.step()
        self.store.select(self.owner, self.job, {'entries': [2]})
        with patch('worker.MAX_FILE', 10): self.worker.step()
        self.assertEqual([f['entry'] for f in self.job_view()['files']], [1])
        self.assertEqual(self.job_view()['downloadErrors'], {'2':'too_large'})

    def test_restart_preserves_receipts_and_allows_unfinished_entries_to_retry(self):
        self.store.select(self.owner, self.job, {'entries': [1]}); self.worker.step()
        self.store.select(self.owner, self.job, {'entries': [2]}); self.store.claim()
        self.store.billing.recover('local')
        self.assertEqual(len(self.job_view()['files']), 1)
        self.store.select(self.owner, self.job, {'entries': [2]}); self.worker.step()
        self.assertEqual(len(self.job_view()['files']), 2)

    def test_video_entries_do_not_overwrite_each_other(self):
        self.store.update(self.job, media='[]', choices=json.dumps({'entries': [{'n':1,'kind':'video'},{'n':2,'kind':'video'}]}))
        class Engine:
            def download(self, url, directory, entry, quality):
                (directory / 'video.mp4').write_bytes(b'video' + str(entry).encode())
        self.store.select(self.owner, self.job, {'entries': [1,2]})
        Worker(self.store, Engine()).step()
        job = self.job_view()
        self.assertEqual([f['name'] for f in job['files']], ['1.mp4','2.mp4'])
        self.assertEqual([(self.store.root/self.job/f['name']).read_bytes() for f in job['files']], [b'video1',b'video2'])

    def test_interrupted_stage_is_removed_without_removing_receipts(self):
        self.store.select(self.owner, self.job, {'entries': [1]}); self.worker.step()
        directory = self.store.root/self.job
        stage = directory/'download-interrupted'; stage.mkdir(); (stage/'partial').write_bytes(b'partial')
        (directory/'2.jpg').write_bytes(b'uncommitted')
        self.store.select(self.owner, self.job, {'entries': [3]}); self.worker.step()
        self.assertFalse(stage.exists())
        self.assertFalse((directory/'2.jpg').exists())
        self.assertEqual([f['entry'] for f in self.job_view()['files']], [1,3])
