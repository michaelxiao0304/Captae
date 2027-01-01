"""Durable entitlements. All probe completion and token settlement share one transaction."""
import hashlib
import json
import secrets
import time
from worker import Failure
from downloads import failure_fields
from media_guard import HELD

AMOUNT = 50  # CNY fen; never accept a price from a client.


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def allowed(row):
    return row['charge'] == 'free' or bool(row['granted'])


def require_access(row):
    if not allowed(row):
        if row['charge'] == 'wechat':
            raise Failure('task_unavailable', 403)
        raise Failure('token_required', 402)


class Billing:
    def __init__(self, store):
        self.store = store
        with store.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS billing_settings (id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL);
                INSERT OR IGNORE INTO billing_settings VALUES(1,0);
                CREATE TABLE IF NOT EXISTS access_tokens (
                    id TEXT PRIMARY KEY, hash TEXT UNIQUE NOT NULL, prefix TEXT NOT NULL, note TEXT NOT NULL,
                    state TEXT NOT NULL, owner TEXT NOT NULL DEFAULT '', job TEXT NOT NULL DEFAULT '',
                    created INTEGER NOT NULL, used INTEGER);
                CREATE TABLE IF NOT EXISTS billing_events (
                    id INTEGER PRIMARY KEY, event TEXT NOT NULL, reference TEXT NOT NULL, created INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS payment_orders (
                    id TEXT PRIMARY KEY, job TEXT UNIQUE NOT NULL, owner TEXT NOT NULL,
                    amount INTEGER NOT NULL CHECK(amount=50), state TEXT NOT NULL DEFAULT 'pending',
                    prepay TEXT NOT NULL DEFAULT '', transaction_id TEXT UNIQUE, created INTEGER NOT NULL,
                    expires INTEGER NOT NULL, paid INTEGER, reconciliation TEXT NOT NULL DEFAULT '');
            ''')
            if 'checked' not in {r[1] for r in db.execute('PRAGMA table_info(payment_orders)')}:
                db.execute('ALTER TABLE payment_orders ADD COLUMN checked INTEGER NOT NULL DEFAULT 0')

    @staticmethod
    def enabled_in(db):
        return bool(db.execute('SELECT enabled FROM billing_settings WHERE id=1').fetchone()[0])

    def enabled(self):
        with self.store.connect() as db: return self.enabled_in(db)

    @staticmethod
    def event(db, event, reference):
        db.execute('INSERT INTO billing_events(event,reference,created) VALUES(?,?,?)', (event, reference, int(time.time())))

    def set_enabled(self, enabled):
        if type(enabled) is not bool: raise Failure('bad_request')
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('UPDATE billing_settings SET enabled=? WHERE id=1', (int(enabled),))
            self.event(db, 'charging_on' if enabled else 'charging_off', 'admin')

    def issue(self, count, note):
        if type(count) is not int or not 1 <= count <= 100 or not isinstance(note, str) or len(note) > 120:
            raise Failure('bad_request')
        result = []
        with self.store.connect() as db:
            for _ in range(count):
                token, ident = 'mh_' + secrets.token_urlsafe(32), secrets.token_hex(16)
                db.execute('INSERT INTO access_tokens(id,hash,prefix,note,state,created) VALUES(?,?,?,?,?,?)',
                           (ident, digest(token), token[:10], note, 'available', int(time.time())))
                self.event(db, 'token_issued', ident)
                result.append({'id': ident, 'token': token})
        return result

    def tokens(self):
        with self.store.connect() as db:
            return [dict(r) for r in db.execute('SELECT id,prefix,note,state,created,used,job,CASE WHEN owner=\'\' THEN 0 ELSE 1 END AS bound FROM access_tokens ORDER BY rowid DESC LIMIT 500')]

    def revoke(self, ident):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            changed = db.execute("UPDATE access_tokens SET state='revoked' WHERE id=? AND state IN ('available','reserved')", (ident,)).rowcount
            if not changed: raise Failure('conflict', 409)
            self.event(db, 'token_revoked', ident)

    def applies_to(self, owner):
        # Only a server-issued browser identity is subject to the token switch.
        return not self.store.delegation_key and owner.startswith('web:')

    def reserve(self, db, job, owner, token):
        if not self.applies_to(owner) or not self.enabled_in(db): return 'free'
        if not isinstance(token, str) or not token: raise Failure('token_required', 402)
        if len(token) > 100: raise Failure('token_invalid', 402)
        row = db.execute('SELECT * FROM access_tokens WHERE hash=?', (digest(token),)).fetchone()
        if not row or row['state'] != 'available' or row['owner'] not in ('', owner):
            raise Failure('token_invalid', 402)
        db.execute("UPDATE access_tokens SET state='reserved',owner=?,job=? WHERE id=?", (owner, job, row['id']))
        self.event(db, 'token_reserved', row['id'])
        return 'token'

    def release(self, db, job):
        db.execute("UPDATE access_tokens SET state='available',job='' WHERE job=? AND state='reserved'", (job,))

    def complete_probe(self, db, row, fields):
        state = fields.get('state')
        if state == 'failed': self.release(db, row['id'])
        if state != 'select' or allowed(row): return
        entries = json.loads(fields.get('choices', row['choices'])).get('entries', [])
        if not any(e.get('kind') in ('image', 'video') for e in entries):
            fields.update(state='failed', error='no_media', choices='{}', media='[]')
            self.release(db, row['id'])
        elif row['charge'] == 'token':
            changed = db.execute("UPDATE access_tokens SET state='used',used=? WHERE job=? AND owner=? AND state='reserved'",
                                 (int(time.time()), row['id'], row['owner'])).rowcount
            if changed:
                fields['granted'] = 1
                self.event(db, 'token_consumed', row['id'])
            else:
                fields.update(state='failed', error='token_invalid', choices='{}', media='[]')

    def recover(self, backend):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # A dead worker no longer owns these queued jobs. Keep token and selection.
            db.execute("""UPDATE jobs SET progress='{}' WHERE backend=? AND progress=?
                          AND state IN ('probe_queued','download_queued')""", (backend, HELD))
            rows = db.execute("SELECT * FROM jobs WHERE backend=? AND state IN ('probing','downloading')", (backend,)).fetchall()
            for row in rows:
                self.release(db, row['id'])
                fields = failure_fields(row, 'interrupted') if row['state'] == 'downloading' else {'state': 'failed', 'error': 'interrupted'}
                assignments = ','.join(f'{key}=?' for key in fields)
                db.execute(f'UPDATE jobs SET {assignments} WHERE id=?', [*fields.values(), row['id']])
