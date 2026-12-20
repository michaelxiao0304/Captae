"""All X and browser responses are local fixtures. No credentials or sockets needed."""
import base64
import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import probe

POSTS = ["101", "102", "103"]
APP = {"client_id": "fixture", "client_secret": "private_app_secret"}


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.credentials = self.root / "oauth.json"
        self.posts = self.root / "posts.json"
        self.credentials.write_text(json.dumps(APP))
        self.posts.write_text(json.dumps(POSTS))
        self.credentials.chmod(0o600)
        self.posts.chmod(0o600)

    def check(self, *args, expected=0):
        with patch("probe.serve") as serve, patch("socket.socket") as socket:
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(probe.main(list(args), self.root), expected)
            serve.assert_not_called()
            socket.assert_not_called()
        self.assertNotIn("private", output.getvalue())
        self.assertNotIn(APP["client_id"], output.getvalue())
        return json.loads(output.getvalue())

    def test_default_never_starts_oauth(self):
        with patch.dict(os.environ, {"X_OAUTH_ENABLED": "1"}):
            result = self.check()
        self.assertEqual(result, {"status": "disabled", "configured": True, "posts": 3})
        self.check("--auth", expected=2)
        self.check("--authorize", "--extra", expected=2)

    def test_unsafe_configuration_stays_off(self):
        self.credentials.chmod(0o644)
        self.check("--authorize", expected=1)
        self.credentials.chmod(0o600)
        self.posts.write_text('["11", "22", "33", "44"]')
        self.check("--authorize", expected=1)
        self.posts.write_text('["101", "not-an-id"]')
        self.check("--authorize", expected=1)
        self.posts.write_text(json.dumps(POSTS))
        self.credentials.write_text('{"client_secret":"private"}')
        self.check("--authorize", expected=1)
        self.credentials.unlink()
        self.credentials.symlink_to(self.posts)
        self.check("--authorize", expected=1)

    def test_only_explicit_argument_can_start_one_run(self):
        with patch("probe.serve") as serve:
            probe.main(["--authorize"], self.root)
            serve.assert_called_once_with(APP, POSTS)
        self.check()


class OAuthTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.scopes = "users.read tweet.read"
        self.grant_status = 200
        self.revoke_status = 200
        self.payload = (402, {"type": "https://api.x.com/2/problems/credits-depleted",
                              "detail": "private API error"})
        self.flow = probe.Probe(APP, POSTS, self.fake)
        self.callback = {"state": [self.flow.state], "code": ["private_grant"]}

    def fake(self, path, auth, body=None):
        self.calls.append((path, auth, body))
        if path == "/2/oauth2/token":
            return self.grant_status, {"access_token": "private_token", "scope": self.scopes}
        if path == "/2/oauth2/revoke":
            code = 200 if body.get("client_id") == APP["client_id"] else self.revoke_status
            return code, {"error": "invalid_request", "error_description": "private_detail"}
        if path.startswith("/2/tweets?"):
            return self.payload
        self.fail("unexpected endpoint")

    def run_callback(self):
        result = self.flow.callback(self.callback, self.flow.sid)
        self.assertNotIn("private", json.dumps(result))
        return result

    def test_pkce_and_read_only(self):
        url = urlsplit(self.flow.signin())
        self.assertEqual(url.hostname, "x.com")
        args = parse_qs(url.query)
        self.assertEqual(args["scope"], ["tweet.read users.read"])
        self.assertEqual(args["redirect_uri"], ["http://127.0.0.1:18787/oauth/x/callback"])
        self.assertEqual(args["code_challenge_method"], ["S256"])
        self.run_callback()
        verifier = self.calls[0][2]["code_verifier"]
        digest = hashlib.sha256(verifier.encode()).digest()
        self.assertEqual(base64.urlsafe_b64encode(digest).decode().rstrip("="), args["code_challenge"][0])

    def test_wrong_session_or_ambiguous_callback(self):
        for bad in ({}, dict(self.callback, state=["other"]), dict(self.callback, code=["1", "2"]),
                    dict(self.callback, state=self.callback["state"] * 2)):
            self.assertIsNone(self.flow.callback(bad, self.flow.sid))
        self.assertIsNone(self.flow.callback(self.callback, "other"))
        self.assertFalse(self.calls)

    def test_denied_never_queries(self):
        self.callback["error"] = ["access_denied"]
        self.assertEqual(self.run_callback()["status"], "denied")
        self.assertIsNone(self.run_callback())
        self.assertFalse(self.calls)

    def test_bad_grant_never_queries(self):
        self.grant_status = 401
        self.assertEqual(self.run_callback()["status"], "token-error")
        self.assertEqual(len(self.calls), 1)

    def test_extra_scope_revokes_without_lookup(self):
        self.scopes += " offline.access"
        self.assertEqual(self.run_callback()["status"], "scope-mismatch")
        self.assertEqual([c[0] for c in self.calls], ["/2/oauth2/token", "/2/oauth2/revoke"])

    def test_credit_failure_no_replay_or_paid_retry(self):
        result = self.run_callback()
        self.assertEqual(result["lookup_http"], 402)
        self.assertEqual(result["status"], "credits-depleted")
        self.assertEqual(result["revoke_http"], 200)
        self.assertIsNone(self.run_callback())
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.calls[1][1], "Bearer private_token")
        self.assertEqual(parse_qs(urlsplit(self.calls[1][0]).query)["ids"], [",".join(POSTS)])
        self.assertEqual(self.calls[2][2]["token"], "private_token")

    def test_revoke_400_retries_cleanup_only(self):
        self.revoke_status = 400
        result = self.run_callback()
        self.assertEqual(result["revoke_initial_http"], 400)
        self.assertEqual(result["revoke_http"], 200)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.calls[3][0], "/2/oauth2/revoke")
        self.assertEqual(self.calls[3][2]["token"], "private_token")

    def test_mixed_results_only_expose_counts(self):
        self.payload = (200, {
            "data": [{"id": "101", "attachments": {"media_keys": ["m"]}, "text": "private"},
                     {"id": "102"}],
            "includes": {"media": [{"media_key": "m", "type": "video", "variants": [
                {"content_type": "video/mp4", "url": "https://video.twimg.com/private"}]}]},
            "errors": [{"resource_id": "103", "type": "https://api.x.com/2/problems/not-authorized-for-resource"}],
        })
        result = self.run_callback()["posts"]
        self.assertEqual(result["101"]["mp4"], 1)
        self.assertEqual(result["102"]["media"], 0)
        self.assertEqual(result["103"]["status"], "not-authorized-for-resource")

    def test_invalid_lookup_still_revokes(self):
        self.payload = (200, {"data": [None]})
        result = self.run_callback()
        self.assertEqual(result["status"], "invalid-response")
        self.assertEqual(result["revoke_http"], 200)

    def test_http_flow_without_network(self):
        server = SimpleNamespace(probe=self.flow, outcome=None, finished=False)

        def get(path, cookie="", host=probe.HOST):
            request = f"GET {path} HTTP/1.1\r\nHost: {host}\r\nCookie: {cookie}\r\n\r\n"
            response = io.BytesIO()
            connection = SimpleNamespace(makefile=lambda *args: io.BytesIO(request.encode()),
                                         sendall=response.write, settimeout=lambda timeout: None)
            with contextlib.redirect_stdout(io.StringIO()) as logs:
                probe.Handler(connection, ("127.0.0.1", 9999), server)
            self.assertNotIn("private", logs.getvalue())
            headers, body = response.getvalue().decode().split("\r\n\r\n", 1)
            self.assertNotIn("private", headers + body)
            lines = headers.split("\r\n")
            return int(lines[0].split()[1]), dict(line.split(": ", 1) for line in lines[1:]), body

        start = "/oauth/x/start"
        self.assertEqual(get(start, host="other.invalid")[0], 403)
        status, headers, _ = get(start)
        self.assertEqual(status, 302)
        self.assertTrue(headers["Location"].startswith("https://x.com/i/oauth2/authorize?"))
        cookie = headers["Set-Cookie"].split(";")[0]
        url = "/oauth/x/callback?code=private_grant&state=" + self.flow.state
        self.assertEqual(get(url)[0], 403)
        status, headers, _ = get(url, cookie)
        self.assertEqual(status, 303)
        self.assertEqual(get(url, cookie)[0], 404)
        self.assertEqual(get(headers["Location"])[0], 403)
        self.assertEqual(json.loads(get(headers["Location"], cookie)[2])["lookup_http"], 402)
        self.assertTrue(server.finished)


if __name__ == "__main__":
    unittest.main()
