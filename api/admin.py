"""Separate admin authentication, CSRF boundary and operator-only token issuance."""
import getpass
import hashlib
import hmac
import os
import re
import secrets
import time
import threading
from http.cookies import SimpleCookie, CookieError
from billing import digest
from security import LOOPBACK, scheme, require_secure, require_same_origin
from worker import Failure
from promotions import Promotions

COOKIE = 'captae_admin'
PASSWORD_LOCK = threading.Lock()


def password_hash(password):
    salt = secrets.token_hex(16)
    with PASSWORD_LOCK:
        key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=1, maxmem=67108864)
    return salt + ':' + key.hex()


def verify_password(password, encoded):
    if not isinstance(password, str) or not 1 <= len(password) <= 256: return False
    try:
        salt, expected = encoded.split(':')
        with PASSWORD_LOCK:
            key = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=1, maxmem=67108864)
        return hmac.compare_digest(key.hex(), expected)
    except (ValueError, TypeError): return False


class Admin:
    def __init__(self, api, bootstrap_hash=''):
        self.api, self.store = api, api.store
        self.promotions = Promotions(self.store)
        with self.store.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS admin_account (id INTEGER PRIMARY KEY CHECK(id=1), password TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS admin_sessions (hash TEXT PRIMARY KEY, expires INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS admin_attempts (ip TEXT NOT NULL, created INTEGER NOT NULL);
            ''')
            if bootstrap_hash:
                if not re.fullmatch(r'[0-9a-f]{32}:[0-9a-f]{128}', bootstrap_hash): raise ValueError('Invalid admin password hash')
                db.execute('INSERT OR IGNORE INTO admin_account VALUES(1,?)', (bootstrap_hash,))

    def cookie(self, token, env, age=28800):
        secure = '; Secure' if scheme(env) == 'https' else ''
        return ('Set-Cookie', f'{COOKIE}={token}; Path=/captae/admin; HttpOnly; SameSite=Strict; Max-Age={age}{secure}')

    def session(self, env):
        try:
            cookies = SimpleCookie(); cookies.load(env.get('HTTP_COOKIE', ''))
            token = cookies[COOKIE].value
        except (KeyError, CookieError): raise Failure('unauthorized', 401) from None
        with self.store.connect() as db:
            if not db.execute('SELECT 1 FROM admin_sessions WHERE hash=? AND expires>?', (digest(token), time.time())).fetchone():
                raise Failure('unauthorized', 401)
        return digest(token)

    def login(self, env, data):
        ip = env.get('REMOTE_ADDR', '')
        if ip in LOOPBACK: ip = env.get('HTTP_X_REAL_IP', ip)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM admin_attempts WHERE created<?', (time.time() - 900,))
            db.execute('DELETE FROM admin_sessions WHERE expires<=?', (time.time(),))
            if (db.execute('SELECT count(*) FROM admin_attempts WHERE ip=?', (ip,)).fetchone()[0] >= 5 or
                    db.execute('SELECT count(*) FROM admin_attempts').fetchone()[0] >= 30):
                raise Failure('rate_limited', 429)
            # Commit before expensive hashing: concurrent guesses also count.
            db.execute('INSERT INTO admin_attempts VALUES(?,?)', (ip, int(time.time())))
            account = db.execute('SELECT password FROM admin_account WHERE id=1').fetchone()
        if not account: raise Failure('admin_unavailable', 503)
        valid = verify_password(data.get('password'), account['password'])
        if data.get('username') != 'admin' or not valid: raise Failure('login_failed', 401)
        token = secrets.token_urlsafe(32)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            # A concurrent password change must not resurrect a session.
            if db.execute('SELECT password FROM admin_account WHERE id=1').fetchone()[0] != account['password']:
                raise Failure('login_failed', 401)
            db.execute('INSERT INTO admin_sessions VALUES(?,?)', (digest(token), int(time.time()) + 28800))
            db.execute('DELETE FROM admin_attempts WHERE ip=?', (ip,))
        return 200, {'ok': True}, [self.cookie(token, env)]

    def route(self, env):
        require_secure(env)
        method = env['REQUEST_METHOD']
        if method == 'POST': require_same_origin(env)
        path = env['PATH_INFO'].removeprefix('/captae/admin/api/')
        if path == 'login' and method == 'POST': return self.login(env, self.api.body(env))
        session = self.session(env)
        if path == 'promotions/upload' and method == 'POST':
            return 201, self.promotions.upload(env), []
        if path == 'promotions' and method in ('GET', 'POST'):
            return 200, self.promotions.manage(self.api.body(env) if method == 'POST' else None), []
        if path.startswith('promotions/images/') and method == 'GET':
            return 200, self.promotions.image(path.removeprefix('promotions/images/'), admin=True), []
        if path == 'logout' and method == 'POST':
            with self.store.connect() as db: db.execute('DELETE FROM admin_sessions WHERE hash=?', (session,))
            return 200, {'ok': True}, [self.cookie('', env, 0)]
        if path == 'password' and method == 'POST':
            data = self.api.body(env)
            password = data.get('password')
            if not isinstance(password, str) or not 8 <= len(password) <= 128: raise Failure('bad_request')
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                old = db.execute('SELECT password FROM admin_account WHERE id=1').fetchone()[0]
                if not verify_password(data.get('current'), old): raise Failure('login_failed', 401)
                db.execute('UPDATE admin_account SET password=? WHERE id=1', (password_hash(password),))
                db.execute('DELETE FROM admin_sessions')
                self.store.billing.event(db, 'admin_password_changed', 'admin')
            return 200, {'ok': True}, [self.cookie('', env, 0)]
        if path == 'settings':
            if method == 'POST': self.store.billing.set_enabled(self.api.body(env).get('enabled'))
            elif method != 'GET': raise Failure('not_found', 404)
            return 200, self.api.billing_config(), []
        if path == 'tokens' and method == 'POST':
            data = self.api.body(env)
            return 201, {'tokens': self.store.billing.issue(data.get('count', 1), data.get('note', ''))}, []
        if path == 'tokens' and method == 'GET': return 200, {'tokens': self.store.billing.tokens()}, []
        match = re.fullmatch(r'tokens/([0-9a-f]{32})/revoke', path)
        if match and method == 'POST':
            self.store.billing.revoke(match[1]); return 200, {'ok': True}, []
        if path == 'orders' and method == 'GET':
            with self.store.connect() as db:
                rows = db.execute('SELECT id,job,amount,state,created,paid,reconciliation FROM payment_orders ORDER BY created DESC LIMIT 100').fetchall()
            return 200, {'orders': [dict(r) for r in rows]}, []
        raise Failure('not_found', 404)


if __name__ == '__main__':
    # Emit only a salted hash for a protected EnvironmentFile; never write the password.
    print('CAPTAE_ADMIN_PASSWORD_HASH=' + password_hash(getpass.getpass('Admin password: ')))
