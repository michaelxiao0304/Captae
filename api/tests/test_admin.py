import hashlib
import json
from test_browser import BrowserFlow
from admin import Admin, password_hash

class AdminSecurity(BrowserFlow):
    def setUp(self):
        super().setUp()
        self.app.admin = Admin(self.app.api, password_hash('test-password'))

    def secure(self, method, path, data=None, cookie='', **headers):
        return self.call(method, '/captae/admin/api/' + path, data, cookie,
                         REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_PROTO='https',
                         HTTP_ORIGIN='https://example.test', **headers)

    def login(self):
        status, headers, _ = self.secure('POST', 'login', {'username': 'admin', 'password': 'test-password'})
        self.assertEqual(status, 200)
        self.assertIn('Secure', headers['Set-Cookie'])
        return headers['Set-Cookie'].split(';')[0]

    def test_admin_requires_tls_separate_session_and_csrf(self):
        self.assertEqual(self.call('POST', '/captae/admin/api/login', {'username': 'admin', 'password': 'test-password'})[0], 403)
        self.assertEqual(self.secure('GET', 'settings', cookie=self.session())[0], 401)
        cookie = self.login()
        self.assertEqual(self.secure('POST', 'settings', {'enabled': True}, cookie, HTTP_X_CAPTAE_REQUEST='')[0], 403)
        self.assertEqual(self.secure('POST', 'settings', {'enabled': True}, cookie)[0], 200)
        self.assertTrue(self.store.billing.enabled())
        self.assertEqual(self.call('GET', '/captae/api/jobs', cookie=cookie)[0], 401)
        self.secure('POST', 'logout', {}, cookie)
        self.assertEqual(self.secure('GET', 'settings', cookie=cookie)[0], 401)

    def test_web_token_switch_still_protects_browser_when_miniapp_is_free(self):
        admin = self.login()
        browser = self.session()
        secure = {'REMOTE_ADDR': '127.0.0.1', 'HTTP_X_FORWARDED_PROTO': 'https', 'HTTP_ORIGIN': 'https://example.test'}
        response = self.secure('POST', 'settings', {'enabled': True}, admin)
        self.assertEqual(json.loads(response[2]), {'enabled': True})
        self.assertEqual(json.loads(self.call('GET', '/captae/api/jobs', cookie=browser, **secure)[2])['billing'], {'enabled': True})
        data = {'requestId': 'request-no-override', 'text': 'https://b23.tv/abc', 'charge': 'free', 'client': 'miniapp'}
        status, _, result = self.call('POST', '/captae/api/jobs', data, browser, **secure)
        self.assertEqual((status, json.loads(result)), (402, {'error': 'token_required'}))
        self.assertEqual(self.call('POST', '/v1/jobs', data, browser, **secure)[0], 401)

    def test_issue_list_revoke_and_hash_only_storage(self):
        cookie = self.login()
        status, _, data = self.secure('POST', 'tokens', {'count': 2, 'note': '<script>'}, cookie)
        self.assertEqual(status, 201)
        token = json.loads(data)['tokens'][0]
        _, _, listing = self.secure('GET', 'tokens', cookie=cookie)
        self.assertNotIn(token['token'].encode(), listing)
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT hash FROM access_tokens WHERE id=?', (token['id'],)).fetchone()[0], hashlib.sha256(token['token'].encode()).hexdigest())
        self.assertEqual(self.secure('POST', 'tokens/' + token['id'] + '/revoke', {}, cookie)[0], 200)

    def test_login_rate_limit_and_password_rotation(self):
        cookie = self.login()
        self.assertEqual(self.secure('POST', 'password', {'current': 'test-password', 'password': 'new-password'}, cookie)[0], 200)
        self.assertEqual(self.secure('GET', 'settings', cookie=cookie)[0], 401)
        for _ in range(5):
            self.assertEqual(self.secure('POST', 'login', {'username': 'admin', 'password': 'wrong'})[0], 401)
        self.assertEqual(self.secure('POST', 'login', {'username': 'admin', 'password': 'new-password'})[0], 429)
