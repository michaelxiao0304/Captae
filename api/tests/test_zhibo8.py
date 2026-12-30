"""Web-only Zhibo8 short videos. No real requests in these tests."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from media import Failure
from server import Store
from worker import Engine, Worker, source_url


PATH = '/zuqiu/2026/1230-pt1297279-svideo.htm'
URL = 'https://m.zhibo8.com' + PATH
SHARE = URL + '?able=1798651021'
FILE = '5001834834358311179'
PLAYER = f'https://vodjzhs.duoduocdn.com/vod-player/1251542705/{FILE}/tcplayer/console/vod-player.html?width=960&height=540'
INFO = f'https://playvideo.qcloud.com/getplayinfo/v4/1251542705/{FILE}'
CDN = f'https://1251542705.vod2.myqcloud.com/abc/813bdd3f{FILE}/'
PAGE = f"""<title>Goals &amp; assists</title>
<script>var jsondata = {{
  video_url:'{PLAYER}',
  url:'{PATH}',
  poster:'https://example.invalid/poster.jpg'
}};</script>"""


def track(pixels, name, **fields):
    return dict(width=pixels, height=pixels*16//9, size=100, url=CDN.replace('https:', 'http:') + name, **fields)


def playback():
    return {'code': 0, 'coverInfo': {'coverUrl': CDN + 'cover.jpg'}, 'videoInfo': {
        'sourceVideo': track(1080, 'original.mp4'),
        'transcodeList': [track(540, 'low.mp4'), track(720, 'mid.mp4'), track(1080, 'other.mp4')]}}


class Zhibo8(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root, routing=True)
        self.payload = {'requestId': 'zhibo8-123', 'text': '直播吧 ' + SHARE + '，分享'}
        self.page, self.info = PAGE, playback()
        self.calls = []

        def response(url, *args, **kwargs):
            self.calls.append(url)
            data = {URL: self.page, INFO: json.dumps(self.info)}[url]
            stream = io.BytesIO(data.encode())
            stream.geturl = lambda: url
            return stream

        self.enterContext(patch('media.response', response))

    def probe(self):
        return Engine().probe(URL, self.root)

    def test_web_only_local_routing_and_quality_selection(self):
        jid = self.store.create('web:browser', self.payload)['id']
        with self.store.connect() as db:
            row = self.store.get(db, jid, 'web:browser')
            self.assertEqual((row['backend'], row['url'], row['relay_owner']), ('local', URL, ''))
        engine = Engine()
        worker = Worker(self.store, engine)
        with patch('worker.make_previews'):
            self.assertTrue(worker.step('probe'))
        [job] = self.store.list_jobs('web:browser')
        self.assertEqual(self.calls, [URL, INFO])
        self.assertEqual(job['title'], 'Goals & assists')
        self.assertEqual(job['entries'], [{'n': 1, 'kind': 'video', 'qualities': ['1080p', '720p', '540p']}])
        self.assertNotIn('myqcloud', json.dumps(job))
        self.assertNotIn(FILE, json.dumps(job))
        self.store.select('web:browser', jid, {'entries': [1], 'quality': '720p'})
        with patch.object(engine, 'video_streams', side_effect=lambda _, path, streams:
                          (path / 'video.mp4').write_bytes(b'video')) as fetch:
            self.assertTrue(worker.step('download'))
        self.assertEqual(fetch.call_args.args[2], [CDN + 'mid.mp4'])
        self.assertEqual(self.store.list_jobs('web:browser')[0]['state'], 'ready')

    def test_mini_program_and_redirects_cannot_opt_in(self):
        for owner in ['wx-openid', 'job:' + 'a'*32]:
            with self.assertRaisesRegex(Failure, 'unsupported'):
                self.store.create(owner, {**self.payload, 'web': True, 'overseasConsent': True})
            self.assertFalse(self.store.list_jobs(owner))
        with self.assertRaisesRegex(Failure, 'unsupported'):
            source_url(SHARE)

    def test_hevc_is_converted_with_bounded_buffers_and_avc_is_copied(self):
        for codec, expected in [('hevc', 'libx264'), ('h264', 'copy')]:
            stream = {'codec_type': 'video', 'codec_name': codec, 'pix_fmt': 'yuv420p',
                      'width': 720, 'height': 1280}

            def run(args, *_):
                if args[0] == 'ffprobe':
                    return json.dumps({'streams': [stream, {'codec_type': 'audio', 'codec_name': 'aac'}]})
                Path(args[-1]).write_bytes(b'mp4')

            with self.subTest(codec=codec), patch.object(Engine, 'fetch_media', return_value=20), \
                    patch('worker.run_command', side_effect=run) as cmd:
                Engine().video_streams(URL, self.root, [CDN + 'mid.mp4'])
                args = cmd.call_args.args[0]
                self.assertEqual(args[args.index('-c:v')+1], expected)
                self.assertEqual(args[args.index('-c:a')+1], 'copy')
                if expected == 'libx264':
                    self.assertIn('-threads', args[:args.index('-i')])
                    self.assertIn('-threads:v', args[args.index('-i'):])
                    self.assertIn('veryfast', args)
                    self.assertIn('rc-lookahead=3:sync-lookahead=0', args)
                else:
                    self.assertNotIn('-preset', args)

    def test_only_short_video_paths_and_official_host(self):
        for bad in (URL.replace('com/', 'com.invalid/'), URL.replace('m.', 'www.'),
                    URL.replace('svideo', 'live'), URL + '/other', PLAYER, CDN + 'video.mp4'):
            with self.subTest(bad=bad), self.assertRaisesRegex(Failure, 'unsupported'):
                self.store.create('web:browser', {**self.payload, 'text': bad})

    def test_original_wins_ties_and_landscape_uses_short_side(self):
        v = self.info['videoInfo']['sourceVideo']
        v['width'], v['height'] = v['height'], v['width']
        [item] = self.probe()['media']
        self.assertEqual(item['url'], CDN + 'original.mp4')
        self.assertEqual(item['variants']['1080p'], [item['url']])
        self.assertEqual(item['thumbnail'], CDN + 'cover.jpg')

    def test_no_cover_or_unrelated_player_substitution(self):
        for page in (PAGE.replace(PATH, '/other.htm'), PAGE.replace(PLAYER, ''),
                     PAGE.replace('vodjzhs.duoduocdn.com', 'example.org'), PAGE.replace('1251542705', '123')):
            self.calls.clear()
            self.page = page
            with self.assertRaises(Failure):
                self.probe()
            self.assertEqual(self.calls, [URL])

    def test_filter_invalid_variants_and_limits(self):
        info = self.info['videoInfo']
        info['sourceVideo']['size'] = 200 * 1024**2
        info['transcodeList'] = [None, track(540, 'ok.mp4'), track(720, 'index.m3u8'), track(2160, 'large.mp4'),
                                 track(1080, 'locked.mp4', encryptType='SimpleAES'),
                                 dict(track(720, 'sub.mp4'), url=CDN.replace('https://', 'https://sub.') + 'sub.mp4'),
                                 dict(track(720, 'bad.mp4'), url='https://example.org/video.mp4')]
        self.assertEqual(self.probe()['media'][0]['variants'], {'540p': [CDN + 'ok.mp4']})
        info['transcodeList'].clear()
        with self.assertRaisesRegex(Failure, 'too_large'):
            self.probe()

    def test_failed_playback_does_not_return_media(self):
        self.info['code'] = 1001
        with self.assertRaisesRegex(Failure, 'unavailable'):
            self.probe()
        self.info = {'code': 0, 'videoInfo': {}, 'coverInfo': {'coverUrl': CDN + 'cover.jpg'}}
        with self.assertRaisesRegex(Failure, 'no_media'):
            self.probe()
