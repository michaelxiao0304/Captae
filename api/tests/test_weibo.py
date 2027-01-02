import io
import json
import tempfile
import unittest
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from media import Failure
from previews import make_previews
from relay import backend_for_url
from server import Store
from worker import Engine, Worker, source_url


UID, MID, BID = '2896674707', '5376870243634402', 'RwfKgffto'
POST = f'https://weibo.com/{UID}/{MID}'
CDN = 'https://wx4.sinaimg.cn/'


def photo(pid, ext='jpg'):
    return {'pic_id': pid, 'type': 'gif' if ext == 'gif' else 'pic',
            'largest': {'url': f'{CDN}large/{pid}.{ext}', 'width': 1320},
            'original': {'url': f'{CDN}orj1080/{pid}.jpg', 'width': 1080},
            'large': {'url': f'{CDN}orj960/{pid}.jpg'},
            'thumbnail': {'url': f'{CDN}wap180/{pid}.jpg'}}


def status(count=2):
    ids = [str(i) for i in range(count)]
    return {'ok': 1, 'user': {'id': int(UID)}, 'idstr': MID, 'mblogid': BID,
            'pic_num': count, 'pic_ids': ids, 'pic_infos': {i: photo(i) for i in reversed(ids)}}


def messages(post):
    # gallery-dl emits the entire status once before the first URL.
    return json.dumps([[2, post], [3, CDN + 'orj1080/0.jpg', {'extension': 'jpg'}]]).encode()


