import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import test_browser
from admin import Admin, password_hash


class Promotions(unittest.TestCase):
    call = test_browser.BrowserFlow.call
    session = test_browser.BrowserFlow.session

    def setUp(self):
        test_browser.BrowserFlow.setUp(self)
        self.app.admin = Admin(self.app.api, password_hash('fixture'))
        self.secure = dict(HTTP_X_FORWARDED_PROTO='https', HTTP_ORIGIN='https://example.test', REMOTE_ADDR='127.0.0.1')
        self.cookie = self.call('POST', '/captae/admin/api/login', {'username': 'admin', 'password': 'fixture'}, **self.secure)[1]['Set-Cookie'].split(';')[0]
        self.rev = 0

    def config(self, channel='web'):
        status, headers, body = self.call('GET', '/v1/promotions', QUERY_STRING='channel=' + channel)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        return json.loads(body)

    def change(self, action, expected=200, **args):
        status, _, payload = self.call('POST', '/captae/admin/api/promotions',
                                       dict(revision=self.rev, action=action, **args), self.cookie, **self.secure)
        self.assertEqual(status, expected, payload[:200])
        result = json.loads(payload)
        if status == 200:
            self.rev = result['revision']
        return result

    def upload(self, data=None, cookie=None, status=201):
        data = (Path(__file__).resolve().parents[2] / 'web/logo.png').read_bytes() if data is None else data
        code, _, out = self.call('POST', '/captae/admin/api/promotions/upload', data,
                                 self.cookie if cookie is None else cookie, CONTENT_TYPE='image/png', **self.secure)
        self.assertEqual(code, status, out[:100])
        return json.loads(out).get('asset')

    def test_default_closed_and_operator_only(self):
        self.assertIsNone(self.config()['entry'])
        self.assertIsNone(self.config('miniapp')['home_top'])
        self.assertEqual(self.call('GET', '/v1/promotions', QUERY_STRING='channel=all')[0], 400)
        path = '/captae/admin/api/promotions'
        self.assertEqual(self.call('GET', path, cookie=self.session(), **self.secure)[0], 401)
        self.assertEqual(self.call('POST', path, {}, self.cookie, HTTP_X_CAPTAE_REQUEST='', **self.secure)[0], 403)
        self.upload(cookie='', status=401)
        self.upload(b'<svg/>', status=400)
        self.upload(b'\xff\xd8\xffbad', status=400)
        self.upload(b'X' * (2097152 + 1), status=413)
        meta = json.loads(self.call('GET', path, cookie=self.cookie, **self.secure)[2])
        self.assertFalse(any(meta['switches'].values()))
        self.assertEqual(self.call('GET', '/v1/jobs')[0], 401)

    def test_slots_are_independent_and_emergency_off_survives_stale_writes(self):
        img = self.upload()
        url = '/v1/promotions/images/' + img
        self.assertEqual(self.call('GET', url)[0], 404)
        self.assertEqual(self.call('GET', '/captae/admin/api/promotions/images/' + img, cookie=self.cookie, **self.secure)[0], 200)
        campaign = dict(channel='web', slot='entry', brand='Brand', title='A', image=img)
        draft = self.change('draft', campaign=campaign)['campaigns'][0]
        self.change('switch', key='all', enabled=True)
        self.change('switch', key='web.entry', enabled=True)
        self.assertIsNone(self.config()['entry'])
        self.change('publish', id=draft['id'], campaign=campaign)
        self.change('publish', campaign={**campaign, 'slot':'home_top','title':'B'})
        self.assertIsNone(self.config()['home_top'])
        self.change('switch', key='web.home_top', enabled=True)
        self.assertEqual(self.config()['entry']['title'], 'A')
        self.assertEqual(self.config()['home_top']['title'], 'B')
        self.assertIsNone(self.config('miniapp')['entry'])
        status, _, binary = self.call('GET', url)
        self.assertEqual(status, 200)
        self.assertTrue(binary.startswith(b'\xff\xd8'))
        self.change('switch', key='web.entry', enabled=False)
        self.assertIsNone(self.config()['entry'])
        self.assertIsNotNone(self.config()['home_top'])
        self.assertFalse(self.store.billing.enabled())
        self.rev = 0
        self.change('switch', expected=409, key='web.entry', enabled=True)
        self.change('switch', key='all', enabled=False)
        self.assertEqual(self.call('GET', url)[0], 404)

    def test_schedule_draft_rollback_and_validation(self):
        campaign = dict(channel='miniapp', slot='entry', brand='Brand', title='A', image=self.upload())
        for changes in [dict(url='https://techsync.cn/'), dict(channel='web',url='javascript:alert(1)'),
                        dict(channel='web',url='https://techsync.cn.evil.test/'),dict(priority=True),
                        dict(image='../bad'),dict(slot='all'),dict(start=90,end=70)]:
            self.change('publish', expected=400, campaign={**campaign,**changes})
        self.change('switch', key='miniapp.entry', enabled=True)
        self.change('switch', key='all', enabled=True)
        active = self.change('publish',campaign=campaign)['campaigns'][0]
        self.change('draft',id=active['id'],campaign={**campaign,'title':'draft'})
        self.assertEqual(self.config('miniapp')['entry']['title'],'A')
        self.change('publish',campaign=campaign,expected=409)
        now=int(time.time())
        future = {**campaign,'title':'B','start':now+120,'end':now+160,'priority':1}
        scheduled=self.change('publish',campaign=future)['campaigns'][0]
        self.assertEqual(self.config('miniapp')['entry']['title'],'A')
        with patch('promotions.time.time',return_value=now+130):
            self.assertEqual(self.config('miniapp')['entry']['title'],'B')
        with patch('promotions.time.time',return_value=now+160):
            self.assertEqual(self.config('miniapp')['entry']['title'],'A')
        self.change('pause',id=scheduled['id'])
        self.change('publish',id=active['id'],campaign={**campaign,'title':'C'})
        self.change('switch',key='all',enabled=False)
        meta=self.change('restore',id=active['id'],version=1)
        self.assertFalse(meta['switches']['all'])
        self.change('switch',key='all',enabled=True)
        self.assertEqual(self.config('miniapp')['entry']['title'],'A')
