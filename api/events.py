"""Read-only live activity on the gateway. HTTP remains authoritative for all receipts."""
import asyncio
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from http.cookies import SimpleCookie, CookieError
from pathlib import Path
from browser import COOKIE
from billing import allowed
from server import digest
from progress import public


def credentials(request, host):
    headers = request.headers
    try:
        if request.path == '/captae/api/events':
            if headers.get('Origin') != 'https://' + host:
                return None
            token = SimpleCookie(headers.get('Cookie', ''))[COOKIE].value
            web = True
        elif request.path == '/v1/events':
            auth = headers.get('Authorization', '')
            if not auth.startswith('Bearer '):
                return None
            token, web = auth[7:], False
        else:
            return None
    except (KeyError, CookieError):
        return None
    if re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        return digest(token), web
    return None


def snapshot(root, identity):
    key, web = identity
    uri = (root / 'jobs.sqlite3').as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        now = time.time()
        # One snapshot for revocation, ownership, entitlements and the set of in-flight jobs.
        rows = db.execute("""
            SELECT s.owner,j.id,j.state,j.progress,j.charge,j.granted,json_array_length(j.files) AS completed
            FROM sessions s LEFT JOIN jobs j ON j.owner=s.owner AND j.expires>?
                AND j.state IN ('probe_queued','probing','download_queued','downloading')
            WHERE s.token=? AND s.expires>? ORDER BY j.rowid""", (now, key, now)).fetchall()
    if not rows or rows[0]['owner'].startswith('web:') != web:
        return None
    active = []
    for row in rows:
        if not row['id']:
            continue
        job = dict(id=row['id'], state=row['state'], completed=0)
        if allowed(row):
            job['completed'] = row['completed']
            metrics = public(json.loads(row['progress']))
            if metrics:
                job['progress'] = metrics
        active.append(job)
    return json.dumps({'active': active}, separators=(',', ':'))


async def serve_events(root, host, port, interval=0.6):
    from websockets.asyncio.server import serve
    from websockets.exceptions import ConnectionClosed

    async def authenticate(connection, request):
        identity = credentials(request, host)
        if not identity or await asyncio.to_thread(snapshot, root, identity) is None:
            return connection.respond(403, 'Forbidden')
        connection.identity = identity

    async def publish(connection):
        previous = None
        try:
            while True:
                payload = await asyncio.to_thread(snapshot, root, connection.identity)
                if payload is None:
                    await connection.close(1008)
                    return
                if previous != payload:
                    await connection.send(payload)
                    previous = payload
                # This channel is server-to-client only. Close unsolicited traffic.
                try:
                    await asyncio.wait_for(connection.recv(), interval)
                except asyncio.TimeoutError:
                    continue
                await connection.close(1008)
                return
        except ConnectionClosed:
            pass

    return await serve(publish, '127.0.0.1', port, process_request=authenticate, compression=None,
                       ping_interval=20, ping_timeout=15, close_timeout=2, max_size=512, max_queue=1)


async def main():
    service = await serve_events(Path(os.environ['CAPTAE_API_DATA']), os.environ['CAPTAE_EVENTS_HOST'],
                                 int(os.environ.get('CAPTAE_EVENTS_PORT', '8792')))
    async with service:
        await service.serve_forever()


if __name__ == '__main__':
    asyncio.run(main())
