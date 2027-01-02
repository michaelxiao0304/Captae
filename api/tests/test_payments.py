import base64
import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from server import Store
from worker import Failure
from wechat_pay import WeChatPay, Payments

class PaymentsSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name)); self.store.billing.set_enabled(True)
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private = self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        public = self.key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.provider = WeChatPay('wx-test', 'merchant-test', 'ABC123', private, b'k' * 32,
                                 {'PUB_KEY_ID_TEST': public}, 'https://example.test/v1/payments/notify')
        self.pay = Payments(self.store, self.provider)
        self.job = self.store.create('openid-alice', {'text': 'https://x.com/jack/status/20', 'requestId': 'payment-001'})['id']
        # Legacy fixture only. Current mini program jobs cannot create orders.
        self.store.update(self.job, charge='wechat', state='select', choices=json.dumps({'entries': [{'n': 0, 'kind': 'video'}]}))

    def prepay(self):
        with patch.object(self.provider, 'request', return_value={'prepay_id': 'wx-prepay'}) as call:
            response = self.pay.prepay('openid-alice', self.job)
            request = call.call_args.args[2]
            self.assertEqual(request['amount'], {'total': 50, 'currency': 'CNY'})
            self.assertEqual(request['payer']['openid'], 'openid-alice')
        return response

    def transaction(self, order):
        return {'out_trade_no': order, 'appid': 'wx-test', 'mchid': 'merchant-test', 'trade_type': 'JSAPI',
                'trade_state': 'SUCCESS', 'transaction_id': 'transaction-123', 'payer': {'openid': 'openid-alice'},
                'amount': {'total': 50, 'currency': 'CNY'}}

    def notification(self, transaction):
        nonce = b'123456789012'; aad = b'transaction'
        encrypted = AESGCM(b'k' * 32).encrypt(nonce, json.dumps(transaction).encode(), aad)
        raw = json.dumps({'event_type': 'TRANSACTION.SUCCESS', 'resource_type': 'encrypt-resource', 'resource': {
            'algorithm': 'AEAD_AES_256_GCM', 'original_type': 'transaction', 'nonce': nonce.decode(),
            'associated_data': aad.decode(), 'ciphertext': base64.b64encode(encrypted).decode()}}).encode()
        timestamp = str(int(time.time()))
        signature = self.key.sign(timestamp.encode() + b'\nnonce\n' + raw + b'\n', padding.PKCS1v15(), hashes.SHA256())
        headers = {'Wechatpay-Serial': 'PUB_KEY_ID_TEST', 'Wechatpay-Timestamp': timestamp,
                   'Wechatpay-Nonce': 'nonce', 'Wechatpay-Signature': base64.b64encode(signature).decode()}
        return raw, headers

    def test_callback_is_verified_decrypted_validated_and_idempotent(self):
        order = self.prepay()['orderId']
        with patch.object(self.provider, 'request') as request:
            self.assertEqual(self.pay.prepay('openid-alice', self.job)['orderId'], order)
            request.assert_not_called()
        raw, headers = self.notification(self.transaction(order))
        self.pay.notify(raw, headers); self.pay.notify(raw, headers)
        self.assertEqual(self.store.list_jobs('openid-alice')[0]['state'], 'select')
        self.assertEqual(self.store.select('openid-alice', self.job, {})['state'], 'download_queued')
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM billing_events WHERE event='payment_paid'").fetchone()[0], 1)

    def test_forged_signature_unknown_key_stale_and_tampered_body_rejected(self):
        order = self.prepay()['orderId']; raw, headers = self.notification(self.transaction(order))
        for key, value in [('Wechatpay-Serial', 'UNKNOWN'), ('Wechatpay-Timestamp', '1'), ('Wechatpay-Signature', 'WECHATPAY/SIGNTEST/invalid')]:
            with self.assertRaises(Failure): self.pay.notify(raw, {**headers, key: value})
        with self.assertRaises(Failure): self.pay.notify(raw + b' ', headers)
        self.assertEqual(self.store.list_jobs('openid-alice')[0]['error'], 'task_unavailable')

    def test_signed_wrong_amount_owner_merchant_app_and_transaction_rejected(self):
        order = self.prepay()['orderId']
        for field, value in [('amount', {'total': 1, 'currency': 'CNY'}), ('payer', {'openid': 'bob'}),
                             ('mchid', 'other'), ('appid', 'other'), ('trade_type', 'NATIVE'), ('transaction_id', '')]:
            transaction = {**self.transaction(order), field: value}
            with self.assertRaises(Failure): self.pay.notify(*self.notification(transaction))
        self.assertEqual(self.store.list_jobs('openid-alice')[0]['error'], 'task_unavailable')

    def test_cross_owner_and_empty_jobs_cannot_pay(self):
        with self.assertRaises(Failure): self.pay.prepay('openid-bob', self.job)
        with self.assertRaises(Failure): self.pay.prepay('web:alice', self.job)
        self.store.update(self.job, state='failed', error='no_media')
        with self.assertRaises(Failure): self.pay.prepay('openid-alice', self.job)

    def test_late_callback_kept_for_manual_reconciliation_after_task_expiry(self):
        order = self.prepay()['orderId']
        with self.store.connect() as db: db.execute('UPDATE jobs SET expires=0 WHERE id=?', (self.job,))
        self.store.cleanup()
        self.pay.notify(*self.notification(self.transaction(order)))
        with self.store.connect() as db:
            result = db.execute('SELECT state,reconciliation FROM payment_orders WHERE id=?', (order,)).fetchone()
        self.assertEqual(tuple(result), ('paid', 'task_expired'))

    def test_active_query_recovers_missing_callback_and_reconciliation_survives_restart(self):
        order = self.prepay()['orderId']
        with patch.object(self.provider, 'query', return_value=self.transaction(order)):
            self.assertTrue(self.pay.confirm('openid-alice', self.job)['paid'])
        reopened = Store(self.store.root)
        self.assertEqual(reopened.list_jobs('openid-alice')[0]['state'], 'select')

    def test_reconciler_verifies_and_settles_without_user_polling(self):
        order = self.prepay()['orderId']
        with patch.object(self.provider, 'query', return_value=self.transaction(order)):
            self.assertEqual(self.pay.reconcile(), {'checked': 1, 'failed': 0})
        self.assertEqual(self.store.list_jobs('openid-alice')[0]['state'], 'select')
        self.assertEqual(self.pay.reconcile(), {'checked': 0, 'failed': 0})
