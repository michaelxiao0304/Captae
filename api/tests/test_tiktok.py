import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from media import Failure, gallery_media, safe_remote, CDNS
from relay import backend_for_url
from server import Store
from worker import Worker, source_url, resolve_short


class TikTok(unittest.TestCase):
    video = 'https://www.tiktok.com/@realmadrid/video/7717461159133203734'

    def test_post_and_short_link_normalization(self):
        for url, expected in [
            ('https://vt.tiktok.com/ZSGNEXrxn/', 'https://vt.tiktok.com/ZSGNEXrxn'),
            ('http://vm.tiktok.com/Abc123/?tracking=1', 'https://vm.tiktok.com/Abc123'),
            ('https://tiktok.com/t/Abc123/', 'https://www.tiktok.com/t/Abc123'),
            (self.video + '?is_from_webapp=1', self.video),
            ('https://tiktok.com/@nasa/photo/7701866987609197837',
             'https://www.tiktok.com/@nasa/photo/7701866987609197837'),
        ]:
            with self.subTest(url=url):
                self.assertEqual(source_url('分享 ' + url + '。'), expected)
                self.assertEqual(backend_for_url(expected), 'aws')

    def test_short_redirects_are_validated_before_fetch(self):
        short = 'https://vt.tiktok.com/ZSGNEXrxn'
        for target in (self.video + '?tracking=1', 'http://127.0.0.1/private',
                       'https://www.tiktok.com.evil.test/@user/video/123'):
            with self.subTest(target=target), patch('worker.build_opener') as opener:
                opener.return_value.open.side_effect = HTTPError(short, 301, '', {'Location': target}, io.BytesIO())
                if target.startswith(self.video):
                    self.assertEqual(resolve_short(source_url(short)), self.video)
                else:
                    with self.assertRaises(Failure): resolve_short(source_url(short))
                opener.return_value.open.assert_called_once()

    def test_profiles_live_and_untrusted_hosts_are_not_download_sources(self):
        for url in ('https://tiktok.com/@user', 'https://tiktok.com/@user/live',
                    'https://tiktok.com/@user/video/123/extra', 'https://vt.tiktok.com/a/b',
                    'https://www.tiktok.com:443/@user/video/123',
                    'https://tiktok.com@127.0.0.1/@user/video/123'):
            with self.subTest(url=url), self.assertRaises(Failure): source_url(url)

    def test_gallery_matches_post_and_never_uses_music_or_foreign_cdn(self):
        post = 'https://www.tiktok.com/@nasa/photo/7701866987609197837'
        image = 'https://p16-common-sign.tiktokcdn.com/photo.jpeg'
        records = [[3, image, {'id': '7701866987609197837', 'extension': 'jpeg'}],
                   [3, image + '2', {'id': 'different-post', 'extension': 'jpeg'}],
                   [3, image + '3', {'extension': 'jpeg'}],
                   [3, 'https://music.tiktokcdn.com/a.mp3', {'id': '7701866987609197837', 'extension': 'mp3'}]]
        self.assertEqual(gallery_media(records, post), [{'kind': 'image', 'url': image}])
        with self.assertRaises(Failure):
            gallery_media([[3, 'https://evil.test/photo.jpg', {'id': '7701866987609197837', 'extension': 'jpg'}]], post)
        self.assertEqual(safe_remote('https://v16-webapp-prime.tiktok.com/video.mp4', CDNS['tiktok.com']),
                         'https://v16-webapp-prime.tiktok.com/video.mp4')

    def test_aliyun_local_worker_never_resolves_or_downloads_tiktok(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp), routing=True)
            job = store.create('web:tiktok-test', {'text': 'https://vt.tiktok.com/ZSGNEXrxn/', 'requestId': 'tiktok-test-request'})
            engine = Mock()
            with patch('worker.resolve_short') as resolve:
                Worker(store, engine).step()
                resolve.assert_not_called()
            engine.probe.assert_not_called()
            with store.connect() as db:
                row = db.execute('SELECT backend,state FROM jobs WHERE id=?', (job['id'],)).fetchone()
                self.assertEqual(tuple(row), ('aws', 'probe_queued'))
