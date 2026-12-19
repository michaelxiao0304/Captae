"""The CLI's image-post fallback does not establish that the user must log in."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from media import Failure
from server import Store
from worker import Engine, Worker, command_error, resolve_short


NOTE = 'https://www.xiaohongshu.com/explore/' + 'a' * 24
IMAGE_04 = {'code': 'unsupported', 'fail': {'reason': 'image_post'}}
IMAGE_05 = {'code': 'need_login', 'fail': {
    'raw': 'xiaohongshu image note needs sign-in in Captae: No video formats found!'}}


def failed_cli(result):
    def run(args, *, stdout, **kwargs):
        stdout.write(json.dumps(result).encode())
        return Mock(returncode=1, poll=Mock(return_value=1))
    return patch('worker.subprocess.Popen', side_effect=run)


class XiaohongshuErrors(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = Engine()

    def error(self, result, page_error=None, url=NOTE):
        with patch('worker.public_album', return_value=[], side_effect=page_error), failed_cli(result), \
                self.assertRaises(Failure) as caught:
            self.engine.probe(url, self.root)
        return caught.exception.code

    def test_image_hint_is_not_a_login_challenge(self):
        for result in (IMAGE_04, IMAGE_05):
            with self.subTest(result=result):
                self.assertEqual(self.error(result), 'xhs_images_unavailable')
                for code in ('unavailable', 'blocked', 'need_verify', 'need_login', 'rate_limited',
                             'network', 'timeout', 'too_large'):
                    self.assertEqual(self.error(result, Failure(code)), code)

    def test_actual_login_and_other_sites_are_unchanged(self):
        for fail in ({'raw': 'Login required'}, {'raw': None}, {}, None):
            self.assertEqual(self.error({'code': 'need_login', 'fail': fail}), 'need_login')
        self.assertEqual(self.error(IMAGE_05, url='https://www.threads.com/@example/post/123'), 'need_login')
        self.assertEqual(self.error({'code': 'unsupported'}), 'unsupported')
        self.assertEqual(self.error({'code': 'need_verify'}), 'need_verify')

    def test_image_hint_does_not_hide_a_video_read_from_the_share_page(self):
        video = [{'kind': 'video', 'url': 'https://example.xhscdn.com/video.mp4'}]
        for result in (IMAGE_04, IMAGE_05):
            with patch('worker.public_album', return_value=video), failed_cli(result):
                self.assertEqual(self.engine.probe(NOTE, self.root)['media'], video)

    def test_only_probes_with_specific_evidence_get_the_image_hint(self):
        probe = ['captae', 'probe', NOTE]
        for raw in ('No video formats found!', 'sign-in in Captae', 42):
            self.assertEqual(self.error({'code': 'need_login', 'fail': {'raw': raw}}), 'need_login')
        self.assertEqual(command_error(['captae', 'download', NOTE], json.dumps(IMAGE_05), 'unknown'),
                         'need_login')
        for payload in ('invalid', '[]', '{"code": 1}', '{"code": "raw error message"}'):
            self.assertEqual(command_error(probe, payload, 'download_failed'), 'download_failed')
        self.assertEqual(command_error(probe, '{"items":[{"error":{"code":"geo"}}]}', 'unknown'), 'geo')

    def test_actual_page_http_status_takes_priority_over_image_hint(self):
        for status, code in ((401, 'need_login'), (403, 'blocked'), (404, 'unavailable'),
                             (410, 'unavailable'), (429, 'rate_limited'), (503, 'network')):
            for result in (IMAGE_04, IMAGE_05):
                with self.subTest(status=status, cli=result['code']), patch('media.build_opener') as opener, \
                        failed_cli(result), self.assertRaises(Failure) as caught:
                    opener.return_value.open.side_effect = HTTPError(NOTE, status, '', {}, io.BytesIO())
                    self.engine.probe(NOTE, self.root)
                self.assertEqual(caught.exception.code, code)

    def test_short_link_http_errors_and_redirects(self):
        url = 'https://xhslink.com/o/Example'
        for status, path, expected in [(401, '', 'need_login'), (403, '', 'blocked'), (429, '', 'rate_limited'),
                                       (404, '', 'unavailable'), (502, '', 'network'),
                                       (302, '/login', 'need_login'), (302, '/404', 'unavailable')]:
            headers = {'Location': 'https://www.xiaohongshu.com' + path} if path else {}
            with self.subTest(status=status, path=path), patch('worker.build_opener') as opener:
                opener.return_value.open.side_effect = HTTPError(url, status, '', headers, io.BytesIO())
                with self.assertRaises(Failure) as caught:
                    resolve_short(url)
                self.assertEqual(caught.exception.code, expected)

    def test_untrusted_redirect_cannot_claim_login_or_redirect_to_another_site(self):
        short = 'https://xhslink.cn/o/Example'
        for target in ('https://xiaohongshu.com.example.org/login', 'https://www.xiaohongshu.com@invalid.test/404',
                       'https://x.com/demo/status/123'):
            with self.subTest(target=target), patch('worker.build_opener') as opener:
                request = opener.return_value.open
                request.side_effect = HTTPError(short, 302, '', {'Location': target}, io.BytesIO())
                with self.assertRaises(Failure) as caught:
                    resolve_short(short)
                self.assertEqual(caught.exception.code, 'unsupported_media')
                request.assert_called_once()

    def test_image_failure_exposes_no_files_or_internal_details_and_releases_token(self):
        store = Store(self.root)
        store.billing.set_enabled(True)
        token = store.billing.issue(1, '')[0]['token']
        store.create('web:owner', {'text': NOTE, 'requestId': 'xhs-read-01', 'accessToken': token})
        with patch('worker.public_album', return_value=[]), failed_cli(IMAGE_05):
            self.assertTrue(Worker(store, self.engine).step())
        job, = store.list_jobs('web:owner')
        self.assertEqual((job['state'], job['error']), ('failed', 'xhs_images_unavailable'))
        self.assertFalse(job.get('entries') or job.get('files'))
        self.assertNotIn('sign-in', json.dumps(job))
        self.assertEqual(store.billing.tokens()[0]['state'], 'available')
