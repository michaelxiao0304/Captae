import io
import json
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from server import Application, Store
from worker import Worker, source_url, Failure


class Flow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name))
        self.app = Application(self.store, lambda code: {"a": "alice", "b": "bob"}[code])
        self.alice = self.call("POST", "/session", {"code": "a"})[1]["token"]
        self.bob = self.call("POST", "/session", {"code": "b"})[1]["token"]

    def call(self, method, path, data=None, token=""):
        body = json.dumps(data or {}).encode()
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO="/v1" + path, REQUEST_METHOD=method, CONTENT_LENGTH=str(len(body)),
                   HTTP_AUTHORIZATION="Bearer " + token)
        env["wsgi.input"] = io.BytesIO(body)
        headers = []
        result = self.app(env, lambda status, h: headers.extend([int(status[:3]), dict(h)]))
        try:
            payload = b"".join(result)
        finally:
            if hasattr(result, "close"):
                result.close()
        return headers[0], json.loads(payload) if headers[1]["Content-Type"].startswith("application/json") else payload

    def create(self):
        return self.call("POST", "/jobs", {"text": "分享视频 https://www.bilibili.com/video/BV17x411w7KC/ 看看",
                                           "requestId": "sample-request-1234"}, self.alice)

    def test_full_flow_and_owner_isolation(self):
        class Engine:
            def probe(self, url, directory):
                return {"title": "分 P", "choose": True, "entries": [{"n": 2, "title": "第二段"}], "qualities": []}

            def download(engine, url, directory, entry, quality):
                self.assertEqual((entry, quality), (2, ""))
                (directory / "video.mp4").write_bytes(b"movie")

        worker = Worker(self.store, Engine())
        status, job = self.create()
        self.assertEqual(status, 202)
        path = "/jobs/" + job["id"]
        self.assertEqual(self.create()[1]["id"], job["id"])
        self.assertEqual(self.call("GET", path, token=self.bob)[0], 404)
        self.assertEqual(self.call("GET", "/jobs", token=self.bob)[1]["jobs"], [])
        worker.step()
        self.assertEqual(self.call("GET", path, token=self.alice)[1]["entries"][0]["n"], 2)
        self.assertEqual(self.call("POST", path + "/download", {"entry": 3}, self.alice)[0], 400)
        for unused in range(2):
            self.assertEqual(self.call("POST", path + "/download", {"entry": 2}, self.alice)[0], 202)
        worker.step()
        self.assertEqual(self.call("GET", path, token=self.alice)[1]["state"], "ready")
        self.assertEqual(self.call("GET", path + "/files/0", token=self.bob)[0], 404)
        self.assertEqual(self.call("GET", path + "/files/0", token=self.alice), (200, b"movie"))
        with self.store.connect() as db:
            db.execute("UPDATE jobs SET expires=0")
        self.assertEqual(self.call("GET", path + "/files/0", token=self.alice)[0], 404)
        worker.step()
        self.assertFalse((self.store.root / job["id"]).exists())

    def test_errors_at_entry(self):
        self.assertEqual(self.call("GET", "/jobs")[0], 401)
        for url in ["https://example.net/", "https://x.com@localhost/post/2",
                    "https://www.instagram.com/accounts/login/", "https://www.bilibili.com:8443/video/BV17x411w7KC"]:
            with self.subTest(url=url), self.assertRaises(Failure):
                source_url(url)
        self.assertIn("xsec_token=ab%2B", source_url("分享 https://www.xiaohongshu.com/explore/" + "a"*24 + "?xsec_token=ab%2B。"))

    def test_empty_text_audio_and_cover_only_results_never_offer_downloads(self):
        for index, info in enumerate(({}, {'title': 'text', 'media': [], 'entries': []},
                {'title': 'audio', 'audio': 1000, 'duration': 12},
                {'title': 'cover only', 'thumbnail': 'https://i0.hdslb.com/cover.jpg'},
                {'media': [{'kind': 'audio', 'url': 'https://i0.hdslb.com/audio.mp3'}]},
                {'choose': True, 'entries': []})):
            with self.subTest(info=info):
                job = self.call('POST', '/jobs', {'text': 'https://x.com/demo/status/123',
                    'requestId': 'empty-result-' + str(index)}, self.alice)[1]
                engine = Mock(); engine.probe.return_value = info
                with patch('worker.make_previews') as previews:
                    Worker(self.store, engine).step()
                result = self.call('GET', '/jobs/' + job['id'], token=self.alice)[1]
                self.assertEqual((result['state'], result['error']), ('failed', 'no_media'))
                self.assertFalse(result.get('entries'))
                self.assertFalse(result['files'])
                self.assertNotEqual(self.call('POST', '/jobs/' + job['id'] + '/download', {}, self.alice)[0], 202)
                previews.assert_not_called()
                engine.download.assert_not_called()

    def test_video_without_a_thumbnail_and_gif_are_still_downloadable(self):
        for index, info in enumerate(({'height': 720, 'qualities': [{'label': '720p'}]},
                {'_previews': {0: {'kind': 'video', 'url': 'https://video.twimg.com/v.mp4'}}},
                {'_preview_file': '/fixture/sample.mp4'},
                {'media': [{'kind': 'audio', 'url': 'https://pbs.twimg.com/a.mp3'},
                           {'kind': 'image', 'url': 'https://pbs.twimg.com/p.gif'}]},
                {'media': [{'kind': 'image', 'url': 'https://pbs.twimg.com/p.gif'}]})):
            with self.subTest(info=info):
                job = self.call('POST', '/jobs', {'text': 'https://x.com/demo/status/123',
                    'requestId': 'present-result-' + str(index)}, self.alice)[1]
                engine = Mock(); engine.probe.return_value = info
                with patch('worker.make_previews') as previews:
                    Worker(self.store, engine).step()
                result = self.call('GET', '/jobs/' + job['id'], token=self.alice)[1]
                self.assertEqual(result['state'], 'select')
                self.assertEqual(len(result['entries']), 1)
                self.assertNotIn('preview', result['entries'][0])
                self.assertTrue(all(m['kind'] in ('image', 'video') for m in previews.call_args.args[0]['media']))

    def test_an_old_empty_selection_cannot_be_queued_for_download(self):
        job = self.create()[1]
        for entries in ([], [{'n': 1, 'kind': 'audio'}]):
            self.store.update(job['id'], state='select', choices=json.dumps({'entries': entries, 'album': True}))
            status, body = self.call('POST', '/jobs/' + job['id'] + '/download', {}, self.alice)
            self.assertEqual((status, body.get('error')), (400, 'no_media'))

    def test_an_empty_download_does_not_become_ready(self):
        job = self.create()[1]
        self.store.update(job['id'], state='download_queued', media=json.dumps([
            {'kind': 'image', 'url': 'https://i0.hdslb.com/p.gif'}]))
        engine = Mock(); engine.album.return_value = []
        Worker(self.store, engine).step()
        result = self.call('GET', '/jobs/' + job['id'], token=self.alice)[1]
        self.assertEqual((result['state'], result['error']), ('failed', 'no_media'))

    def test_low_disk_rejects_work_without_starting_download_tools(self):
        job = self.create()[1]
        engine = Mock()
        engine.probe.return_value = {}
        with patch("worker.shutil.disk_usage", return_value=Mock(free=100 * 1024 * 1024)):
            Worker(self.store, engine).step()
        self.assertEqual(self.call("GET", "/jobs/" + job["id"], token=self.alice)[1]["error"], "busy")
        engine.probe.assert_not_called()

    def test_specific_source_login_error_survives_generic_cli_failure(self):
        from worker import Engine, Failure
        engine = Engine()
        with patch('worker.run_command', side_effect=Failure('need_login')), \
             patch.object(engine, 'cli_json', side_effect=Failure('unknown')):
            with self.assertRaises(Failure) as error:
                engine.probe('https://x.com/demo/status/123', self.store.root)
        self.assertEqual(error.exception.code, 'need_login')

    def test_single_video_without_a_direct_url_reuses_cli_sample_for_its_first_frame(self):
        from worker import Engine
        engine = Engine()
        directory = self.store.root
        sample_dir = directory / 'preview-sample'; sample_dir.mkdir()
        sample = sample_dir / 'sample.mp4'; sample.write_bytes(b'video sample')
        with patch('worker.run_command', side_effect=Failure('unavailable')), \
             patch('worker.public_album', return_value=[]), \
             patch.object(engine, 'cli_json', side_effect=[{'title': 'reel', 'thumbnail': 'https://cdninstagram.com/cover.jpg'},
                 {'path': str(sample), 'media': {'kind': 'video'}}]) as cli:
            info = engine.probe('https://www.instagram.com/reel/abcd', directory)
        self.assertEqual(info['_preview_file'], str(sample))
        self.assertIn('--sample', cli.call_args.args[3])
        self.assertEqual(cli.call_args.kwargs['timeout'], 45)

    def test_cli_sample_cannot_make_preview_read_a_file_outside_the_task(self):
        from worker import Engine
        engine = Engine()
        with patch('worker.run_command', side_effect=Failure('unavailable')), \
             patch('worker.public_album', return_value=[]), \
             patch.object(engine, 'cli_json', side_effect=[{'title': 'reel'}, {'path': '/etc/passwd', 'media': {'kind': 'video'}}]):
            info = engine.probe('https://www.instagram.com/reel/abcd', self.store.root)
        self.assertNotIn('_preview_file', info)


if __name__ == "__main__":
    unittest.main()
