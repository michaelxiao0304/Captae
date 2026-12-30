"""Route domestic work locally; delegate foreign jobs to a fixed, trusted AWS API."""
import base64
import hashlib
import hmac
import http.client
import json
import logging
import re
import socket
import time
from downloads import requested
from progress import public as public_progress
from urllib.parse import urlsplit

from worker import Failure, MAX_FILE


def backend_for_url(url):
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return "local" if host in {"bilibili.com", "b23.tv", "xiaohongshu.com", "xhslink.com", "xhslink.cn",
                               "douyin.com", "v.douyin.com", "iesdouyin.com", "weibo.com", "m.zhibo8.com"} else "aws"


def remote_owner(job):
    # Jobs created before the migration keep their original binding until expiry.
    return job["relay_owner"] or job["owner"]


def sign_owner(owner, key):
    payload = json.dumps({"owner": owner, "expires": int(time.time()) + 60}, separators=(",", ":")).encode()
    encoded = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    signature = hmac.new(key.encode(), encoded.encode(), hashlib.sha256).hexdigest()
    return "relay." + encoded + "." + signature


def verify_owner(token, key):
    try:
        prefix, encoded, signature = token.split(".")
        expected = hmac.new(key.encode(), encoded.encode(), hashlib.sha256).hexdigest()
        if not key or prefix != "relay" or not hmac.compare_digest(signature, expected):
            raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        owner, expires = data["owner"], data["expires"]
        if not isinstance(owner, str) or not 0 < len(owner) <= 256 or type(expires) is not int:
            raise ValueError()
        if not time.time() < expires <= time.time() + 90:
            raise ValueError()
        return owner
    except (ValueError, KeyError, TypeError):
        raise Failure("unauthorized", 401) from None


class Connection(http.client.HTTPSConnection):
    def __init__(self, host, port, address, timeout):
        super().__init__(host, port, timeout=timeout)
        self.address = address

    def connect(self):
        if not self.address:
            return super().connect()
        raw = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


class RemoteFile:
    def __init__(self, connection, response):
        self.connection, self.response = connection, response
        self.mime = response.getheader("Content-Type", "")
        self.content_range = response.getheader('Content-Range', '')
        try:
            self.size = int(response.getheader("Content-Length", "0"))
            if self.mime not in ("image/jpeg", "image/png", "image/gif", "video/mp4") or not 0 < self.size <= MAX_FILE:
                raise ValueError()
            if response.status == 206:
                match = re.fullmatch(r'bytes ([0-9]+)-([0-9]+)/([0-9]+)', self.content_range)
                if not match:
                    raise ValueError()
                first, last, total = map(int, match.groups())
                if not 0 <= first <= last < total <= MAX_FILE or last - first + 1 != self.size:
                    raise ValueError()
            elif self.content_range:
                raise ValueError()
        except ValueError:
            self.close()
            raise Failure("network", 503) from None

    def __iter__(self):
        try:
            while chunk := self.response.read(65536):
                yield chunk
        finally:
            self.close()

    def close(self):
        self.response.close()
        self.connection.close()


