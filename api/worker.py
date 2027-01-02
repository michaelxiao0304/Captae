"""Resolve supported post URLs and run the existing Captae CLI in a private job directory."""
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import progress
import media_guard
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from media import CDNS, MOBILE_AGENT, Failure, gallery_media, public_album, response, site
from media import check_page_path, safe_remote, source_http_error
from bilibili import resolve as bilibili_resolve
from douyin import resolve as douyin_resolve
import zhibo8
from previews import make_previews, MAX_PREVIEW_SOURCE
from downloads import requested

MAX_FILE = 190 * 1024 * 1024
MAX_WORK = 3 * MAX_FILE
POSTS = {
    "bilibili.com": r"/(?:(?:[a-z]{2}(?:-[A-Za-z]+)?/)?video/(?:BV[0-9A-Za-z]{10}|av[0-9]+)|opus/[0-9]+|read/cv[0-9]+)",
    "x.com": r"/(?:[A-Za-z0-9_]{1,15}|i/web)/status/[0-9]+(?:/(?:video|photo)/[1-4])?",
    "instagram.com": r"/(?:[A-Za-z0-9_.]+/)?(?:reel|reels|p|tv)/[A-Za-z0-9_-]+",
    "threads.com": r"/(?:@[A-Za-z0-9_.]+/post|t)/[A-Za-z0-9_-]+",
    "tiktok.com": r"/@[A-Za-z0-9_.-]+/(?:video|photo)/[0-9]+",
    "douyin.com": r"/(?:video|note)/[0-9]{1,20}",
    "weibo.com": r"/(?:[0-9]{1,20}|detail|status)/(?:[0-9]{10,20}|[A-Za-z0-9]{8,12})",
    "xiaohongshu.com": r"/(?:explore|discovery/item|search_result|user/profile/[0-9a-fA-F]{24})/[0-9a-fA-F]{24}",
}
ALIASES = {"threads.net": "threads.com", "twitter.com": "x.com", "rednote.com": "xiaohongshu.com",
           "m.bilibili.com": "bilibili.com", "m.weibo.cn": "weibo.com", "m.weibo.com": "weibo.com",
           "weibo.cn": "weibo.com"}
XHS_SHORT_PATH = r"/(?:[A-Za-z0-9]+/)?[A-Za-z0-9]+"
XHS_SHORT_HOSTS = ("xhslink.com", "xhslink.cn")
SHORT = {"b23.tv": r"/[A-Za-z0-9]+", **dict.fromkeys(XHS_SHORT_HOSTS, XHS_SHORT_PATH),
         "v.douyin.com": r"/[A-Za-z0-9_-]{1,128}",
         "vt.tiktok.com": r"/[A-Za-z0-9]+", "vm.tiktok.com": r"/[A-Za-z0-9]+", "tiktok.com": r"/t/[A-Za-z0-9]+",
         "threads.com": r"/share/[A-Za-z0-9_-]+", "instagram.com": r"/share/(?:reel/|p/)?[A-Za-z0-9_-]+"}


