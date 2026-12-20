"""Standalone X OAuth test for the AWS operator. No arguments means offline preflight."""
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import stat
import sys
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode

ADDR = ("127.0.0.1", 18787)
HOST = "%s:%d" % ADDR
CALLBACK = "/oauth/x/callback"
REDIRECT = "http://" + HOST + CALLBACK
SCOPES = "tweet.read users.read"
ERRORS = {
    "access_denied", "invalid_client", "invalid_request", "invalid_scope", "invalid_grant",
    "unsupported_grant_type", "unauthorized_client", "client-forbidden", "credits-depleted",
    "not-authorized-for-resource", "resource-not-found", "resource-unavailable", "usage-capped",
    "noncompliant-client", "invalid-token", "disallowed-resource", "unsupported-authentication",
    "too-many-requests", "forbidden", "not-found", "unauthorized", "invalid-parameters",
}


def read_private(path):
    # Never follow a symlink or block on a pipe in place of a credential file.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
        info = os.fstat(src.fileno())
        if info.st_uid != os.getuid() or info.st_mode != (stat.S_IFREG | 0o600) or info.st_size > 4096:
            raise ValueError("unsafe-file")
        return json.load(src)


def configuration(root):
    info = root.lstat()
    if info.st_uid != os.getuid() or info.st_mode != (stat.S_IFDIR | 0o700):
        raise ValueError("unsafe-directory")
    app = read_private(root / "oauth.json")
    if not isinstance(app, dict) or set(app) != {"client_id", "client_secret"}:
        raise ValueError("missing-client")
    if not all(isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9_-]+", s) for s in app.values()):
        raise ValueError("invalid-client")
    posts = read_private(root / "posts.json")
    if not isinstance(posts, list) or not 1 <= len(posts) <= 3:
        raise ValueError("invalid-batch")
    if not all(isinstance(p, str) and re.fullmatch(r"[1-9][0-9]{0,19}", p) for p in posts):
        raise ValueError("invalid-post")
    if len(set(posts)) != len(posts):
        raise ValueError("duplicate-post")
    return app, posts


def error_type(data):
    # Do not echo arbitrary details, tokens or URLs returned by the provider.
    for key in ("type", "error", "title"):
        value = str(data.get(key, "")).split("/")[-1].lower().replace(" ", "-")
        if value in ERRORS:
            return value
        if value == "creditsdepleted":
            return "credits-depleted"
    return "unspecified"


def summary(payload, ids):
    posts = {p["id"]: p for p in payload.get("data", [])}
    media = {m["media_key"]: m for m in payload.get("includes", {}).get("media", [])}
    errors = {e.get("resource_id", e.get("value")): error_type(e) for e in payload.get("errors", [])}
    results = {}
    for pid in ids:
        if pid not in posts:
            results[pid] = {"status": errors.get(pid, "not-returned")}
            continue
        keys = posts[pid].get("attachments", {}).get("media_keys", [])
        files = [media[k] for k in keys if k in media]
        variants = [v for f in files for v in f.get("variants", []) if v.get("url")]
        results[pid] = {
            "status": "post", "attachments": len(keys), "media": len(files),
            "videos": sum(f.get("type") == "video" for f in files),
            "variants": len(variants),
            "mp4": sum(v.get("content_type") == "video/mp4"
                       and v["url"].startswith("https://video.twimg.com/") for v in variants),
        }
    return results


