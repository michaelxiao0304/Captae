"""Self-managed campaigns. Only the Aliyun web gateway installs these routes."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

from worker import Failure

CHANNELS = ('miniapp', 'web')
SLOTS = ('entry', 'home_top')
SWITCHES = ('all', *(f'{c}.{s}' for c in CHANNELS for s in SLOTS))
MAX_FILE = 2 * 1024 * 1024
ASSET = re.compile(r'[0-9a-f]{64}\.jpg')
DECODER = threading.BoundedSemaphore(1)


def check(condition):
    if not condition:
        raise Failure('bad_request')


def image_bytes(env):
    try:
        length = int(env.get('CONTENT_LENGTH') or 0)
    except ValueError:
        raise Failure('bad_request') from None
    if length > MAX_FILE:
        raise Failure('too_large', 413)
    check(length > 0)
    raw = env['wsgi.input'].read(length)
    check(len(raw) == length)
    if raw.startswith(b'\xff\xd8\xff'):
        codec = 'mjpeg'
    elif raw.startswith(b'\x89PNG\r\n\x1a\n') and b'acTL' not in raw:
        codec = 'png'
    elif raw.startswith(b'RIFF') and raw[8:12] == b'WEBP' and b'ANIM' not in raw:
        codec = 'webp'
    else:
        raise Failure('bad_request')
    # Force a single still-image decoder. No paths, playlists or network protocols.
    if not DECODER.acquire(blocking=False):
        raise Failure('busy', 503)
    try:
        result = subprocess.run([
            'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-protocol_whitelist', 'pipe',
            '-max_alloc', '33554432', '-max_pixels', '8000000', '-threads', '1', '-f', 'image2pipe',
            '-c:v', codec, '-i', 'pipe:0', '-map_metadata', '-1', '-frames:v', '1', '-filter_threads', '1',
            '-vf', "scale=w='min(1440,iw)':h='min(1440,ih)':force_original_aspect_ratio=decrease",
            '-threads', '1', '-q:v', '3', '-f', 'mjpeg', 'pipe:1'
        ], input=raw, capture_output=True, timeout=6, check=True)
        check(0 < len(result.stdout) <= MAX_FILE and result.stdout.startswith(b'\xff\xd8'))
        return result.stdout
    except (OSError, subprocess.SubprocessError):
        raise Failure('bad_request') from None
    finally:
        DECODER.release()


def permitted_url(url, hosts):
    try:
        parts = urlsplit(url)
        return (url.startswith('https://') and parts.netloc in hosts and parts.hostname in hosts
                and not re.search(r'[\s\\\x00-\x1f]', url))
    except ValueError:
        return False


def overlaps(a, b):
    return (all(a[k] == b[k] for k in ('channel', 'slot', 'priority'))
            and max(a['start'], b['start']) < min(a['end'] or float('inf'), b['end'] or float('inf')))


def choose(switches, live, channel, now):
    result = dict.fromkeys(SLOTS)
    if switches['all']:
        for ad in live:
            slot = ad['slot']
            if ad['channel'] != channel or not switches[f'{channel}.{slot}']:
                continue
            if ad['start'] > now or (ad['end'] and ad['end'] <= now):
                continue
            if not result[slot] or ad['priority'] > result[slot]['priority']:
                result[slot] = ad
    return result


class Promotions:
    def __init__(self, store):
        self.store = store
        self.images = store.root / 'promotion-images'
        self.hosts = sorted(set(filter(None, os.getenv('CAPTAE_AD_HOSTS', 'techsync.cn').lower().split(','))))
        with store.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS promo_settings (id INTEGER PRIMARY KEY CHECK(id=1),
                    revision INTEGER NOT NULL, switches TEXT NOT NULL);
                INSERT OR IGNORE INTO promo_settings VALUES (1,0,'{}');
                CREATE TABLE IF NOT EXISTS campaigns (id INTEGER PRIMARY KEY, draft TEXT, live TEXT);
                CREATE TABLE IF NOT EXISTS campaign_versions (campaign INTEGER, version INTEGER,
                    content TEXT NOT NULL, published INTEGER NOT NULL, PRIMARY KEY(campaign, version));
                CREATE TABLE IF NOT EXISTS promotion_events (revision INTEGER PRIMARY KEY, created INTEGER,
                    action TEXT, target TEXT);
            """)

    def upload(self, env):
        data = image_bytes(env)
        name = hashlib.sha256(data).hexdigest() + '.jpg'
        self.images.mkdir(mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.images) as tmp:
            tmp.write(data)
            tmp.flush()
            try:
                os.link(tmp.name, self.images / name)
            except FileExistsError:
                pass
        return {'asset': name}

    def validate(self, data):
        check(isinstance(data, dict))
        ad = {}
        for key, limit in [('channel', 10), ('slot', 10), ('brand', 32), ('title', 48),
                           ('detail', 600), ('url', 600), ('image', 68), ('desktop', 68)]:
            value = data.get(key, '')
            check(isinstance(value, str) and len(value) <= limit and '\x00' not in value)
            try:
                value.encode('utf-8')
            except UnicodeError:
                raise Failure('bad_request') from None
            ad[key] = value.strip()
        check(ad['channel'] in CHANNELS and ad['slot'] in SLOTS and ad['brand'] and ad['title'])
        for key, maximum in [('start', 4102444800), ('end', 4102444800), ('priority', 99)]:
            value = data.get(key, 0)
            check(type(value) is int and 0 <= value <= maximum)
            ad[key] = value
        check(not ad['end'] or ad['start'] < ad['end'])
        check(not ad['url'] or (ad['channel'] == 'web' and not ad['detail'] and permitted_url(ad['url'], self.hosts)))
        check(not ad['desktop'] or ad['channel'] == 'web')
        for name in (ad['image'], ad['desktop'] or ad['image']):
            check(ASSET.fullmatch(name) and (self.images / name).is_file())
        return ad

    @staticmethod
    def settings(db):
        row = db.execute('SELECT revision,switches FROM promo_settings').fetchone()
        return row['revision'], {**dict.fromkeys(SWITCHES, False), **json.loads(row['switches'])}

    @staticmethod
    def live(db):
        return [json.loads(row[0]) for row in db.execute('SELECT live FROM campaigns WHERE live IS NOT NULL')]

    def public(self, query):
        channels = parse_qs(query).get('channel', [])
        check(len(channels) == 1 and channels[0] in CHANNELS)
        with self.store.connect() as db:
            db.execute('BEGIN')
            revision, switches = self.settings(db)
            now = int(time.time())
            selected = choose(switches, self.live(db) if switches['all'] else [], channels[0], now)
        for slot, ad in selected.items():
            if ad:
                selected[slot] = {k: ad[k] for k in ('title','brand','image','desktop','detail','end','url')}
                if ad['url'] and not permitted_url(ad['url'], self.hosts):
                    selected[slot]['url'] = ''
        return dict(selected, revision=revision, now=now)

    def image(self, name, admin=False):
        if not ASSET.fullmatch(name):
            raise Failure('not_found', 404)
        if not admin:
            with self.store.connect() as db:
                db.execute('BEGIN')
                _, switches = self.settings(db)
                live = self.live(db) if switches['all'] else []
                now = int(time.time())
                if not any(ad and name in (ad['image'], ad['desktop']) for c in CHANNELS
                           for ad in choose(switches, live, c, now).values()):
                    raise Failure('not_found', 404)
        return (self.images / name).read_bytes()

    def dashboard(self, db):
        revision, switches = self.settings(db)
        items = {}
        for row in db.execute('SELECT * FROM campaigns ORDER BY id DESC'):
            items[row['id']] = dict(id=row['id'], draft=json.loads(row['draft'] or 'null'),
                                    live=json.loads(row['live'] or 'null'), history=[])
        for row in db.execute('SELECT * FROM campaign_versions ORDER BY version DESC'):
            item = items[row['campaign']]
            if len(item['history']) < 10:
                item['history'].append(dict(version=row['version'], published=row['published'],
                                            content=json.loads(row['content'])))
        return dict(revision=revision, switches=switches, campaigns=list(items.values()), hosts=self.hosts)

    def edit(self, db, data, now):
        action, ident = data.get('action'), data.get('id')
        check(action in ('draft','publish','pause','restore'))
        if ident is None:
            check(action in ('draft','publish'))
            ident = db.execute('INSERT INTO campaigns DEFAULT VALUES').lastrowid
        else:
            check(type(ident) is int and 0 < ident < 2**53)
            check(db.execute('SELECT 1 FROM campaigns WHERE id=?', (ident,)).fetchone())
        if action == 'pause':
            db.execute('UPDATE campaigns SET live=NULL WHERE id=?', (ident,))
            return ident
        campaign = data.get('campaign')
        if action == 'restore':
            version = data.get('version')
            check(type(version) is int and 0 < version < 2**53)
            row = db.execute('SELECT content FROM campaign_versions WHERE campaign=? AND version=?',
                             (ident, version)).fetchone()
            check(row)
            campaign = json.loads(row[0])
        ad = self.validate(campaign)
        content = json.dumps(ad, ensure_ascii=False)
        if action == 'draft':
            db.execute('UPDATE campaigns SET draft=? WHERE id=?', (content, ident))
            return ident
        check(not ad['end'] or ad['end'] > now)
        for row in db.execute('SELECT live FROM campaigns WHERE live IS NOT NULL AND id<>?', (ident,)):
            if overlaps(json.loads(row[0]), ad):
                raise Failure('schedule_conflict', 409)
        db.execute('UPDATE campaigns SET draft=NULL, live=? WHERE id=?', (content, ident))
        db.execute('''INSERT INTO campaign_versions SELECT ?, COALESCE(MAX(version),0)+1, ?, ?
                      FROM campaign_versions WHERE campaign=?''', (ident, content, now, ident))
        return ident

    def manage(self, data=None):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE' if data is not None else 'BEGIN')
            if data is None:
                return self.dashboard(db)
            revision, switches = self.settings(db)
            action, key, enabled = data.get('action'), data.get('key'), data.get('enabled')
            emergency = action == 'switch' and key == 'all' and enabled is False
            if not emergency and (type(data.get('revision')) is not int or data['revision'] != revision):
                raise Failure('conflict', 409)
            now = int(time.time())
            if action == 'switch':
                check(isinstance(key, str) and key in switches and type(enabled) is bool)
                switches[key] = enabled
                target = key + '=' + str(enabled)
            else:
                target = str(self.edit(db, data, now))
            db.execute('UPDATE promo_settings SET revision=?, switches=?', (revision + 1, json.dumps(switches)))
            db.execute('INSERT INTO promotion_events VALUES(?,?,?,?)', (revision + 1, now, action, target))
            return self.dashboard(db)