def source_url(text, *, web=False):
    if not isinstance(text, str) or len(text) > 4096:
        raise Failure("invalid_link")
    found = re.search(r'https?://[^\s<>"【】「」，。！？、]+', text)
    if not found:
        raise Failure("invalid_link")
    try:
        u = urlsplit(found.group().rstrip(".,;!?)）]"))
        if u.username is not None or u.password is not None or u.port is not None or "\\" in u.netloc:
            raise Failure("invalid_link")
    except ValueError:
        raise Failure("invalid_link") from None
    host = (u.hostname or "").removeprefix("www.")
    host = ALIASES.get(host, host)
    path = u.path.rstrip("/")
    # Keep this opt-in out of short-link redirects and non-browser sessions.
    if web and u.hostname == zhibo8.HOST and re.fullmatch(zhibo8.SHORT_VIDEO, path):
        return urlunsplit(("https", zhibo8.HOST, path, "", ""))
    if host in ("iesdouyin.com", "douyin.com") and path.startswith("/share/"):
        host, path = "douyin.com", path.removeprefix("/share")
    if host == "t.bilibili.com" and re.fullmatch(r"/[0-9]+", path):
        host, path = "bilibili.com", "/opus" + path
    if host == "bilibili.com" and re.fullmatch(r"/dynamic/[0-9]+", path):
        path = path.replace("/dynamic/", "/opus/")
    if host in SHORT and re.fullmatch(SHORT[host], path):
        share_host = "www." + host if host in ("threads.com", "instagram.com", "tiktok.com") else host
        return urlunsplit(("https", share_host, path, "", ""))
    if host not in POSTS or not re.fullmatch(POSTS[host], path):
        raise Failure("unsupported")
    # Only preserve fields used to identify the media or its share permission.
    fields = {"bilibili.com": {"p"}, "xiaohongshu.com": {"xsec_token", "xsec_source"}}.get(host, set())
    query = [(k, v) for k, v in parse_qsl(u.query) if k in fields and len(v) <= 512]
    return urlunsplit(("https", host if host in ("x.com", "weibo.com") else "www." + host, path, urlencode(query), ""))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def resolve_short(url):
    opener = build_opener(NoRedirect())
    for _ in range(5):
        u = urlsplit(url)
        article = u.hostname == "www.bilibili.com" and u.path.startswith("/read/cv")
        if not article and not re.fullmatch(SHORT.get(site(url), r"(?!)"), u.path):
            return url
        try:
            douyin = u.hostname == "v.douyin.com"
            request = Request(url + "/" if article or douyin else url,
                              headers={"User-Agent": MOBILE_AGENT if douyin else "Mozilla/5.0", "Referer": url})
            with opener.open(request, timeout=12):
                if article:
                    return url
                raise Failure("unavailable")
        except HTTPError as err:
            with err:
                xhs = site(url) in XHS_SHORT_HOSTS
                if err.code not in (301, 302, 303, 307, 308) or not err.headers.get("Location"):
                    if xhs and err.code >= 400:
                        raise source_http_error(err.code) from None
                    raise Failure("unavailable") from None
                # Validate each hop before issuing another request.
                target = urljoin(url, err.headers["Location"])
                if xhs:
                    check_page_path(safe_remote(target, (*XHS_SHORT_HOSTS, "xiaohongshu.com", "rednote.com")))
                url = source_url(target)
                if douyin and site(url) not in ("v.douyin.com", "douyin.com"):
                    raise Failure("unsupported")
        except OSError:
            raise Failure("network") from None
    raise Failure("unavailable")


def kill_tree(process):
    # Captae may put its own children in separate process groups.
    tree = subprocess.check_output(["ps", "-A", "-o", "pid=,ppid="], text=True)
    pairs = [tuple(map(int, line.split())) for line in tree.splitlines() if line.strip()]
    pending = [process.pid]
    for parent in pending:
        pending.extend(pid for pid, ppid in pairs if ppid == parent)
    for pid in reversed(pending):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def xhs_image_probe(code, fail):
    if not isinstance(fail, dict):
        return False
    # CLI 0.4 exposes image_post. 0.5 reclassifies it as a desktop sign-in
    # suggestion and only keeps this marker in fail.raw (engine/ytdlp.rs).
    if code == "unsupported":
        return fail.get("reason") == "image_post"
    raw = fail.get("raw")
    return code == "need_login" and isinstance(raw, str) and raw.startswith(
        "xiaohongshu image note needs sign-in in Captae: ")


def command_error(args, payload, default):
    try:
        result = json.loads(payload)
        code = result.get("code") or next((i["error"]["code"] for i in result.get("items", []) if i.get("error")), default)
        if (len(args) >= 3 and args[1] == "probe" and site(args[2]) == "xiaohongshu.com"
                and xhs_image_probe(code, result.get("fail"))):
            return "xhs_images_unavailable"
    except (ValueError, KeyError, TypeError, AttributeError):
        return default
    return code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,32}", code) else default


def run_command(args, directory, env, timeout, error, cost=media_guard.CLI_COST):
    def execute(group):
        return _execute(args, directory, env, timeout, error, group)
    return media_guard.run(cost, execute)