class Weibo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def probe(self, post, url=POST):
        with patch('worker.run_command', return_value=messages(post)), \
                patch.object(Engine, 'cli_json', side_effect=AssertionError('no video fallback')):
            return Engine().probe(url, self.root)['media']

    def test_direct_and_mobile_share_links_stay_local(self):
        for host, path in [('weibo.com', UID + '/' + MID), ('www.weibo.com', UID + '/' + BID),
                           ('m.weibo.cn', 'detail/' + MID), ('m.weibo.cn', 'status/' + BID)]:
            with self.subTest(host=host):
                url = source_url(f'微博分享 https://{host}/{path}/?from=share#foo。')
                self.assertEqual(url, 'https://weibo.com/' + path)
                self.assertEqual(backend_for_url(url), 'local')
                self.assertEqual(len(self.probe(status(), url)), 2)
        for bad in [POST + '/other', POST.replace('weibo.com', 'weibo.com.invalid'),
                    'https://weibo.com/' + UID, 'https://weibo.com/u/' + UID, 'https://weibo.com/detail/1']:
            with self.assertRaises(Failure):
                source_url(bad)

    def test_all_fifteen_originals_in_post_order_not_gallery_file_order(self):
        data = status(15)
        data['pic_infos']['5'] = photo('5', 'gif')
        data['pic_infos']['6']['type'] = 'livephoto'
        result = self.probe(data)
        self.assertEqual([item['url'] for item in result],
                         [CDN + f'large/{i}.' + ('gif' if i == 5 else 'jpg') for i in range(15)])
        self.assertTrue(all(item['kind'] == 'image' for item in result))

    def test_mixed_post_only_includes_own_pictures(self):
        data = status(0)
        data['mix_media_info'] = {'items': [{'type': 'pic', 'data': photo('a')},
                                             {'type': 'video', 'data': photo('cover')},
                                             {'type': 'pic', 'data': photo('b', 'png')}]}
        self.assertEqual([item['url'] for item in self.probe(data)], [CDN + 'large/a.jpg', CDN + 'large/b.png'])

    def test_preview_uses_small_copy_but_download_preserves_original_bytes(self):
        data = status(1)
        data['pic_infos']['0']['bmiddle'] = {'url': CDN + 'wap360/0.jpg'}
        media = self.probe(data)
        entry = {'n': 1, 'kind': 'image'}
        with patch('previews.response', return_value=io.BytesIO(b'small')) as get:
            make_previews({'media': media}, [entry], POST, self.root,
                          lambda args, *_: Path(args[-1]).write_bytes(b'preview'))
            self.assertEqual(get.call_args.args[0], CDN + 'wap360/0.jpg')
        self.assertEqual(entry['preview'], 'image')
        original = bytes.fromhex('ffd8ff') + b'full-size-original'
        probe = b'{"streams":[{"codec_name":"mjpeg","width":3726,"height":8064}]}'
        stream = io.BytesIO(original)
        stream.geturl = lambda: CDN + 'large/0.jpg?signature=abc'
        with patch('worker.response', return_value=stream) as get, \
                patch('worker.run_command', return_value=probe) as command:
            result, = Engine().album(POST, self.root, media, 1)
            self.assertEqual(get.call_args.args[0], CDN + 'large/0.jpg')
            self.assertEqual((self.root / result['name']).read_bytes(), original)
            command.assert_called_once()

    def test_cdn_redirect_to_a_smaller_version_is_not_delivered_as_original(self):
        stream = io.BytesIO(b'resized')
        stream.geturl = lambda: CDN + 'orj1080/0.jpg'
        with patch('worker.response', return_value=stream), self.assertRaisesRegex(Failure, 'unsupported_media'):
            Engine.fetch_media(CDN + 'large/0.jpg', self.root / 'file', POST, 100, monotonic() + 10)

    def test_no_image_post_or_untrusted_metadata_does_not_trigger_other_readers(self):
        for records, reason in [([], 'no_media'), ([[3, CDN + 'large/0.jpg', {}]], 'no_media'),
                                ([[-1, 'Login required']], 'need_login'),
                                ([[2, {'ok': 1, 'idstr': MID, 'user': {'id': UID},
                                       'mix_media_info': {'items': [None]}}]], 'unavailable')]:
            with self.subTest(reason=reason), patch('worker.run_command', return_value=json.dumps(records)), \
                    self.assertRaisesRegex(Failure, reason):
                Engine().probe(POST, self.root)

    def test_mismatch_reposts_and_missing_originals_are_not_downloadable(self):
        for extra in [{'ok': 0}, {'idstr': 'some-other-post'}, {'user': {'id': 1}},
                      {'retweeted_status': status()}, {'pic_num': 3}, {'count': 1}, {'pic_ids': ['0', '1', '2']}]:
            with self.subTest(fields=list(extra)), self.assertRaises(Failure):
                self.probe({**status(), **extra})
        for src in [None, CDN + 'orj1080/1.jpg', CDN + 'large/1.mp4', 'https://sinaimg.cn.bad.test/large/1.jpg']:
            data = status()
            data['pic_infos']['1']['largest'] = {'url': src}
            with self.subTest(src=src), self.assertRaisesRegex(Failure, 'unsupported_media'):
                self.probe(data)

    def test_video_only_and_excessive_albums_release_token_and_do_not_relay(self):
        self.assertEqual(len(self.probe(status(48))), 48)
        with self.assertRaisesRegex(Failure, 'too_large'):
            self.probe(status(49))
        store = Store(self.root, routing=True)
        store.billing.set_enabled(True)
        token = store.billing.issue(1, 'test')[0]['token']
        owner = 'web:weibo-test'
        for count, error in [(0, 'no_media'), (49, 'too_large'), (2, '')]:
            store.create(owner, {'text': POST, 'requestId': f'weibo-test-{count}', 'accessToken': token})
            self.assertIsNone(store.claim('aws'))
            data = {**status(count), 'page_info': {'page_pic': photo('cover')}}
            with patch('worker.run_command', return_value=messages(data)), patch('worker.make_previews'):
                Worker(store, Engine()).step()
            parsed = store.list_jobs(owner)[0]
            self.assertEqual(parsed['error'], error)
            self.assertEqual(store.billing.tokens()[0]['state'], 'available' if error else 'used')
            self.assertNotIn('sinaimg.cn', json.dumps(parsed))

    def test_no_lossy_transcoding_if_cdn_returns_an_unexpected_format(self):
        def fetch(url, target, *args):
            return target.write_bytes(b'RIFF1234WEBP')
        probe = b'{"streams":[{"codec_name":"webp","width":100,"height":100}]}'
        with patch.object(Engine, 'fetch_media', side_effect=fetch), patch('worker.run_command', return_value=probe), \
                self.assertRaisesRegex(Failure, 'unsupported_media'):
            Engine().album(POST, self.root, [{'kind': 'image', 'url': CDN + 'large/0.jpg'}], 1)
