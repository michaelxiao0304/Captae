"""Opt-in loopback integration across HTTP, real Captae, FFmpeg and album delivery."""
import functools
import json
import os
import subprocess
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen
from wsgiref.simple_server import make_server

from server import Application, Store
from worker import Engine, Worker


@contextmanager
def serving(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:" + str(server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@unittest.skipUnless(os.environ.get("CAPTAE_TEST_HTTP"), "requires loopback, Captae CLI and FFmpeg")
class Loopback(unittest.TestCase):
    def test_files_through_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=96x64",
                            "-f", "lavfi", "-i", "sine=frequency=440", "-t", "0.6", "-c:v", "libx264",
                            "-c:a", "aac", str(source / "fixture.mp4")], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(source / "fixture.mp4"), "-frames:v", "1",
                            str(source / "fixture.jpg")], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(source / "fixture.mp4"), "-c", "copy",
                            "-hls_time", "1", "-hls_list_size", "0", str(source / "video.m3u8")], check=True)
            # A bare playlist can yield neither height nor qualities during CLI
            # probing. Advertise the actual fixture dimensions in a master playlist.
            (source / "fixture.m3u8").write_text(
                "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=200000,RESOLUTION=96x64\nvideo.m3u8\n")
            store = Store(root / "work")
            app = Application(store, lambda code: "fixture-user")
            handler = functools.partial(SimpleHTTPRequestHandler, directory=str(source))
            with serving(ThreadingHTTPServer(("127.0.0.1", 0), handler)) as origin, serving(make_server("127.0.0.1", 0, app)) as api:
                def http(path, body=None, token=""):
                    req = Request(api + "/v1" + path, data=json.dumps(body).encode() if body is not None else None,
                                  headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
                    with urlopen(req) as response:
                        return json.load(response) if response.headers.get_content_type() == "application/json" else response.read()

                token = http("/session", {"code": "test"})["token"]
                engine = Engine()
                worker = Worker(store, engine)
                # Inject the upstream origin at the adapter boundary only; public routes still validate shares.
                def run_job(share, key):
                    job = http("/jobs", {"text": share, "requestId": key}, token)
                    path = "/jobs/" + job["id"]
                    worker.step()
                    parsed = http(path, token=token)
                    self.assertEqual(parsed["state"], "select", parsed)
                    http(path + "/download", {"entry": 0, "quality": ""}, token)
                    worker.step()
                    ready = http(path, token=token)
                    self.assertEqual(ready["state"], "ready", ready)
                    return [http(path + "/files/" + str(i), token=token) for i in range(len(ready["files"]))]

                original = engine.download
                with patch.object(engine, "probe", side_effect=lambda url, d: engine.cli_json("probe", origin+"/fixture.m3u8", d)), \
                     patch.object(engine, "download", side_effect=lambda url, *args: original(origin+"/fixture.m3u8", *args)):
                    video, = run_job("https://www.bilibili.com/video/BV17x411w7KC", "video-fixture-1")
                result = root / "delivered.mp4"
                result.write_bytes(video)
                tracks = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(result)]))
                self.assertEqual([s["codec_name"] for s in tracks["streams"]], ["h264", "aac"])
                media = [{"kind": "image", "url": origin+"/fixture.jpg"}, {"kind": "video", "url": origin+"/fixture.mp4"}]
                with patch.object(engine, "probe", return_value={"title": "mixed", "media": media}), \
                     patch("worker.response", side_effect=lambda url, domains, ref: urlopen(url)):
                    image, clip = run_job("https://www.instagram.com/p/test1234", "album-fixture-1")
                self.assertEqual(image, (source / "fixture.jpg").read_bytes())
                self.assertIn(b"ftyp", clip[:32])
                latest = http("/jobs", token=token)["jobs"][0]["id"]
                script = Path(__file__).resolve().parents[2] / "miniapp/tests/loopback.cjs"
                subprocess.run(["node", str(script), api, latest], check=True)
