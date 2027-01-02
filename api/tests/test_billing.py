import concurrent.futures
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from server import Store, Application
from worker import Failure

CHOICES = json.dumps({'entries': [{'n': 0, 'kind': 'video', 'preview': 'image'}], 'qualities': []})

class BillingFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name))
        self.billing = self.store.billing
        self.billing.set_enabled(True)

    def create(self, owner='web:alice', token='', request='request-0001'):
        return self.store.create(owner, {'text': 'https://x.com/jack/status/20', 'requestId': request, 'accessToken': token})

    def expect_failure(self, code, fn):
        with self.assertRaises(Failure) as caught: fn()
        self.assertEqual(caught.exception.code, code)

    def test_no_token_cannot_create_or_client_override_fee(self):
        self.expect_failure('token_required', lambda: self.create())
        self.expect_failure('token_required', lambda: self.store.create('web:alice', {
            'text': 'https://x.com/jack/status/20', 'requestId': 'override-123', 'billing': 'free', 'granted': True}))

    def test_consumed_by_probe_without_download_and_retry_is_idempotent(self):
        token = self.billing.issue(1, 'test')[0]['token']
        job = self.create(token=token)
        self.assertEqual(self.create(token=token)['id'], job['id'])
        self.store.update(job['id'], state='select', choices=CHOICES)
        self.store.update(job['id'], state='select', choices=CHOICES)
        self.assertEqual(self.billing.tokens()[0]['state'], 'used')
        self.expect_failure('token_invalid', lambda: self.create(token=token, request='request-0002'))
        self.assertEqual(self.store.select('web:alice', job['id'], {})['state'], 'download_queued')

    def test_empty_or_failed_probe_releases_token_but_keeps_owner_binding(self):
        token = self.billing.issue(1, '')[0]['token']
        job = self.create(token=token)
        self.store.update(job['id'], state='failed', error='no_media')
        self.assertEqual(self.billing.tokens()[0]['state'], 'available')
        self.expect_failure('token_invalid', lambda: self.create('web:bob', token, 'request-0002'))
        self.create(token=token, request='request-0003')

    def test_parallel_token_reservations_only_one_succeeds(self):
        token = self.billing.issue(1, '')[0]['token']
        def create(i):
            try: return self.create(token=token, request=f'request-{i:04d}')['id']
            except Failure: return None
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(bool(x) for x in pool.map(create, range(8))), 1)

    def test_revocation_and_expired_jobs_release_reservations(self):
        issued = self.billing.issue(1, '')[0]
        job = self.create(token=issued['token'])
        self.billing.revoke(issued['id'])
        self.store.update(job['id'], state='select', choices=CHOICES)
        result = self.store.list_jobs('web:alice')[0]
        self.assertEqual((result['state'], result['error']), ('failed', 'token_invalid'))
        self.assertFalse(result.get('entries'))
        token = self.billing.issue(1, '')[0]['token']
        job = self.create(token=token, request='expires-123')
        with self.store.connect() as db: db.execute('UPDATE jobs SET expires=0 WHERE id=?', (job['id'],))
        self.store.cleanup()
        self.assertEqual(self.billing.tokens()[0]['state'], 'available')

    def test_legacy_unpaid_job_stays_private_without_offering_payment(self):
        job = self.create('openid-alice')
        self.store.update(job['id'], charge='wechat', state='select', choices=CHOICES, title='secret')
        self.billing.set_enabled(False)
        view = self.store.list_jobs('openid-alice')[0]
        self.assertEqual((view['state'], view['error']), ('failed', 'task_unavailable'))
        self.assertNotIn('amount', view)
        for field in ('entries', 'qualities', 'title'): self.assertFalse(view.get(field))
        self.expect_failure('task_unavailable', lambda: self.store.select('openid-alice', job['id'], {}))
        auth = 'Bearer ' + self.store.login('openid-alice')
        app = Application(self.store, lambda code: 'openid-alice')
        for suffix in ('/previews/0', '/files/0'):
            self.expect_failure('task_unavailable', lambda: app.route({'PATH_INFO': '/v1/jobs/' + job['id'] + suffix,
                'REQUEST_METHOD': 'GET', 'HTTP_AUTHORIZATION': auth, 'HTTP_RANGE': 'bytes=0-1'}))

    def test_switch_off_and_preexisting_jobs_keep_free_entitlement(self):
        self.billing.set_enabled(False)
        job = self.create()
        self.billing.set_enabled(True)
        self.store.update(job['id'], state='select', choices=CHOICES)
        self.assertEqual(self.store.list_jobs('web:alice')[0]['state'], 'select')

    def test_aws_is_delegation_only_including_old_sessions(self):
        aws = Store(Path(self.tmp.name) / 'aws', delegation_key='s' * 40)
        self.expect_failure('unauthorized', lambda: aws.owner('Bearer ' + aws.login('openid-alice')))
        app = Application(aws, lambda code: 'openid-alice')
        self.expect_failure('forbidden', lambda: app.route({'PATH_INFO': '/v1/session', 'REQUEST_METHOD': 'POST'}))

    def test_restart_releases_reserved_tokens_and_signed_origin_misconfig_fails_closed(self):
        from unittest.mock import patch
        from server import store_from_env
        token = self.billing.issue(1, '')[0]['token']
        job = self.create(token=token)
        self.store.claim()
        self.billing.recover('local')
        self.assertEqual(self.billing.tokens()[0]['state'], 'available')
        self.assertEqual(self.store.list_jobs('web:alice')[0]['error'], 'interrupted')
        with patch.dict('os.environ', {'CAPTAE_TRUST_RELAY': '1', 'CAPTAE_RELAY_SECRET': ''}):
            with self.assertRaises(ValueError): store_from_env()

    def test_production_paid_transport_rejects_spoofed_proxy_headers(self):
        app = Application(self.store, lambda code: 'openid-alice'); app.enforce_secure = True
        token = self.store.login('openid-alice')
        env = {'PATH_INFO': '/v1/jobs', 'REQUEST_METHOD': 'GET', 'HTTP_AUTHORIZATION': 'Bearer ' + token,
               'wsgi.url_scheme': 'http', 'REMOTE_ADDR': '198.51.100.1', 'HTTP_X_FORWARDED_PROTO': 'https'}
        self.expect_failure('https_required', lambda: app.route(env))
        self.assertEqual(app.route({**env, 'REMOTE_ADDR': '127.0.0.1'})[0], 200)

    def test_unpaid_browser_cannot_get_archive_by_reusing_miniapp_identity(self):
        from browser import WebApplication
        job = self.create('openid-alice')
        self.store.update(job['id'], state='select', choices=CHOICES)
        api = Application(self.store, lambda code: 'openid-alice')
        web = WebApplication(api, {'example.test'})
        self.expect_failure('not_found', lambda: web.archive({'REQUEST_METHOD': 'GET',
            'HTTP_AUTHORIZATION': 'Bearer ' + self.store.login('openid-alice')}, job['id']))