def _execute(args, directory, env, timeout, error, group):
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryFile(dir=directory) as output:
        process = subprocess.Popen(group.wrap(args) if group else args, stdout=output,
                                   stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                   env=env, cwd=directory, start_new_session=True)
        try:
            while process.poll() is None:
                if group:
                    group.check()
                if time.monotonic() >= deadline:
                    raise Failure("timeout")
                if output.tell() > 8 * 1024 * 1024:
                    raise Failure("too_large")
                size = output_bytes = 0
                for path in directory.rglob("*"):
                    try:
                        if path.is_file():
                            length = path.stat().st_size
                            size += length
                            if path.is_relative_to(directory / 'out'):
                                output_bytes += length
                    except FileNotFoundError:
                        pass  # CLI may rename partial files during this walk.
                if size > MAX_WORK:
                    raise Failure("too_large")
                if output_bytes and args[1:2] == ['download']:
                    progress.report('transfer', bytes=output_bytes)
                try:
                    process.wait(timeout=0.25)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if process.poll() is None:
                if group:
                    process.kill()
                    group.kill()
                    process.wait(timeout=5)
                else:
                    kill_tree(process)
        output.seek(0)
        payload = output.read(8 * 1024 * 1024 + 1)
        if len(payload) > 8 * 1024 * 1024:
            raise Failure("too_large")
        if group and process.returncode == 125:
            raise Failure('busy', 503)
        if process.returncode:
            raise Failure(command_error(args, payload, error))
        return payload