class RelayClient:
    def __init__(self, origin, key, address=""):
        parsed = urlsplit(origin)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or
                parsed.path not in ("", "/") or parsed.query or parsed.fragment or len(key) < 32):
            raise ValueError("A fixed HTTPS origin and relay key are required")
        self.host, self.port, self.address, self.key = parsed.hostname, parsed.port or 443, address, key

    def open(self, owner, method, path, body=None, byte_range=None):
        connection = Connection(self.host, self.port, self.address, timeout=20)
        headers = {"Authorization": "Bearer " + sign_owner(owner, self.key), "Content-Type": "application/json"}
        if byte_range:
            if not re.fullmatch(r'bytes=[0-9]{0,20}-[0-9]{0,20}', byte_range):
                raise Failure('bad_range', 416)
            headers['Range'] = byte_range
        try:
            connection.request(method, "/v1" + path, body=None if body is None else json.dumps(body).encode(), headers=headers)
            response = connection.getresponse()
            if response.status in (200, 202, 206):
                return connection, response
            code = {404: "not_found", 410: "expired", 416: 'bad_range', 429: "rate_limited"}.get(response.status, "network")
            response.close()
            connection.close()
            raise Failure(code, 503 if code == "network" else response.status)
        except (OSError, http.client.HTTPException):
            connection.close()
            raise Failure("network", 503) from None

    def request(self, owner, method, path, body=None):
        connection, response = self.open(owner, method, path, body)
        try:
            raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError()
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except (ValueError, OSError, http.client.HTTPException):
            raise Failure("network", 503) from None
        finally:
            response.close()
            connection.close()

    @staticmethod
    def path(job):
        if not isinstance(job, str) or not re.fullmatch(r"[0-9a-f]{32}", job):
            raise Failure("network", 503)
        return "/jobs/" + job

    def create(self, owner, url, request):
        return self.request(owner, "POST", "/jobs", {"text": url, "requestId": request})

    def download(self, owner, job, entry, quality, entries=None):
        selection = {'entries': entries} if entries is not None else {'entry': entry}
        return self.request(owner, 'POST', self.path(job) + '/download', {**selection, 'quality': quality})

    def get(self, owner, job):
        return self.request(owner, "GET", self.path(job))

    def file(self, owner, job, index, byte_range=None):
        return RemoteFile(*self.open(owner, "GET", self.path(job) + "/files/" + str(index), byte_range=byte_range))

    def preview(self, owner, job, index):
        return RemoteFile(*self.open(owner, 'GET', self.path(job) + '/previews/' + str(index)))


class RelayWorker:
    def __init__(self, store, client):
        self.store, self.client = store, client

    def wait(self, owner, remote, target, seconds, progress=None):
        deadline = time.monotonic() + seconds
        while remote.get('state') not in (target, 'ready', 'failed'):
            if progress: progress(remote)
            if target == 'ready' and remote.get('state') == 'select' and remote.get('error'): break
            if time.monotonic() >= deadline:
                raise Failure("timeout")
            time.sleep(0.8)
            remote = self.client.get(owner, remote["id"])
        if remote.get("state") == "failed":
            code = remote.get("error", "download_failed")
            raise Failure(code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,32}", code) else "download_failed")
        return remote

    def step(self, lane=None):
        if lane is None:
            self.store.cleanup()
        job = self.store.claim("aws", lane)
        if not job:
            return False
        try:
            owner = remote_owner(job)
            previous = None

            def progress(value):
                nonlocal previous
                fields = {'progress': json.dumps(public_progress(value.get('progress')))}
                if job['state'] == 'download_queued':
                    fields.update(files=json.dumps(value.get('files', [])),
                                  download_errors=json.dumps(value.get('downloadErrors', {})))
                if fields != previous:
                    self.store.update(job['id'], **fields)
                    previous = fields

            if job["state"] == "probe_queued":
                remote = (self.client.get(owner, job["remote_id"]) if job["remote_id"] else
                          self.client.create(owner, job["url"], "relay-" + job["id"]))
                RelayClient.path(remote.get("id"))
                self.store.update(job["id"], remote_id=remote["id"])
                remote = self.wait(owner, remote, "select", 480, progress)
            else:
                remote = self.client.download(owner, job['remote_id'], job['entry'], job['quality'], requested(job))
                remote = self.wait(owner, remote, 'ready', 2400, progress)
            choices = {key: remote[key] for key in ("entries", "qualities", "album") if key in remote}
            self.store.update(job["id"], state=remote["state"], title=remote.get("title", ""),
                              choices=json.dumps(choices), files=json.dumps(remote.get('files', [])), error=remote.get('error', ''),
                              download_errors=json.dumps(remote.get('downloadErrors', {})))
        except Failure as error:
            if job['state'] == 'probe_queued': self.store.update(job['id'], state='failed', error=error.code)
            else: self.store.fail_download(job['id'], error.code)
        except Exception:
            logging.exception("Relay error for job %s", job["id"])
            if job['state'] == 'probe_queued': self.store.update(job['id'], state='failed', error='worker_error')
            else: self.store.fail_download(job['id'], 'worker_error')
        return True
