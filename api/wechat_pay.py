"""WeChat Pay v3 (ordinary merchant): signed requests, verified responses/notifications.

Imported only when payment credentials are configured. No development payment bypass.
"""
import base64
import fcntl
import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from billing import AMOUNT, allowed
from worker import Failure


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): return None


class WeChatPay:
    def __init__(self, appid, mchid, serial, private_pem, api_key, public_keys, notify_url):
        self.appid, self.mchid, self.serial, self.api_key = appid, mchid, serial, api_key
        self.private = serialization.load_pem_private_key(private_pem, password=None)
        self.keys = {ident: serialization.load_pem_public_key(pem) for ident, pem in public_keys.items()}
        url = urlsplit(notify_url)
        if (len(api_key) != 32 or not isinstance(self.private, rsa.RSAPrivateKey) or self.private.key_size < 2048 or
                not self.keys or any(not isinstance(k, rsa.RSAPublicKey) or k.key_size < 2048 for k in self.keys.values()) or
                url.scheme != 'https' or not url.hostname or url.username or url.query or url.fragment or
                url.path != '/v1/payments/notify'):
            raise ValueError('Invalid WeChat Pay configuration')
        if any(not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', value) for value in (appid, mchid, serial)):
            raise ValueError('Invalid WeChat Pay merchant identifiers')
        self.notify_url = notify_url

    def sign(self, message):
        return base64.b64encode(self.private.sign(message, padding.PKCS1v15(), hashes.SHA256())).decode()

    def verify(self, raw, headers):
        headers = {k.lower(): v for k, v in headers.items()}
        try:
            timestamp, nonce = headers['wechatpay-timestamp'], headers['wechatpay-nonce']
            if abs(time.time() - int(timestamp)) > 300 or not 1 <= len(nonce) <= 128: raise ValueError()
            key = self.keys[headers['wechatpay-serial']]
            signature = base64.b64decode(headers['wechatpay-signature'], validate=True)
            key.verify(signature, f'{timestamp}\n{nonce}\n'.encode() + raw + b'\n', padding.PKCS1v15(), hashes.SHA256())
        except (KeyError, ValueError, TypeError, InvalidSignature):
            raise Failure('invalid_payment_signature', 400) from None

    def request(self, method, path, data=None):
        raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode() if data is not None else b''
        timestamp, nonce = str(int(time.time())), secrets.token_hex(16)
        signature = self.sign(f'{method}\n{path}\n{timestamp}\n{nonce}\n'.encode() + raw + b'\n')
        auth = f'WECHATPAY2-SHA256-RSA2048 mchid="{self.mchid}",nonce_str="{nonce}",timestamp="{timestamp}",serial_no="{self.serial}",signature="{signature}"'
        req = Request('https://api.mch.weixin.qq.com' + path, data=raw if data is not None else None, method=method,
                      headers={'Authorization': auth, 'Content-Type': 'application/json', 'Accept': 'application/json',
                               'User-Agent': 'Captae-Pay/1', 'Wechatpay-Serial': next(iter(self.keys))})
        try:
            with build_opener(NoRedirect).open(req, timeout=8) as response:
                body = response.read(65537)
                if len(body) > 65536: raise ValueError()
                self.verify(body, response.headers)
                result = json.loads(body)
                if not isinstance(result, dict): raise ValueError()
                return result
        except (OSError, ValueError): raise Failure('payment_unavailable', 503) from None

    def query(self, order):
        return self.request('GET', '/v3/pay/transactions/out-trade-no/' + order + '?' + urlencode({'mchid': self.mchid}))

    def parameters(self, prepay):
        timestamp, nonce = str(int(time.time())), secrets.token_hex(16)
        package = 'prepay_id=' + prepay
        return {'timeStamp': timestamp, 'nonceStr': nonce, 'package': package, 'signType': 'RSA',
                'paySign': self.sign(f'{self.appid}\n{timestamp}\n{nonce}\n{package}\n'.encode())}

    def notification(self, raw, headers):
        self.verify(raw, headers)
        try:
            event = json.loads(raw)
            if event['event_type'] != 'TRANSACTION.SUCCESS' or event['resource_type'] != 'encrypt-resource': raise ValueError()
            resource = event['resource']
            if resource['algorithm'] != 'AEAD_AES_256_GCM' or resource['original_type'] != 'transaction': raise ValueError()
            plain = AESGCM(self.api_key).decrypt(resource['nonce'].encode(),
                base64.b64decode(resource['ciphertext'], validate=True), resource.get('associated_data', '').encode())
            result = json.loads(plain)
            if not isinstance(result, dict): raise ValueError()
            return result
        except (ValueError, KeyError, TypeError, AttributeError, InvalidTag):
            raise Failure('invalid_payment', 400) from None


class Payments:
    def __init__(self, store, provider):
        self.store, self.provider = store, provider
        self.locks = store.root / 'payment-locks'; self.locks.mkdir(mode=0o700, exist_ok=True)

    def order(self, db, owner, job):
        row = self.store.get(db, job, owner)
        if owner.startswith('web:') or row['charge'] != 'wechat' or row['state'] != 'select':
            raise Failure('conflict', 409)
        order = db.execute('SELECT * FROM payment_orders WHERE job=?', (job,)).fetchone()
        if not order:
            now = int(time.time())
            db.execute('INSERT INTO payment_orders(id,job,owner,amount,created,expires) VALUES(?,?,?,?,?,?)',
                       (secrets.token_hex(16), job, owner, AMOUNT, now, now + 900))
            db.execute('UPDATE jobs SET expires=? WHERE id=?', (now + 4500, job))
            order = db.execute('SELECT * FROM payment_orders WHERE job=?', (job,)).fetchone()
        return order

    def prepay(self, owner, job):
        # A lock per job prevents duplicate prepay creation, without holding a DB lock during HTTP.
        if not re.fullmatch(r'[0-9a-f]{32}', job): raise Failure('not_found', 404)
        with (self.locks / job).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                order = self.order(db, owner, job)
            if order['state'] == 'paid': return {'paid': True, 'orderId': order['id']}
            if order['expires'] <= time.time() + 60: raise Failure('payment_expired', 409)
            prepay = order['prepay']
            if not prepay:
                result = self.provider.request('POST', '/v3/pay/transactions/jsapi', {
                    'appid': self.provider.appid, 'mchid': self.provider.mchid,
                    'description': 'Multimedia Assistant - link processing', 'out_trade_no': order['id'],
                    'time_expire': datetime.fromtimestamp(order['expires'], timezone.utc).isoformat(),
                    'notify_url': self.provider.notify_url, 'amount': {'total': AMOUNT, 'currency': 'CNY'},
                    'payer': {'openid': owner}})
                prepay = result.get('prepay_id')
                if not isinstance(prepay, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', prepay):
                    raise Failure('payment_unavailable', 503)
                with self.store.connect() as db:
                    db.execute('UPDATE payment_orders SET prepay=? WHERE id=?', (prepay, order['id']))
            return {'orderId': order['id'], 'amount': AMOUNT, 'payment': self.provider.parameters(prepay)}

    def validate(self, order, transaction):
        amount, payer = transaction.get('amount'), transaction.get('payer')
        if (not isinstance(amount, dict) or not isinstance(payer, dict) or
                type(amount.get('total')) is not int or amount['total'] != order['amount'] or amount.get('currency') != 'CNY' or
                payer.get('openid') != order['owner'] or transaction.get('appid') != self.provider.appid or
                transaction.get('mchid') != self.provider.mchid or transaction.get('trade_type') != 'JSAPI' or
                transaction.get('trade_state') != 'SUCCESS' or
                not isinstance(transaction.get('transaction_id'), str) or not 1 <= len(transaction['transaction_id']) <= 64):
            raise Failure('invalid_payment', 400)

    def settle(self, transaction):
        ident = transaction.get('out_trade_no')
        if not isinstance(ident, str): raise Failure('invalid_payment', 400)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            order = db.execute('SELECT * FROM payment_orders WHERE id=?', (ident,)).fetchone()
            if not order: raise Failure('invalid_payment', 400)
            self.validate(order, transaction)
            if order['state'] == 'paid':
                if order['transaction_id'] != transaction['transaction_id']: raise Failure('invalid_payment', 400)
                return
            job = db.execute('SELECT * FROM jobs WHERE id=? AND owner=?', (order['job'], order['owner'])).fetchone()
            reconciliation = ''
            if not job or job['expires'] <= time.time(): reconciliation = 'task_expired'
            elif job['state'] != 'select': reconciliation = 'task_unavailable'
            else: db.execute('UPDATE jobs SET granted=1,expires=? WHERE id=?', (int(time.time()) + 3600, order['job']))
            try:
                db.execute("UPDATE payment_orders SET state='paid',transaction_id=?,paid=?,reconciliation=? WHERE id=?",
                           (transaction['transaction_id'], int(time.time()), reconciliation, ident))
            except sqlite3.IntegrityError: raise Failure('invalid_payment', 400) from None
            self.store.billing.event(db, 'payment_paid', ident)

    def notify(self, raw, headers):
        self.settle(self.provider.notification(raw, headers))

    def check_order(self, order):
        with self.store.connect() as db:
            changed = db.execute('UPDATE payment_orders SET checked=? WHERE id=? AND checked<?',
                                 (int(time.time()), order['id'], time.time() - 5)).rowcount
        if not changed: return
        result = self.provider.query(order['id'])
        if result.get('out_trade_no') != order['id']: raise Failure('invalid_payment', 400)
        if result.get('trade_state') == 'SUCCESS': self.settle(result)

    def reconcile(self):
        # Persisted query times keep a restart from flooding the merchant API.
        with self.store.connect() as db:
            orders = db.execute("SELECT * FROM payment_orders WHERE state='pending' AND created>? AND checked<? ORDER BY checked LIMIT 20",
                                (time.time() - 7 * 86400, time.time() - 60)).fetchall()
        failed = 0
        for order in orders:
            try: self.check_order(order)
            except Failure: failed += 1
        return {'checked': len(orders), 'failed': failed}

    def confirm(self, owner, job):
        with self.store.connect() as db:
            self.store.get(db, job, owner)
            order = db.execute('SELECT * FROM payment_orders WHERE job=? AND owner=?', (job, owner)).fetchone()
        if not order: raise Failure('not_found', 404)
        if order['state'] != 'paid':
            self.check_order(order)
        with self.store.connect() as db: row = self.store.get(db, job, owner)
        return {'paid': allowed(row)}


def from_env(store):
    if not os.environ.get('WECHAT_PAY_MCH_ID'): return None
    if store.delegation_key: raise ValueError('Payments belong on the gateway only')
    public_keys = json.loads(os.environ['WECHAT_PAY_PUBLIC_KEYS'])  # key ID -> PEM path, allows key rotation.
    provider = WeChatPay(os.environ['WECHAT_APP_ID'], os.environ['WECHAT_PAY_MCH_ID'], os.environ['WECHAT_PAY_SERIAL'],
                        Path(os.environ['WECHAT_PAY_PRIVATE_KEY']).read_bytes(), os.environ['WECHAT_PAY_API_V3_KEY'].encode(),
                        {ident: Path(path).read_bytes() for ident, path in public_keys.items()}, os.environ['WECHAT_PAY_NOTIFY_URL'])
    return Payments(store, provider)


if __name__ == '__main__':
    from server import store_from_env
    payments = from_env(store_from_env())
    print(json.dumps(payments.reconcile() if payments else {'configured': False}))
