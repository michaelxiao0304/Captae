"""WSGI API for Captae miniapp. Run 'python3 server.py local' for loopback debugging."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import progress
import media_guard
from scheduler import schedule
from http import HTTPStatus
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import urlencode
from urllib.request import urlopen
from wsgiref.simple_server import WSGIServer, make_server

from worker import Engine, Failure, Worker, source_url
from relay import RelayClient, RelayWorker, RemoteFile, backend_for_url, remote_owner, verify_owner
from files import local_file
from billing import Billing, allowed, require_access
from security import require_secure
from downloads import completed, requested, selection, failure_fields

TTL = 3600
JOBS = """CREATE TABLE IF NOT EXISTS jobs (
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, request TEXT NOT NULL, url TEXT NOT NULL, state TEXT NOT NULL,
 title TEXT NOT NULL DEFAULT '', choices TEXT NOT NULL DEFAULT '{}', media TEXT NOT NULL DEFAULT '[]',
 entry INTEGER NOT NULL DEFAULT 0, quality TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
 files TEXT NOT NULL DEFAULT '[]', created INTEGER NOT NULL, expires INTEGER NOT NULL, UNIQUE(owner, request))"""


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, root, routing=False, delegation_key=""):
        self.root = root.resolve()
        self.routing, self.delegation_key = routing, delegation_key
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(JOBS)
            db.execute("CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, owner TEXT NOT NULL, expires INTEGER NOT NULL)")
            db.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in db.execute("PRAGMA table_info(jobs)")}
            for name, default in (("backend", "local"), ("remote_id", ""), ("relay_owner", ""), ("charge", "free"),
                                  ("download_entries", "[]"), ("download_errors", "{}"), ("progress", "{}")):
                if name not in columns:
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'")

            if 'granted' not in columns:
                db.execute('ALTER TABLE jobs ADD COLUMN granted INTEGER NOT NULL DEFAULT 0')
        self.billing = Billing(self)

    @contextlib.contextmanager
    def connect(self):
        db = sqlite3.connect(self.root / "jobs.sqlite3", timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def login(self, owner):
        token = secrets.token_urlsafe(32)
        with self.connect() as db:
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), owner, int(time.time()) + 86400))
        return token

    def owner(self, authorization):
        if self.delegation_key:
            return verify_owner(authorization.removeprefix("Bearer "), self.delegation_key)
        with self.connect() as db:
            row = db.execute("SELECT owner FROM sessions WHERE token=? AND expires>?",
                             (digest(authorization.removeprefix("Bearer ")), time.time())).fetchone()
        if not authorization.startswith("Bearer ") or not row:
            raise Failure("unauthorized", 401)
        return row[0]

    def create(self, owner, data):
        url = source_url(data.get("text"), web=owner.startswith("web:"))
        request = data.get("requestId")
        if not isinstance(request, str) or not re.fullmatch(r"[\w-]{8,80}", request, re.ASCII):
            raise Failure("bad_request")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM jobs WHERE owner=? AND request=?", (owner, request)).fetchone()
            if existing:
                if existing["expires"] <= time.time():
                    raise Failure("expired", 410)
                return public_job(existing)
            if db.execute("SELECT count(*) FROM jobs WHERE owner=? AND expires>?", (owner, time.time())).fetchone()[0] >= 20:
                raise Failure("rate_limited", 429)
            if db.execute("SELECT count(*) FROM jobs WHERE expires>?", (time.time(),)).fetchone()[0] >= 200:
                raise Failure("busy", 503)
            job = secrets.token_hex(16)
            now = int(time.time())
            backend = backend_for_url(url) if self.routing else "local"
            alias = ""
            if backend == "aws":
                if not owner.startswith("web:") and data.get("overseasConsent") is not True:
                    raise Failure("overseas_confirmation_required", 409)
                # Keep membership, per-user limits and payment identity on this gateway.
                alias = "job:" + secrets.token_hex(16)
            charge = self.billing.reserve(db, job, owner, data.get('accessToken'))
            db.execute("INSERT INTO jobs(id,owner,request,url,state,created,expires,backend,charge,relay_owner) "
                       "VALUES(?,?,?,?,'probe_queued',?,?,?,?,?)",
                       (job, owner, request, url, now, now + TTL, backend, charge, alias))
            return public_job(self.get(db, job, owner))

    @staticmethod
    def get(db, job, owner):
        row = db.execute("SELECT * FROM jobs WHERE id=? AND owner=? AND expires>?", (job, owner, time.time())).fetchone()
        if not row:
            raise Failure("not_found", 404)
        return row

    def list_jobs(self, owner):
        with self.connect() as db:
            return [public_job(j) for j in db.execute("SELECT * FROM jobs WHERE owner=? AND expires>? ORDER BY rowid DESC",
                                                      (owner, time.time()))]

    def select(self, owner, job, data):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = self.get(db, job, owner)
            require_access(row)
            entries, quality = selection(row, data)
            remaining = [n for n in entries if n not in completed(row)]
            if not remaining:
                return public_job(row)
            if row['state'] in ('download_queued', 'downloading'):
                if not set(remaining).issubset(requested(row)) or quality != row['quality']:
                    raise Failure('conflict', 409)
            elif row['state'] in ('select', 'ready', 'failed'):
                errors = json.loads(row['download_errors'])
                for n in remaining: errors.pop(str(n), None)
                db.execute("UPDATE jobs SET state='download_queued',entry=?,quality=?,download_entries=?,download_errors=?,error='',expires=? WHERE id=?",
                           (remaining[0], quality, json.dumps(remaining), json.dumps(errors), int(time.time()) + TTL, job))
            else:
                raise Failure('conflict', 409)
            return public_job(self.get(db, job, owner))

    def fail_download(self, job, error):
        with self.connect() as db:
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job,)).fetchone()
        if row: self.update(job, **failure_fields(row, error))

    def claim(self, backend="local", lane=None):
        states = {None: ('probe_queued', 'download_queued'), 'probe': ('probe_queued',),
                  'download': ('download_queued',)}[lane]
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT * FROM jobs WHERE backend=? AND state IN (?,?)
                             AND (state='probe_queued' OR charge='free' OR granted=1)
                             AND expires>? AND progress<>? ORDER BY rowid LIMIT 1""",
                             (backend, states[0], states[-1], time.time(), media_guard.HELD)).fetchone()
            if row:
                state = "probing" if row["state"] == "probe_queued" else "downloading"
                db.execute("UPDATE jobs SET state=?,expires=?,progress='{}' WHERE id=?", (state, int(time.time()) + TTL, row["id"]))
            return row

    def hold(self, job, waiting):
        # Keep the existing queued state visible to HTTP and WebSocket clients.
        # The same consumer owns the staged source throughout the wait.
        queued = job['state']
        active = 'probing' if queued == 'probe_queued' else 'downloading'
        state, expected = (queued, active) if waiting else (active, queued)
        with self.connect() as db:
            changed = db.execute("""UPDATE jobs SET state=?,progress=?,expires=? WHERE id=? AND state=?
                                    AND (progress=?)=?""",
                                 (state, media_guard.HELD if waiting else '{}', int(time.time()) + TTL,
                                  job['id'], expected, media_guard.HELD, not waiting))
            if not changed.rowcount:
                raise Failure('interrupted')

    def report(self, job, value):
        with self.connect() as db:
            db.execute("""UPDATE jobs SET progress=? WHERE id=? AND state IN ('probing','downloading')""",
                       (json.dumps(value), job))

    def update(self, job, **fields):
        if 'state' in fields:
            fields['progress'] = '{}'
        fields['expires'] = int(time.time()) + TTL
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM jobs WHERE id=?', (job,)).fetchone()
            if not row: return
            self.billing.complete_probe(db, row, fields)
            assignments = ','.join(f'{key}=?' for key in fields)
            db.execute(f'UPDATE jobs SET {assignments} WHERE id=?', [*fields.values(), job])

    def cleanup(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
            # Workers can still be writing another job's files while the supervisor runs.
            # Recovery moves abandoned claims out of the in-flight states on restart.
            for row in db.execute("""SELECT id FROM jobs WHERE expires<=?
                                  AND state NOT IN ('probing','downloading')""", (time.time(),)).fetchall():
                self.billing.release(db, row["id"])
                shutil.rmtree(self.root / row["id"], ignore_errors=True)
                db.execute("DELETE FROM jobs WHERE id=?", (row["id"],))


def public_job(row):
    if not allowed(row):
        # Retired WeChat jobs keep their original access checks. New jobs are free.
        legacy = row['charge'] == 'wechat'
        return {'id': row['id'], 'state': 'failed' if legacy else row['state'], 'title': '',
                'error': 'task_unavailable' if legacy else row['error'], 'files': []}
    metrics = progress.public(json.loads(row['progress'])) if row['state'] in ('probing', 'downloading') else {}
    return {"id": row["id"], "state": row["state"], "title": row["title"], "error": row["error"],
            **({'progress': metrics} if metrics else {}),
            "files": json.loads(row["files"]), "downloadEntries": requested(row) if row["state"] in ("download_queued", "downloading") else [],
            "downloadErrors": json.loads(row["download_errors"]), **json.loads(row["choices"])}


def wechat_login(app_id, secret):
    def exchange(code):
        query = urlencode({"appid": app_id, "secret": secret, "js_code": code, "grant_type": "authorization_code"})
        try:
            with urlopen("https://api.weixin.qq.com/sns/jscode2session?" + query, timeout=8) as response:
                result = json.load(response)
        except (OSError, ValueError):
            raise Failure("wechat_unavailable", 503) from None
        if not result.get("openid"):
            raise Failure("login_failed", 401)
        return result["openid"]
    return exchange


class Application:
    def __init__(self, store, exchange, relay=None):
        self.store, self.exchange, self.relay = store, exchange, relay
        self.payments = None
        self.enforce_secure = False

    def billing_config(self):
        return {'enabled': self.store.billing.enabled()}

    @staticmethod
    def body(env):
        try:
            size = int(env.get("CONTENT_LENGTH") or 0)
            if not 0 < size <= 16384:
                raise Failure("bad_request")
            body = json.loads(env["wsgi.input"].read(size))
        except (TypeError, ValueError):
            raise Failure("bad_request") from None
        if not isinstance(body, dict):
            raise Failure("bad_request")
        return body

    def check_transport(self, env, charged=False):
        if self.enforce_secure and not self.store.delegation_key and (charged or self.store.billing.enabled()):
            require_secure(env)

    def payment_notification(self, env):
        if not self.payments: raise Failure('payment_unavailable', 503)
        try:
            size = int(env.get('CONTENT_LENGTH') or 0)
            if not 0 < size <= 16384: raise ValueError()
        except ValueError: raise Failure('bad_request') from None
        raw = env['wsgi.input'].read(size)
        headers = {k.removeprefix('HTTP_').replace('_', '-'): v for k, v in env.items() if k.startswith('HTTP_WECHATPAY_')}
        self.payments.notify(raw, headers)
        return 200, {'code': 'SUCCESS'}

    def route(self, env):
        path, method = env["PATH_INFO"], env["REQUEST_METHOD"]
        self.check_transport(env)
        if path == '/v1/payments/notify' and method == 'POST':
            return self.payment_notification(env)
        if path == "/v1/session" and method == "POST":
            if self.store.delegation_key: raise Failure("forbidden", 403)
            code = self.body(env).get("code")
            if not isinstance(code, str) or not 0 < len(code) <= 256:
                raise Failure("bad_request")
            return 200, {"token": self.store.login(self.exchange(code))}
        owner = self.store.owner(env.get("HTTP_AUTHORIZATION", ""))
        if path == "/v1/config" and method == "GET":
            return 200, self.billing_config() if self.store.billing.applies_to(owner) else {'enabled': False}
        if path == "/v1/jobs" and method == "POST":
            return 202, self.store.create(owner, self.body(env))
        if path == "/v1/jobs" and method == "GET":
            result = {"jobs": self.store.list_jobs(owner)}
            if self.store.billing.applies_to(owner):
                result['billing'] = self.billing_config()
            return 200, result
        match = re.fullmatch(r"/v1/jobs/([0-9a-f]{32})(?:/(download|(?:files|previews)/([0-9]{1,3})))?", path)
        if not match:
            raise Failure("not_found", 404)
        job, action, index = match.groups()
        with self.store.connect() as db:
            row = self.store.get(db, job, owner)
        self.check_transport(env, row['charge'] != 'free')
        if action == 'download' and method == 'POST':
            return 202, self.store.select(owner, job, self.body(env))
        if method == "GET" and not action:
            return 200, public_job(row)
        require_access(row)
        if method == 'GET' and action and action.startswith('previews/'):
            entries = json.loads(row['choices']).get('entries', [])
            if not any(e['n'] == int(index) and e.get('preview') for e in entries):
                raise Failure('not_found', 404)
            if row['backend'] == 'aws':
                if self.relay is None:
                    raise Failure('network', 503)
                return 200, self.relay.preview(remote_owner(row), row['remote_id'], int(index))
            return 200, (self.store.root / job / f'preview-{int(index)}.jpg', 'image/jpeg')
        if method == "GET" and action and action.startswith("files/") and index is not None:
            files = json.loads(row["files"])
            if int(index) < len(files):
                if row["backend"] == "aws":
                    if self.relay is None:
                        raise Failure("network", 503)
                    return 200, self.relay.file(remote_owner(row), row["remote_id"], int(index), env.get('HTTP_RANGE'))
                file = files[int(index)]
                return 200, (self.store.root / job / file["name"], file["mime"])
        raise Failure("not_found", 404)

    def __call__(self, env, start):
        try:
            status, data = self.route(env)
            if isinstance(data, RemoteFile):
                try:
                    headers = [("Content-Type", data.mime), ("Content-Length", str(data.size)),
                               ("Cache-Control", "private, no-store"), ('Accept-Ranges', 'bytes')]
                    if data.content_range:
                        headers.append(('Content-Range', data.content_range))
                    start('206 Partial Content' if data.content_range else '200 OK', headers)
                except Exception:
                    data.close()
                    raise
                return data
            if isinstance(data, tuple):
                path, mime = data
                return local_file(path, mime, env, start)
        except FileNotFoundError:
            status, data = 404, {"error": "not_found"}
        except Failure as err:
            status, data = err.status, {"error": err.code}
        body = json.dumps(data, ensure_ascii=False).encode()
        start(f"{status} {HTTPStatus(status).phrase}", [("Content-Type", "application/json; charset=utf-8"),
              ("Cache-Control", "no-store"), ("Content-Length", str(len(body)))])
        return [body]


def store_from_env():
    if os.environ.get('CAPTAE_TRUST_RELAY') == '1' and len(os.environ.get('CAPTAE_RELAY_SECRET', '')) < 32:
        raise ValueError('A relay-only origin requires a strong delegation secret')
    return Store(Path(os.environ.get("CAPTAE_API_DATA", Path(__file__).resolve().parent / "var")),
                 routing=bool(os.environ.get("CAPTAE_AWS_ORIGIN")),
                 delegation_key=os.environ.get("CAPTAE_RELAY_SECRET", "") if os.environ.get("CAPTAE_TRUST_RELAY") == "1" else "")


def relay_from_env():
    origin = os.environ.get("CAPTAE_AWS_ORIGIN")
    return RelayClient(origin, os.environ["CAPTAE_RELAY_SECRET"], os.environ.get("CAPTAE_AWS_ADDRESS", "")) if origin else None


def production():
    app = Application(store_from_env(), wechat_login(os.environ["WECHAT_APP_ID"], os.environ["WECHAT_APP_SECRET"]), relay_from_env())
    app.enforce_secure = True
    if os.environ.get('WECHAT_PAY_MCH_ID'):
        from wechat_pay import from_env
        app.payments = from_env(app.store)
    hosts = os.environ.get('CAPTAE_WEB_HOSTS', '')
    if hosts:
        from browser import WebApplication
        return WebApplication(app, set(hosts.split(',')))
    return app


def work(store, backend="local"):
    with (store.root / ("relay.lock" if backend == "aws" else "worker.lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if backend == 'local':
            media_guard.initialize()
        store.billing.recover(backend)
        def factory():
            return RelayWorker(store, relay_from_env()) if backend == "aws" else Worker(store, Engine())
        schedule(factory, store)


class ThreadedServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["local", "serve", "worker", "relay"])
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    if args.mode in ("worker", "relay"):
        work(store_from_env(), "aws" if args.mode == "relay" else "local")
    else:
        if args.mode == "local":
            store = store_from_env()
            # Local simulator only. Never expose this listener through a reverse proxy.
            app = Application(store, lambda code: "local-developer")
            threading.Thread(target=work, args=(store,), daemon=True).start()
        else:
            app = production()
        with make_server("127.0.0.1", args.port, app, server_class=ThreadedServer) as http:
            http.serve_forever()