class Engine:
    def __init__(self):
        self.cli = os.environ.get("CAPTAE_BIN", "captae")

    @staticmethod
    def can_use_bilibili_fallback(url, error=None):
        return (site(url) == 'bilibili.com' and '/video/' in url and
                (media_guard.prefer_lightweight() if error is None else
                 error.code in ('unsupported', 'no_media', 'download_failed', 'unknown', 'blocked')))

    def cli_json(self, action, url, directory, flags=(), timeout=None):
        home = directory / "home"
        data = home / "data"
        data.mkdir(parents=True, exist_ok=True)
        (data / "settings.json").write_text(json.dumps({"autoUpdate": False, "appAutoUpdate": False}))
        env = {"PATH": os.environ["PATH"], "HOME": str(home), "CAPTAE_HOME": str(home),
               "CAPTAE_TEST_NO_CLIPBOARD": "1", "CAPTAE_LANG": "zh-CN"}
        raw = run_command([self.cli, action, url, "--json", *flags], directory, env,
                          timeout or (180 if action == "probe" else 900), "download_failed")
        result = json.loads(raw)
        if not result.get("ok"):
            raise Failure("download_failed")
        return result

    @staticmethod
    def gallery(url, directory):
        tool = os.environ.get("GALLERY_DL_BIN", "gallery-dl")
        if site(url) == "weibo.com":
            # The directory record already contains the whole post. Avoid
            # repeating that metadata for every URL in a long album.
            options = ["--range", "1", "-o", "extractor.weibo.videos=false",
                       "-o", "extractor.weibo.livephoto=false", "-o", "extractor.weibo.retweets=false"]
        else:
            options = ["--range", "1-49", "-o", "extractor.twitter.retweets=false", "-o", "extractor.instagram.videos=merged",
                       "-o", "extractor.tiktok.audio=false", "-o", "extractor.tiktok.covers=false"]
        raw = run_command([tool, "--config-ignore", "--no-input", "--retries", "1", *options, "-j", url],
                          directory, {"PATH": os.environ["PATH"], "HOME": str(directory)}, 90, "unavailable")
        return gallery_media(json.loads(raw), url)

    def probe(self, url, directory):
        platform = site(url)
        if platform == "douyin.com":
            return douyin_resolve(url, MAX_FILE, run_command)
        if platform == zhibo8.HOST:
            return zhibo8.resolve(url, MAX_FILE)
        album = []
        detail_error = None
        if platform in ("weibo.com", "x.com", "instagram.com", "tiktok.com") or "/opus/" in url or "/read/cv" in url:
            try:
                album = self.gallery(url, directory)
            except Failure as err:
                if err.code == 'busy':
                    raise
                detail_error = err
            except FileNotFoundError:
                if platform == "weibo.com":
                    raise Failure("unavailable") from None
        if platform == "weibo.com" and not album:
            # Never use a video or its cover as a substitute for Weibo photos.
            raise detail_error or Failure("no_media")
        if not album:
            try:
                album = public_album(url)
            except Failure as err:
                if err.code == "unsupported_media" or (platform == "threads.com" and err.code == "geo"):
                    raise
                if detail_error is None or detail_error.code in ("unavailable", "timeout"):
                    detail_error = err
            except (ValueError, KeyError):
                pass
        if len(album) > 48:
            raise Failure("too_large")
        # A public H.264 stream already resolved from the note can use the normal
        # album pipeline without waiting for an optional second CLI extraction.
        if album and (len(album) > 1 or album[0]["kind"] == "image" or album[0].get('variants')
                      or (platform == "xiaohongshu.com" and media_guard.prefer_lightweight())):
            return {"title": platform + " · " + urlsplit(url).path.split("/")[-1], "media": album}
        if self.can_use_bilibili_fallback(url):
            return bilibili_resolve(url)['info']
        try:
            result = self.cli_json("probe", url, directory)
            if album and not result.get('entries'):
                result['_previews'] = {0: album[0]}
            if not result.get('entries') and not result.get('isLive') and (not album or platform == 'tiktok.com'):
                # Reuse the existing CLI's bounded sample path for extractors which
                # expose a cover but no direct media URL (notably Instagram).
                sample_dir = directory / 'preview-sample'
                try:
                    sample = self.cli_json('download', url, directory,
                                           ('--sample', '0.5', '--out', str(sample_dir)), timeout=45)
                    path = Path(sample.get('path', '')).resolve()
                    if (path.is_relative_to(sample_dir.resolve()) and path.is_file()
                            and 0 < path.stat().st_size <= MAX_PREVIEW_SOURCE
                            and sample.get('media', {}).get('kind') == 'video'):
                        result['_preview_file'] = str(path)
                except (Failure, OSError, ValueError):
                    pass  # A preview failure must not change source availability.
            return result
        except Failure as err:
            if err.code == 'busy':
                raise
            if self.can_use_bilibili_fallback(url, err):
                return bilibili_resolve(url)['info']
            if not album:
                if detail_error and err.code in ("unsupported", "no_media", "download_failed", "unavailable", "unknown",
                                                  "xhs_images_unavailable"):
                    raise detail_error
                raise
            return {"title": platform, "media": album}

    def download(self, url, directory, entry, quality):
        if self.can_use_bilibili_fallback(url):
            try:
                return self.bilibili_download(url, directory, entry, quality)
            except Failure as err:
                # The mobile endpoint can expose fewer qualities than the CLI
                # did at probe time. Keep the user's exact selection.
                if err.code != 'bad_selection':
                    raise
        output = directory / "out"
        output.mkdir(exist_ok=True)
        # TikTok's HD variants can be H.265. Preserve the selected resolution
        # instead of the CLI's MP4 preference for a lower H.264 variant; the
        # existing compatible_video step produces phone-safe MP4 afterwards.
        format_name = "保持原格式" if site(url) == 'tiktok.com' else "MP4"
        flags = ["--out", str(output), "--format", format_name]
        if entry:
            flags.extend(["--items", str(entry)])
        if quality:
            flags.extend(["--resolution", quality])
        try:
            result = self.cli_json("download", url, directory, flags)
        except Failure as err:
            if not self.can_use_bilibili_fallback(url, err):
                raise
            self.bilibili_download(url, directory, entry, quality)
            return
        files = result.get("items", [result])
        if len(files) != 1 or not files[0].get("path"):
            raise Failure("no_media")
        media = Path(files[0]["path"]).resolve()
        if not media.is_relative_to(output) or not media.is_file() or files[0].get("type") != "video":
            raise Failure("no_media")
        if media.stat().st_size > MAX_FILE:
            raise Failure("too_large")
        self.compatible_video(media, directory, directory / "video.mp4")

    def bilibili_download(self, url, directory, entry, quality):
        streams = bilibili_resolve(url, entry, quality)['streams']
        self.video_streams(url, directory, streams)

    def video_streams(self, url, directory, streams):
        if len(streams) == 1:
            files = self.album(url, directory, [{'kind': 'video', 'url': streams[0]}], 1)
            (directory / files[0]['name']).replace(directory / 'video.mp4')
            return
        paths = [directory / 'track-video.m4s', directory / 'track-audio.m4s']
        merged = directory / 'track-merged.mp4'
        total, deadline = 0, time.monotonic() + 900
        try:
            for source, path in zip(streams, paths):
                total += self.fetch_media(source, path, url, MAX_FILE - total, deadline)
            progress.report('convert')
            env = {'PATH': os.environ['PATH'], 'HOME': str(directory)}
            args = ['ffmpeg', '-nostdin', '-y', '-v', 'error']
            for path in paths:
                args.extend(['-protocol_whitelist', 'file,pipe', '-format_whitelist', 'mov', '-i', str(path)])
            run_command([*args, '-map', '0:v:0', '-map', '1:a:0', '-c', 'copy', str(merged)],
                        directory, env, 600, 'conversion_failed', 48)
            for path in paths:
                path.unlink()
            self.compatible_video(merged, directory, directory / 'video.mp4')
        finally:
            for path in [*paths, merged]:
                path.unlink(missing_ok=True)

    @staticmethod
    def fetch_media(url, target, referer, remaining, deadline):
        size = 0
        with response(url, CDNS[site(referer)], referer) as stream, target.open('wb') as dest:
            raw = str(getattr(stream, 'headers', {}).get('Content-Length', ''))
            length = int(raw) if re.fullmatch('[0-9]{1,10}', raw) else None
            if site(referer) == "weibo.com" and urlsplit(stream.geturl()).path != urlsplit(url).path:
                raise Failure("unsupported_media")
            while chunk := stream.read(256 * 1024):
                if time.monotonic() >= deadline:
                    raise Failure('timeout')
                size += len(chunk)
                if size > remaining:
                    raise Failure('too_large')
                dest.write(chunk)
                # Separate audio and video tracks have no shared Content-Length.
                if target.suffix == '.m4s':
                    progress.report('transfer', bytes=MAX_FILE - remaining + size)
                else:
                    progress.report('transfer', bytes=size, size=length)
        return size

    @staticmethod
    def compatible_video(media, directory, target, *, low_memory=False):
        progress.report('convert')
        low_memory = low_memory or media_guard.enabled()
        # Use MP4/H.264/AAC for both phone platforms. Copy compatible streams.
        env = {"PATH": os.environ["PATH"], "HOME": str(directory / "home")}
        flags = ["-protocol_whitelist", "file,pipe", "-format_whitelist", "mov,matroska,webm,mpegts,avi,flv,mpeg"]
        probe = run_command(["ffprobe", "-v", "error", *flags, "-show_streams", "-of", "json", str(media)],
                            directory, env, 30, "no_media", 32)
        streams = json.loads(probe)["streams"]
        video = next((s for s in streams if s["codec_type"] == "video"), None)
        if not video:
            raise Failure("no_media")
        audio = next((s for s in streams if s["codec_type"] == "audio"), {})
        vcodec = "copy" if video.get("codec_name") == "h264" and video.get("pix_fmt") == "yuv420p" else "libx264"
        cost = 48
        if low_memory and vcodec != "copy":
            # Bound both the decoder's frame pool and x264's lookahead on the shared host.
            pixels = video.get("width", 0) * video.get("height", 0)
            if not 0 < pixels <= zhibo8.MAX_PIXELS:
                raise Failure("unsupported_media")
            cost = 96 if pixels <= 1280 * 720 else 128
            flags.extend(["-threads", "1", "-filter_threads", "1"])
        args = ["ffmpeg", "-nostdin", "-y", "-v", "error", *flags, "-i", str(media), "-map", "0:v:0", "-map", "0:a:0?",
                "-c:v", vcodec, "-c:a", "copy" if audio.get("codec_name") == "aac" else "aac"]
        if vcodec != "copy":
            args.extend(["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p"])
            if low_memory:
                # Shorter lookahead and one B-frame keep 1080p below memory.high.
                buffers = ("rc-lookahead=1:sync-lookahead=0:bframes=1" if pixels > 1280 * 720
                           else "rc-lookahead=3:sync-lookahead=0")
                args.extend(["-threads:v", "1", "-preset", "veryfast", "-crf", "22",
                             "-x264-params", buffers])
        run_command([*args, "-movflags", "+faststart", str(target)], directory, env, 600, "conversion_failed", cost)
        if not 0 < target.stat().st_size <= MAX_FILE:
            raise Failure("too_large")

    def album(self, url, directory, media, entry):
        selected = [(n, m) for n, m in enumerate(media, 1) if not entry or n == entry]
        files = []
        total = 0
        deadline = time.monotonic() + 900
        for n, item in selected:
            source = directory / "original"
            total += self.fetch_media(item['url'], source, url, MAX_FILE - total, deadline)
            if item["kind"] == "video":
                name, mime = f"{n}.mp4", "video/mp4"
                self.compatible_video(source, directory, directory / name, low_memory=site(url) == zhibo8.HOST)
            else:
                name, mime = self.save_image(source, n, directory, original_only=site(url) == "weibo.com")
            source.unlink(missing_ok=True)
            files.append({"name": name, "kind": item["kind"], "mime": mime})
        if not files or sum((directory / f["name"]).stat().st_size for f in files) > MAX_FILE:
            raise Failure("too_large")
        return files

    @staticmethod
    def save_image(source, n, directory, *, original_only=False):
        env = {"PATH": os.environ["PATH"], "HOME": str(directory)}
        allowed = "image2,jpeg_pipe,png_pipe,apng,webp_pipe,gif,heif,mov,avif"
        flags = ["-protocol_whitelist", "file,pipe", "-format_whitelist", allowed]
        raw = run_command(["ffprobe", "-v", "error", *flags, "-show_entries",
                           "stream=codec_name,width,height", "-of", "json", str(source)], directory, env, 20, "no_media", 32)
        tracks = json.loads(raw).get("streams") or []
        if not tracks or tracks[0].get("width", 0) * tracks[0].get("height", 0) > 65000000:
            raise Failure("unsupported_media")
        codec = tracks[0].get("codec_name")
        with source.open("rb") as f:
            magic = f.read(8)
        if codec == 'gif' and magic[:6] in (b'GIF87a', b'GIF89a'):
            name, mime = f'{n}.gif', 'image/gif'
            source.rename(directory / name)
        elif codec in ("png", "apng") and magic.startswith(bytes.fromhex("89504e47")):
            name, mime = f"{n}.png", "image/png"
            source.rename(directory / name)
        elif codec == "mjpeg" and magic.startswith(bytes.fromhex("ffd8ff")):
            name, mime = f"{n}.jpg", "image/jpeg"
            source.rename(directory / name)
        elif original_only:
            raise Failure("unsupported_media")
        else:
            name, mime = f"{n}.jpg", "image/jpeg"
            run_command(["ffmpeg", "-nostdin", "-y", "-v", "error", *flags, "-threads", "1", "-filter_threads", "1",
                         "-i", str(source), "-frames:v", "1", "-threads", "1", "-q:v", "2", str(directory / name)],
                        directory, env, 45, "conversion_failed")
        return name, mime


