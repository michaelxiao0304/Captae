import io
import json
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from worker import Engine, Failure


class BilibiliFallback(unittest.TestCase):
    url = 'https://www.bilibili.com/video/BV17x411w7KC'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.engine = Engine()
        self.view = {'bvid': 'BV17x411w7KC', 'aid': 170001, 'title': '公开分 P 视频', 'rights': {},
                     'pages': [{'page': 1, 'cid': 1001, 'part': '第一段', 'duration': 120},
                               {'page': 2, 'cid': 1002, 'part': '第二段', 'duration': 180}]}
        self.play = {'quality': 16, 'timelength': 180000, 'accept_quality': [80, 64, 32, 16],
                     'durl': [{'url': 'https://media.bilivideo.com/video.mp4', 'size': 10000}]}
        self.requests = []

    def document(self, url, domains, referer, **kwargs):
        self.requests.append(url)
        if urlsplit(url).hostname == 'm.bilibili.com':
            return '<script>window.__INITIAL_STATE__=' + json.dumps({'video': {'viewInfo': self.view}}) + ';</script>'
        return json.dumps({'code': 0, 'data': self.play})

    def probe(self, suffix=''):
        with patch.object(self.engine, 'cli_json', side_effect=Failure('unsupported')), \
             patch('media.document', side_effect=self.document):
            return self.engine.probe(self.url + suffix, self.root)

    def test_multi_part_selection_does_not_offer_first_parts_quality_for_every_part(self):
        info = self.probe()
        self.assertEqual([p['n'] for p in info['entries']], [1, 2])
        self.assertEqual(info['entries'][1]['title'], '第二段')
        self.assertEqual(info['qualities'], [])
        self.assertEqual(info['title'], '公开分 P 视频')

    def test_explicit_part_is_preserved_and_download_reuses_album_pipeline(self):
        info = self.probe('?p=2')
        self.assertFalse(info.get('entries'))
        self.assertEqual(info['qualities'], [{'label': '360p'}])
        self.assertEqual(parse_qs(urlsplit(self.requests[-1]).query)['cid'], ['1002'])
        def album(url, directory, media, entry):
            self.assertEqual(media, [{'kind': 'video', 'url': 'https://media.bilivideo.com/video.mp4'}])
            (directory / '1.mp4').write_bytes(b'converted-video')
            return [{'name': '1.mp4', 'kind': 'video', 'mime': 'video/mp4'}]
        with patch.object(self.engine, 'cli_json', side_effect=Failure('unsupported')), \
             patch('media.document', side_effect=self.document), patch.object(self.engine, 'album', side_effect=album):
            self.engine.download(self.url, self.root, 2, '360p')
        self.assertEqual(parse_qs(urlsplit(self.requests[-1]).query)['cid'], ['1002'])
        self.assertEqual((self.root / 'video.mp4').read_bytes(), b'converted-video')

    def test_wrong_post_paid_content_and_preview_are_not_downloaded(self):
        for change in ('wrong_id', 'paid', 'preview', 'split_media'):
            with self.subTest(change=change):
                self.view['bvid'] = 'BV17x411w7KC'
                self.view['rights'] = {}
                self.play['timelength'] = 180000
                self.play['durl'] = self.play['durl'][:1]
                if change == 'wrong_id': self.view['bvid'] = 'BV1111111111'
                if change == 'paid': self.view['rights']['pay'] = 1
                if change == 'preview': self.play['timelength'] = 10000
                if change == 'split_media': self.play['durl'] *= 2
                with self.assertRaises(Failure):
                    self.probe('?p=2')

    def test_invalid_part_does_not_fall_back_to_first_part(self):
        for part in ('0', '99', 'bad'):
            with self.subTest(part=part), self.assertRaises(Failure):
                self.probe('?p=' + part)

    def test_dash_keeps_audio_prefers_h264_and_uses_actual_dimensions(self):
        from bilibili import resolve
        self.play['dash'] = {
            'video': [
                {'baseUrl': 'https://media.bilivideo.com/hevc.m4s', 'codecs': 'hev1', 'height': 288, 'width': 512, 'bandwidth': 200},
                {'baseUrl': 'https://media.bilivideo.com/h264.m4s', 'codecs': 'avc1', 'height': 288, 'width': 512, 'bandwidth': 100}],
            'audio': [{'baseUrl': 'https://media.bilivideo.com/audio.m4s', 'bandwidth': 100}]}
        with patch('media.document', side_effect=self.document):
            plan = resolve(self.url + '?p=2', 2, '288p')
        self.assertEqual(plan['info']['qualities'], [{'label': '288p'}])
        self.assertEqual(plan['streams'], ['https://media.bilivideo.com/h264.m4s', 'https://media.bilivideo.com/audio.m4s'])
        self.play['dash']['audio'][0]['baseUrl'] = 'https://127.0.0.1/audio'
        with patch('media.document', side_effect=self.document), self.assertRaisesRegex(Failure, 'unsupported_media'):
            resolve(self.url, 2, '288p')

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'requires FFmpeg')
    def test_separate_dash_tracks_produce_a_complete_playable_mp4(self):
        video, audio = self.root / 'fixture-video.mp4', self.root / 'fixture-audio.m4a'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=64x64:rate=2',
                        '-t', '1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(video)], check=True)
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440',
                        '-t', '1', '-c:a', 'aac', str(audio)], check=True)
        tracks = ['https://media.bilivideo.com/video', 'https://media.bilivideo.com/audio']
        def response(url, domains, referer):
            return (video if url == tracks[0] else audio).open('rb')
        with patch('worker.bilibili_resolve', return_value={'streams': tracks}), patch('worker.response', side_effect=response):
            self.engine.bilibili_download(self.url, self.root, 2, '')
        probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
                           'stream=codec_name:format=duration', '-of', 'json', str(self.root / 'video.mp4')]))
        self.assertEqual({s['codec_name'] for s in probe['streams']}, {'h264', 'aac'})
        self.assertAlmostEqual(float(probe['format']['duration']), 1, delta=.1)
        self.assertFalse(list(self.root.glob('track-*')))

    def test_shared_media_fetch_keeps_combined_size_and_deadline_limits(self):
        for remaining, deadline, error in [(5, time.monotonic() + 10, 'too_large'), (100, 0, 'timeout')]:
            with self.subTest(error=error), patch('worker.response', return_value=io.BytesIO(b'123456')):
                with self.assertRaisesRegex(Failure, error):
                    self.engine.fetch_media('https://media.bilivideo.com/video', self.root / 'part', self.url, remaining, deadline)
