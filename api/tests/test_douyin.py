import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

from media import CDNS, DOUYIN_VIDEO, Failure, Redirects, safe_remote
from relay import backend_for_url
from server import Store
from worker import Engine, Worker, resolve_short, source_url


VIDEO_ID = '7720619038708090105'
NOTE_ID = '7717352703734666682'
VIDEO = 'https://www.douyin.com/video/' + VIDEO_ID
NOTE = 'https://www.douyin.com/note/' + NOTE_ID
SHARE_PLAY = 'https://aweme.snssdk.com/aweme/v1/playwm/?video_id=example&ratio=720p&line=0'
PLAY = 'https://aweme.snssdk.com/aweme/v1/play/?video_id=example&ratio=720p&line=0'
PHOTO = 'https://p26-sign.douyinpic.com/example.jpeg?x-signature=a%2Bb'
STAMPED = 'https://p26-sign.douyinpic.com/example~tplv-dy-water-v2:author:990:1760.jpeg?x-signature=a%2Bb'


def page(kind, items, status=0):
    payload = {'videoInfoRes': {'status_code': status, 'item_list': items}}
    state = {'loaderData': {kind + '_(id)/page': payload}}
    return '<script>window._ROUTER_DATA = ' + json.dumps(state) + ';</script>'


class Douyin(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.video = {'play_addr': {'url_list': [SHARE_PLAY]}, 'cover': {'url_list': [PHOTO]}}

    def test_short_links_and_public_posts_stay_local(self):
        for code, path, post in [('ZkUSG4aJ8Dw', 'video/' + VIDEO_ID, VIDEO),
                                 ('Ya6Y-zXFosA', 'note/' + NOTE_ID, NOTE)]:
            short = 'https://v.douyin.com/' + code + '/'
            landing = 'https://www.iesdouyin.com/share/' + path + '/?from_ssr=1&did=tracking'
            with self.subTest(code=code), patch('worker.build_opener') as opener:
                opener.return_value.open.side_effect = HTTPError(short, 302, '', {'Location': landing}, io.BytesIO())
                value = source_url('2.33 复制打开抖音，看看【作者的作品】 # AI ' + short + ' 06/07 AGV:/')
                self.assertEqual(backend_for_url(value), 'local')
                self.assertEqual(resolve_short(value), post)
                self.assertEqual(opener.return_value.open.call_args.args[0].full_url, short)
                for link in [post + '/?previous_page=1', landing]:
                    self.assertEqual(backend_for_url(link), 'local')
                    self.assertEqual(source_url(link), post)
                    self.assertEqual(backend_for_url(source_url(link)), 'local')

    def test_invalid_or_cross_platform_redirect_never_fetched(self):
        short = 'https://v.douyin.com/Ya6Y-zXFosA/'
        for target in ['https://v.douyin.com.evil.test/abc/', 'https://v.douyin.com@evil.test/abc/',
                       'https://www.douyin.com/user/123', 'https://live.douyin.com/123',
                       'https://www.douyin.com/video/invalid', 'https://www.douyin.com:444/note/123']:
            with self.subTest(target=target), self.assertRaises(Failure):
                source_url(target)
        for target in ['https://127.0.0.1/private', 'https://www.instagram.com/p/other', 'https://b23.tv/abc']:
            with self.subTest(target=target), patch('worker.build_opener') as opener:
                opener.return_value.open.side_effect = HTTPError(short, 302, '', {'Location': target}, io.BytesIO())
                with self.assertRaises(Failure):
                    resolve_short(source_url(short))
                opener.return_value.open.assert_called_once()

    def probe(self, url, html):
        with patch('media.document', return_value=html), patch('media.response', side_effect=Failure('network')), \
                patch('worker.run_command', side_effect=Failure('unsupported')):
            return Engine().probe(url, self.root)

    def test_real_dimensions_drive_default_and_manual_downloads(self):
        item = dict(aweme_id=VIDEO_ID, video=dict(self.video, width=1920, height=1080, bit_rate=[]))
        def probe_video(url, *_):
            ratio = parse_qs(urlsplit(url).query)['ratio'][0]
            return {'1080p': 1080, '720p': 720, '540p': 576}[ratio], b'prefix', False

        store = Store(self.root, routing=True)
        worker = Worker(store, Engine())
        for quality, expected in [('', '1080p'), ('720p', '720p'), ('576p', '540p')]:
            owner = 'web:quality-' + expected
            job = store.create(owner, {'text': VIDEO, 'requestId': 'quality-' + expected})
            with patch('media.document', return_value=page('video', [item])), patch('worker.make_previews'), \
                    patch('douyin.probe_video', side_effect=probe_video):
                self.assertTrue(worker.step())
            result = store.list_jobs(owner)[0]
            labels = ['1080p', '720p', '576p']
            self.assertEqual([q['label'] for q in result['qualities']], labels)
            self.assertEqual(result['entries'][0]['qualities'], labels)
            self.assertNotIn('snssdk', json.dumps(result))
            with self.assertRaisesRegex(Failure, 'bad_selection'):
                store.select(owner, job['id'], {'entries': [1], 'quality': '540p'})
            store.select(owner, job['id'], {'entries': [1], 'quality': quality})
            def fetch(url, target, *_):
                self.assertEqual(url, PLAY.replace('720p', expected))
                target.write_bytes(b'test')
                return 4
            def convert(src, _, dst, *, low_memory=False):
                self.assertFalse(low_memory)
                src.rename(dst)
            with patch.object(worker.engine, 'fetch_media', side_effect=fetch), \
                    patch.object(worker.engine, 'compatible_video', side_effect=convert):
                self.assertTrue(worker.step())
            self.assertEqual(store.list_jobs(owner)[0]['state'], 'ready')

    def test_duplicate_resolutions_keep_original_and_skip_unavailable_alternates(self):
        def measure(url, *_):
            return None if '540p' in url else (720, b'prefix', True)
        with patch('media.document', return_value=page('video', [dict(aweme_id=VIDEO_ID, video=self.video)])), \
                patch('douyin.probe_video', side_effect=measure):
            source = Engine().probe(VIDEO, self.root)['media'][0]
        self.assertEqual(source['variants'], {'720p': [PLAY]})

    def test_signed_or_cdn_sources_are_never_rewritten_to_discover_resolutions(self):
        for url in [PLAY + '&signature=opaque%2B', PLAY + '&ratio=540p', PLAY.replace('720p', 'opaque%2B'),
                    'https://v5.douyinvod.com/a.mp4?ratio=720p']:
            item = dict(aweme_id=VIDEO_ID, video={'play_addr': {'url_list': [url]}})
            with patch('media.document', return_value=page('video', [item])), \
                    patch('douyin.probe_video', return_value=(720, b'prefix', True)) as measured:
                source = Engine().probe(VIDEO, self.root)['media'][0]
            self.assertEqual([call.args[0] for call in measured.call_args_list], [url])
            self.assertEqual(source['variants'], {'720p': [url]})

    def portrait_video(self):
        return subprocess.check_output(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=s=360x640',
                                        '-frames:v', '1', '-c:v', 'libx264', '-movflags', 'frag_keyframe+empty_moov',
                                        '-f', 'mp4', 'pipe:1'])

    def test_bounded_mp4_probe_handles_portrait_corruption_and_oversize(self):
        video = self.portrait_video()
        for data, size, expected in [(video, len(video), ['360p']), (video, 300 << 20, []), (b'bad', 3, [])]:
            def stream(*args, **kwargs):
                response = io.BytesIO(data)
                response.headers = {'Content-Length': str(size)}
                return response
            item = dict(aweme_id=VIDEO_ID, video=self.video)
            with patch('media.document', return_value=page('video', [item])), patch('media.response', side_effect=stream):
                source = Engine().probe(VIDEO, self.root)['media'][0]
            self.assertEqual(list(source.get('variants', {})), expected)
            self.assertEqual(source['url'], PLAY)

    def test_worker_uses_probe_for_first_frame_without_another_request(self):
        video = self.portrait_video()
        def stream(*args, **kwargs):
            response = io.BytesIO(video)
            response.headers = {'Content-Length': str(len(video))}
            return response
        store = Store(self.root, routing=True)
        job = store.create('web:preview', {'text': VIDEO, 'requestId': 'preview-test'})
        item = dict(aweme_id=VIDEO_ID, video=self.video)
        with patch('media.document', return_value=page('video', [item])), \
                patch('media.response', side_effect=stream) as probes, \
                patch('previews.response', side_effect=Failure('network')) as extra:
            self.assertTrue(Worker(store, Engine()).step())
        self.assertEqual(probes.call_count, 3)
        extra.assert_not_called()
        result = store.list_jobs('web:preview')[0]
        self.assertEqual(result['state'], 'select')
        self.assertEqual(result['entries'][0]['preview'], 'frame')
        self.assertEqual(result['entries'][0]['qualities'], ['360p'])
        self.assertNotIn('_preview', json.dumps(result))
        self.assertEqual([p.name for p in (self.root / job['id']).iterdir()], ['preview-1.jpg'])

    def test_video_uses_post_id_excludes_cover_and_recommendations(self):
        items = [{'aweme_id': '999', 'video': {'play_addr': {'url_list': [PLAY + '9']}}},
                 {'aweme_id': VIDEO_ID, 'video': self.video, 'images': None}]
        info = self.probe(VIDEO, page('video', items))
        self.assertEqual(info['media'], [{'kind': 'video', 'url': PLAY, 'thumbnail': PHOTO}])
        cdn = 'https://v5-coldy.douyinvod.com/video.mp4'
        self.assertEqual(safe_remote(cdn, CDNS['douyin.com']), cdn)
        with self.assertRaises(Failure):
            safe_remote('https://douyinvod.com.example.org/video.mp4', CDNS['douyin.com'])

    def test_video_edge_redirect_allowed_only_from_douyin_cdn(self):
        source = Request('https://v13-cold.douyinvod.com/video.mp4')
        edge = 'https://node.free-lbv13.idouyinvod.com/video.mp4?sig=a%2Bb'
        for domains in (DOUYIN_VIDEO, CDNS['douyin.com']):
            redirect = Redirects(domains).redirect_request
            self.assertEqual(redirect(source, None, 302, '', {}, edge).full_url, edge)
            with self.assertRaises(Failure):
                safe_remote(edge, domains)
            for origin in (Request(PLAY), Request(PHOTO), Request('https://notdouyinvod.com/video')):
                with self.assertRaises(Failure):
                    redirect(origin, None, 302, '', {}, edge)
            for target in (edge.replace('.com/', '.com.example.org/'), edge.replace('.com/', '.com:444/'),
                           edge.replace('.com/', '.com@evil.test/'), 'https://127.0.0.1/private'):
                with self.assertRaises(Failure):
                    redirect(source, None, 302, '', {}, target)
        with self.assertRaises(Failure):
            Redirects(CDNS['instagram.com']).redirect_request(source, None, 302, '', {}, edge)

    def test_playback_changes_only_the_share_endpoint_preserving_signed_query(self):
        query = '&signature=playwm%2F%2B%3D&empty=&line=1'
        self.video['play_addr']['url_list'] = [SHARE_PLAY + query]
        self.video['download_addr'] = {'url_list': [SHARE_PLAY]}
        info = self.probe(VIDEO, page('video', [{'aweme_id': VIDEO_ID, 'video': self.video}]))
        self.assertEqual(info['media'][0]['url'], PLAY + query)

    def test_direct_playback_preferred_and_cdn_signature_untouched(self):
        cdn = 'https://v5-coldy.douyinvod.com/playwm/movie.mp4?sig=playwm%2B'
        self.video['play_addr']['url_list'] = [SHARE_PLAY, 'https://evil.test/a.mp4', cdn]
        info = self.probe(VIDEO, page('video', [{'aweme_id': VIDEO_ID, 'video': self.video}]))
        self.assertEqual(info['media'][0]['url'], cdn)

    def test_alternate_play_addr_list_keeps_playable_videos(self):
        self.video['play_addr'] = {'download_url_list': [SHARE_PLAY.replace('playwm/', 'playwm')]}
        info = self.probe(VIDEO, page('video', [{'aweme_id': VIDEO_ID, 'video': self.video}]))
        self.assertEqual(info['media'][0]['url'], PLAY)

    def test_share_endpoint_needs_video_id_and_download_permission(self):
        for flag in ('is_private', 'prevent_download', 'is_preview'):
            item = {'aweme_id': VIDEO_ID, 'video': self.video, flag: True}
            with self.subTest(flag=flag), self.assertRaisesRegex(Failure, 'need_login'):
                self.probe(VIDEO, page('video', [item]))
        self.video['play_addr']['url_list'] = [SHARE_PLAY.split('?')[0] + '?video_id=&ratio=720p']
        with self.assertRaisesRegex(Failure, 'no_media'):
            self.probe(VIDEO, page('video', [{'aweme_id': VIDEO_ID, 'video': self.video}]))

    def test_note_preserves_all_photos_without_audio_or_synthetic_video(self):
        photos = [PHOTO + '&n=' + str(n) for n in range(12)]
        images = [{'url_list': [p.replace('.jpeg', '.webp'), p], 'download_url_list': [PHOTO]} for p in photos]
        item = {'aweme_id': NOTE_ID, 'images': images, 'music': {'play_url': PLAY}, 'video': self.video,
                'risk_infos': {'warn': True, 'reflow_unplayable': 0}}
        info = self.probe(NOTE, page('note', [item]))
        self.assertEqual(info['media'], [{'kind': 'image', 'url': p} for p in photos])

    def test_invalid_optional_cover_never_hides_a_playable_video(self):
        video = {**self.video, 'cover': {'url_list': ['https://evil.test/cover.jpg']}}
        info = self.probe(VIDEO, page('video', [{'aweme_id': VIDEO_ID, 'video': video}]))
        self.assertEqual(info['media'], [{'kind': 'video', 'url': PLAY}])

    def test_image_variants_remain_on_trusted_hosts(self):
        webp = PHOTO.replace('.jpeg', '.webp')
        images = [{'url_list': ['https://evil.test/a.jpg', webp]}, {'download_url_list': [PHOTO]}]
        info = self.probe(NOTE, page('note', [{'aweme_id': NOTE_ID, 'images': images}]))
        self.assertEqual(info['media'], [{'kind': 'image', 'url': webp}, {'kind': 'image', 'url': PHOTO}])

    def test_clean_photo_takes_priority_over_stamped_jpeg_in_both_lists(self):
        webp = PHOTO.replace('.jpeg', '~tplv-dy-aweme-images:q75.webp')
        images = [{'url_list': [STAMPED, webp], 'download_url_list': [STAMPED]},
                  {'url_list': [STAMPED], 'download_url_list': [STAMPED, PHOTO]},
                  {'url_list': [PHOTO], 'download_url_list': [STAMPED]}]
        info = self.probe(NOTE, page('note', [{'aweme_id': NOTE_ID, 'images': images}]))
        self.assertEqual([m['url'] for m in info['media']], [webp, PHOTO, PHOTO])

    def test_watermarked_only_photo_never_yields_a_partial_or_stamped_gallery(self):
        for key in ('url_list', 'download_url_list'):
            images = [{'url_list': [PHOTO]}, {key: [STAMPED, STAMPED.replace('~', '%7E')]}]
            with self.subTest(key=key), self.assertRaisesRegex(Failure, 'unsupported_media'):
                self.probe(NOTE, page('note', [{'aweme_id': NOTE_ID, 'images': images}]))

    def test_incomplete_note_or_empty_post_never_uses_background_video(self):
        for images in (None, [], [{'url_list': [PHOTO]}, {}], [{'url_list': ['https://evil.test/1.jpg']}]):
            item = {'aweme_id': NOTE_ID, 'images': images, 'video': self.video}
            with self.subTest(images=images), self.assertRaisesRegex(Failure, 'no_media|unsupported_media'):
                self.probe(NOTE, page('note', [item]))

    def test_wrong_post_and_unavailable_or_malformed_data_fail_closed(self):
        valid = {'aweme_id': VIDEO_ID, 'video': self.video}
        for html in ['<script>window._ROUTER_DATA = broken</script>', '<html></html>',
                     page('video', [valid], status=1), page('video', [{**valid, 'aweme_id': '999'}]),
                     page('video', [{**valid, 'risk_infos': {'reflow_unplayable': 1}}]),
                     page('video', [{**valid, 'is_preview': True}]),
                     page('video', [{**valid, 'video': {'cover': {'url_list': [PHOTO]}}}]),
                     page('video', [{**valid, 'video': {'play_addr': {'url_list': ['https://evil.test/a.mp4']}}}])]:
            with self.subTest(html=html), self.assertRaisesRegex(Failure, 'unavailable|no_media|unsupported_media|need_login'):
                self.probe(VIDEO, html)

    def test_aliyun_worker_claims_both_phases_and_keeps_origin_urls_private(self):
        store = Store(self.root, routing=True)
        owner = 'web:douyin-fixture'
        job = store.create(owner, {'text': NOTE, 'requestId': 'douyin-fixture'})
        worker = Worker(store, Engine())
        item = {'aweme_id': NOTE_ID, 'images': [{'url_list': [PHOTO]}]}
        with patch('media.document', return_value=page('note', [item])), patch('worker.make_previews'):
            self.assertIsNone(store.claim('aws'))
            self.assertTrue(worker.step())
        parsed = store.list_jobs(owner)[0]
        self.assertEqual(parsed['entries'], [{'n': 1, 'kind': 'image'}])
        self.assertNotIn('douyinpic.com', json.dumps(parsed))
        store.select(owner, job['id'], {'entries': [1]})
        self.assertIsNone(store.claim('aws'))
        with patch.object(worker.engine, 'album', side_effect=Failure('network')):
            worker.step()
        self.assertEqual(store.list_jobs(owner)[0]['downloadErrors'], {'1': 'network'})

    def test_blank_note_and_oversized_gallery_release_the_same_test_token(self):
        store = Store(self.root, routing=True)
        store.billing.set_enabled(True)
        token = store.billing.issue(1, 'test')[0]['token']
        owner = 'web:douyin-test'
        for count, error in [(0, 'no_media'), (49, 'too_large'), (2, '')]:
            store.create(owner, {'text': NOTE, 'requestId': f'douyin-note-{count}', 'accessToken': token})
            item = {'aweme_id': NOTE_ID, 'images': [{'url_list': [PHOTO]}] * count, 'video': self.video}
            with patch('media.document', return_value=page('note', [item])), patch('worker.make_previews'):
                Worker(store, Engine()).step()
            self.assertEqual(store.list_jobs(owner)[0]['error'], error)
            self.assertEqual(store.billing.tokens()[0]['state'], 'available' if error else 'used')