class Worker:
    def __init__(self, store, engine):
        self.store, self.engine = store, engine

    def step(self, lane=None):
        if lane is None:
            self.store.cleanup()
        job = self.store.claim('local', lane)
        if not job:
            media_guard.observe_idle()
            return False
        with media_guard.job(self.store, job):
            return self.perform(job)

    def perform(self, job):
        directory = self.store.root / job["id"]
        directory.mkdir(mode=0o700, exist_ok=True)
        try:
            if shutil.disk_usage(self.store.root).free < MAX_WORK + 512 * 1024 * 1024:
                raise Failure("busy", 503)
            if job["state"] == "probe_queued":
                url = resolve_short(job["url"])
                info = self.engine.probe(url, directory)
                entries = [{"n": e["n"], "title": e["title"], "kind": "video",
                            "thumbnail": e.get('thumbnail') or e.get('thumb')} for e in info.get("entries", [])
                           if e.get('kind', 'video') == 'video']
                qualities = [{"label": q["label"], "bytes": q.get("bytes")} for q in info.get("qualities", [])
                             if re.fullmatch(r"[0-9]{2,5}p", q["label"])]
                media = [m for m in info.get("media", []) if m.get('kind') in ('image', 'video') and m.get('url')]
                if media:
                    entries = [{"n": n, "kind": m["kind"]} for n, m in enumerate(media, 1)]
                    labels = {label for m in media for label in m.get('variants', {})}
                    if labels:
                        qualities = [{"label": q, "bytes": None} for q in sorted(labels, key=lambda q: -int(q[:-1]))]
                        for entry, item in zip(entries, media):
                            if item['kind'] == 'video':
                                entry['qualities'] = list(item.get('variants', {}))
                if info.get("isLive") or (info.get("choose") and not entries):
                    raise Failure("live" if info.get("isLive") else "no_media")
                if not entries:
                    # A title, thumbnail or duration alone does not establish a video.
                    video = (qualities or info.get('height') or info.get('_preview_file') or
                             any(p.get('kind') == 'video' and p.get('url') for p in info.get('_previews', {}).values()))
                    if not video:
                        raise Failure('no_media')
                    entries = [{"n": 0, "kind": "video"}]
                if len(entries) > 48:
                    raise Failure('too_large')
                with progress.track(self.store, job['id'], len(entries)), media_guard.previews():
                    make_previews({**info, 'media': media}, entries, url, directory, run_command)
                self.store.update(job["id"], state="select", url=url, title=info.get("title") or urlsplit(url).hostname,
                                  choices=json.dumps({"entries": entries, "qualities": qualities, "album": bool(media)}),
                                  media=json.dumps(media))
            else:
                self.download_batch(job, directory)
        except Failure as err:
            self.failed(job, directory, err.code)
        except Exception:
            logging.exception('Worker error for job %s', job['id'])
            self.failed(job, directory, 'worker_error')
        finally:
            for name in ("home", "out", "preview-sample"):
                shutil.rmtree(directory / name, ignore_errors=True)
        return True


    def failed(self, job, directory, error):
        if job['state'] == 'probe_queued':
            shutil.rmtree(directory, ignore_errors=True)
            self.store.update(job['id'], state='failed', error=error)
        else:
            self.store.fail_download(job['id'], error)

    def download_one(self, job, directory, media, entry, existing):
        with tempfile.TemporaryDirectory(prefix='download-', dir=directory) as temp:
            stage = Path(temp)
            variants = media[entry - 1].get('variants') if media else None
            if variants:
                streams = variants.get(job['quality'] or next(iter(variants)))
                if not streams:
                    raise Failure('bad_selection')
                self.engine.video_streams(job['url'], stage, streams)
                files = [{'name': 'video.mp4', 'kind': 'video', 'mime': 'video/mp4'}]
            elif media:
                files = self.engine.album(job['url'], stage, media, entry)
            else:
                self.engine.download(job['url'], stage, entry, job['quality'])
                files = [{'name': 'video.mp4', 'kind': 'video', 'mime': 'video/mp4'}]
            if len(files) != 1 or files[0].get('kind') not in ('image', 'video'):
                raise Failure('no_media')
            file = files[0]
            extensions = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif', 'video/mp4': 'mp4'}
            if file.get('mime') not in extensions: raise Failure('unsupported_media')
            source = (stage / file['name']).resolve()
            if not source.is_relative_to(stage.resolve()) or not source.is_file(): raise Failure('no_media')
            size = source.stat().st_size
            if not 0 < size or sum((directory / f['name']).stat().st_size for f in existing) + size > MAX_FILE:
                raise Failure('too_large')
            name = str(entry) + '.' + extensions[file['mime']]
            source.replace(directory / name)
            return {**file, 'name': name, 'entry': entry}

    @staticmethod
    def clean_staging(directory, files):
        committed = {f['name'] for f in files}
        for path in directory.iterdir():
            if path.name.startswith('download-') and path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            elif re.fullmatch(r'[0-9]+\.(jpg|png|gif|mp4)', path.name) and path.name not in committed:
                path.unlink()

    def download_batch(self, job, directory):
        entries = requested(job)
        if not entries: raise Failure('no_media')
        media, files = json.loads(job['media']), json.loads(job['files'])
        self.clean_staging(directory, files)
        errors = json.loads(job['download_errors'])
        deadline = time.monotonic() + 900
        for index, entry in enumerate(entries):
            if any(f.get('entry') == entry for f in files): continue
            try:
                if time.monotonic() >= deadline: raise Failure('timeout')
                with progress.track(self.store, job['id'], len(entries), index):
                    progress.report('transfer')
                    file = self.download_one(job, directory, media, entry, files)
                files.append(file); errors.pop(str(entry), None)
            except Failure as err:
                if err.code == 'busy':
                    # End this batch once. Keep all published items and allow an in-place retry.
                    raise
                errors[str(entry)] = err.code
            except Exception:
                logging.exception('Entry download error for job %s, entry %s', job['id'], entry)
                errors[str(entry)] = 'worker_error'
            # Publish each completed entry immediately. Previously issued file indexes never change.
            self.store.update(job['id'], files=json.dumps(files), download_errors=json.dumps(errors))
        self.store.update(job['id'], state='ready' if files else 'select', error=next(iter(errors.values()), ''),
                          files=json.dumps(files), download_errors=json.dumps(errors))
