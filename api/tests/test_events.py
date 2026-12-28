"""Real loopback upgrades against the same SQLite sessions used by the gateway."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from server import Store
from events import serve_events

@unittest.skipUnless(os.environ.get('CAPTAE_TEST_EVENTS'), 'requires loopback sockets')
class Events(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from websockets.asyncio.client import connect
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name))
        self.web = self.store.login('web:one')
        self.mobile = self.store.login('wx-one')
        self.server = await serve_events(self.store.root, 'test.example', 0, interval=.04)
        self.addAsyncCleanup(self.close_server)
        self.connect = connect

    async def close_server(self):
        self.server.close()
        await self.server.wait_closed()

    def socket(self, token, *, web=True, origin='https://test.example', suffix=''):
        path = '/captae/api/events' if web else '/v1/events'
        port = self.server.sockets[0].getsockname()[1]
        headers = {'Cookie':'captae_browser='+token} if web else {'Authorization':'Bearer '+token}
        return self.connect(f'ws://127.0.0.1:{port}'+path+suffix, origin=origin,
                            additional_headers=headers, proxy=None, open_timeout=2)

    def job(self, owner):
        return self.store.create(owner, {'text': 'https://x.com/demo/status/123', 'requestId': 'private-request'})['id']

    async def test_rejects_cross_site_wrong_client_expired_and_query_tokens(self):
        from websockets.exceptions import InvalidStatus
        for token, opts in [
            ('no', {}), (self.web, {'origin':None}), (self.web, {'origin':'https://other.example'}),
            (self.mobile, {}), (self.web, {'web':False}), (self.mobile, {'web':False,'suffix':'?auth=bad'})]:
            with self.assertRaises(InvalidStatus) as err:
                async with self.socket(token, **opts): pass
            self.assertIn(err.exception.response.status_code, (401,403,404))
        with self.store.connect() as db:
            db.execute('UPDATE sessions SET expires=0')
        with self.assertRaises(InvalidStatus):
            async with self.socket(self.web): pass

    async def test_session_scoped_changes_no_source_details_and_revocation(self):
        import asyncio
        from websockets.exceptions import ConnectionClosed
        web = self.job('web:one')
        mini = self.job('wx-one')
        self.job('web:other')

        async def read(socket):
            payload = await asyncio.wait_for(socket.recv(), 2)
            for field in ['private', 'title', 'url', 'relay', 'owner', 'https', 'token', 'files/']:
                self.assertNotIn(field, payload)
            return json.loads(payload)['active']

        async with self.socket(self.web) as browser, self.socket(self.mobile, web=False, origin=None) as phone:
            self.assertEqual([j['id'] for j in await read(browser)], [web])
            self.assertEqual([j['id'] for j in await read(phone)], [mini])
            with self.store.connect() as db:
                db.execute("""UPDATE jobs SET state='downloading',title='private',
                              progress='{"stage":"transfer","done":1,"total":2,"bytes":10,"url":"private"}'
                              WHERE id=?""", (web,))
            [change] = await read(browser)
            self.assertEqual(change['progress'], dict(stage='transfer',done=1,total=2,bytes=10))
            self.store.update(web, state='ready')
            self.assertEqual(await read(browser), [])
            with self.store.connect() as db:
                db.execute("DELETE FROM sessions WHERE owner='wx-one'")
            with self.assertRaises(ConnectionClosed):
                await read(phone)

    async def test_unsettled_token_cannot_see_preview_counts(self):
        self.store.billing.set_enabled(True)
        token = self.store.billing.issue(1, '')[0]['token']
        jid = self.store.create('web:one', {'text':'https://x.com/demo/status/123',
                    'requestId':'reserved-request', 'accessToken':token})['id']
        self.store.claim()
        self.store.report(jid, dict(stage='previews',done=1,total=20))
        async with self.socket(self.web) as browser:
            [job] = json.loads(await browser.recv())['active']
            self.assertEqual(job, {'id':jid,'state':'probing','completed':0})