def call(path, auth, body=None):
    # Fixed HTTPS origin. Never follow a redirect carrying a credential.
    conn = http.client.HTTPSConnection("api.x.com", timeout=12)
    try:
        headers = {"Authorization": auth, "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            conn.request("POST", path, urlencode(body), headers)
        else:
            conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        try:
            data = json.loads(response.read(1024 * 1024))
        except ValueError:
            data = {}
        return response.status, data if isinstance(data, dict) else {}
    except (OSError, http.client.HTTPException):
        return 0, {}
    finally:
        conn.close()


class Probe:
    def __init__(self, app, posts, api=call):
        self.client = app["client_id"]
        pair = (self.client + ":" + app["client_secret"]).encode()
        self.basic = "Basic " + base64.b64encode(pair).decode()
        self.posts = posts
        self.api = api
        self.state = secrets.token_urlsafe(32)
        self.sid = secrets.token_urlsafe(32)
        self.verifier = secrets.token_urlsafe(64)
        self.used = False

    def signin(self):
        digest = hashlib.sha256(self.verifier.encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        return "https://x.com/i/oauth2/authorize?" + urlencode({
            "client_id": self.client, "response_type": "code", "redirect_uri": REDIRECT,
            "scope": SCOPES, "state": self.state,
            "code_challenge": challenge, "code_challenge_method": "S256",
        })

    def callback(self, params, sid):
        if self.used or params.get("state") != [self.state] or sid != self.sid:
            return None
        if "error" in params:
            self.used = True
            return {"status": "denied", "error": error_type({"error": params["error"][0]})}
        codes = params.get("code", [])
        if len(codes) != 1 or not codes[0]:
            return None
        self.used = True
        status, grant = self.api("/2/oauth2/token", self.basic, {
            "grant_type": "authorization_code", "code": codes[0], "redirect_uri": REDIRECT,
            "code_verifier": self.verifier, "client_id": self.client,
        })
        token = grant.get("access_token")
        result = {"token_http": status}
        if status != 200 or not token:
            return dict(result, status="token-error", error=error_type(grant))
        try:
            if set(grant.get("scope", "").split()) != set(SCOPES.split()):
                result["status"] = "scope-mismatch"
            else:
                result.update(self.lookup(token))
        except (AttributeError, KeyError, TypeError, ValueError):
            result["status"] = "invalid-response"
        finally:
            self.revoke(token, result)
        return result

    def lookup(self, token):
        query = urlencode({
            "ids": ",".join(self.posts), "expansions": "attachments.media_keys",
            "media.fields": "media_key,type,variants", "tweet.fields": "attachments",
        })
        code, response = self.api("/2/tweets?" + query, "Bearer " + token)
        if code != 200:
            return {"lookup_http": code, "status": error_type(response)}
        return {"lookup_http": code, "status": "queried", "posts": summary(response, self.posts)}

    def revoke(self, token, result):
        path = "/2/oauth2/revoke"
        code, reply = self.api(path, self.basic, {"token": token})
        if code == 400:
            result.update(revoke_initial_http=code, revoke_initial_error=error_type(reply))
            code, reply = self.api(path, self.basic, {
                "token": token, "client_id": self.client, "token_type_hint": "access_token",
            })
        result["revoke_http"] = code
        if code != 200:
            result["revoke_error"] = error_type(reply)


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        # Default access logs would contain the OAuth return code.
        pass

    def respond(self, status, body=None, redirect=None, cookie=None):
        data = json.dumps(body).encode() if body else b""
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Type", "application/json")
        if cookie:
            self.send_header("Set-Cookie", f"x_probe={cookie}; Path=/oauth/x; HttpOnly; SameSite=Lax; Max-Age=900")
        if redirect:
            self.send_header("Location", redirect)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            return self.respond(403)
        server = self.server
        probe = server.probe
        path, _, query = self.path.partition("?")
        if path == "/oauth/x/start" and not probe.used:
            if self.headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin"):
                return self.respond(403)
            return self.respond(302, redirect=probe.signin(), cookie=probe.sid)
        jar = SimpleCookie(self.headers.get("Cookie", ""))
        if "x_probe" not in jar or jar["x_probe"].value != probe.sid:
            return self.respond(403)
        if path == "/oauth/x/result" and server.outcome:
            server.finished = True
            return self.respond(200, server.outcome)
        if path != CALLBACK or probe.used:
            return self.respond(404)
        try:
            params = parse_qs(query, keep_blank_values=True, max_num_fields=12)
        except ValueError:
            return self.respond(400)
        outcome = probe.callback(params, jar["x_probe"].value)
        if outcome is None:
            return self.respond(403)
        server.outcome = outcome
        server.deadline = time.monotonic() + 8
        print(json.dumps(outcome), flush=True)
        self.respond(303, redirect="/oauth/x/result")


def serve(app, posts):
    with HTTPServer(ADDR, Handler) as server:
        server.finished = False
        server.outcome = None
        server.probe = Probe(app, posts)
        server.deadline = time.monotonic() + 900
        server.timeout = 1
        print(json.dumps({"start": "http://" + HOST + "/oauth/x/start"}), flush=True)
        while not server.finished and time.monotonic() < server.deadline:
            server.handle_request()
        if not server.outcome:
            print(json.dumps({"status": "expired"}))
            return 1
        return int(server.outcome["status"] != "queried" or server.outcome.get("revoke_http") != 200)


def main(args, root=None):
    # No environment or saved setting can enable a paid lookup on the next run.
    if args not in ([], ["--authorize"]):
        print(json.dumps({"status": "disabled", "error": "invalid-arguments"}))
        return 2
    try:
        app, posts = configuration(root or Path.home() / ".captae-x-oauth-test")
    except (OSError, ValueError):
        print(json.dumps({"status": "disabled", "configured": False}))
        return 1
    if not args:
        print(json.dumps({"status": "disabled", "configured": True, "posts": len(posts)}))
        return 0
    return serve(app, posts)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
