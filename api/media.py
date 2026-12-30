"""Post-specific album readers. Only the worker sees media URLs and platform metadata."""
import contextlib
import json
import re
from xml.etree import ElementTree
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class Failure(Exception):
    def __init__(self, code, status=400):
        super().__init__(code)
        self.code, self.status = code, status


META_CDNS = ("cdninstagram.com", "fbcdn.net")
DOUYIN_IMAGES = ("douyinpic.com",)
DOUYIN_VIDEO = ("aweme.snssdk.com", "douyinvod.com")
ZHIBO8_APP_ID = "1251542705"
THREADS_STICKER_CDNS = ("media.giphy.com",) + tuple(f"media{n}.giphy.com" for n in range(5))
CDNS = {
    "x.com": ("twimg.com",),
    "instagram.com": META_CDNS,
    "threads.com": META_CDNS + THREADS_STICKER_CDNS,
    "tiktok.com": ("tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com", "tiktok.com", "tiktokv.com"),
    "douyin.com": DOUYIN_IMAGES + DOUYIN_VIDEO,
    "weibo.com": ("sinaimg.cn",),
    "m.zhibo8.com": (f"{ZHIBO8_APP_ID}.vod2.myqcloud.com",),
    "bilibili.com": ("hdslb.com", "biliimg.com", "bilivideo.com", "bilivideo.cn"),
    "xiaohongshu.com": ("xhscdn.com", "rednotecdn.com", "xhscdn.net"),
}

MOBILE_AGENT = ('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) '
                'AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1')


def site(url):
    return urlsplit(url).hostname.removeprefix("www.")


def safe_remote(url, domains):
    try:
        u = urlsplit(url)
        host = u.hostname or ""
        if (u.scheme in ("http", "https") and u.username is None and u.password is None and u.port is None
                and any(host == d or host.endswith("." + d) for d in domains)):
            return urlunsplit(("https", host, u.path, u.query, ""))
    except ValueError:
        pass
    raise Failure("unsupported_media")


class Redirects(HTTPRedirectHandler):
    def __init__(self, domains):
        self.domains = domains

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        domains = self.domains
        # Some Douyin video nodes redirect to a second CDN. Only trust that
        # hop from the primary video CDN, never as a supplied media URL.
        if "douyinvod.com" in domains and (urlsplit(req.full_url).hostname or "").endswith(".douyinvod.com"):
            domains = (*domains, "idouyinvod.com")
        safe = safe_remote(urljoin(req.full_url, newurl), domains)
        return super().redirect_request(req, fp, code, msg, headers, safe)


def source_http_error(status):
    return Failure({401: "need_login", 403: "blocked", 404: "unavailable", 410: "unavailable",
                    429: "rate_limited"}.get(status, "network"))


def check_page_path(url):
    path = urlsplit(url).path.rstrip("/")
    if path == "/404":
        raise Failure("unavailable")
    if path.endswith("/login"):
        raise Failure("need_login")


@contextlib.contextmanager
def response(url, domains, referer, user_agent="Mozilla/5.0", *, timeout=20):
    request = Request(safe_remote(url, domains), headers={"User-Agent": user_agent, "Referer": referer,
                                                         "Accept-Encoding": "identity"})
    if domains == ("threads.com",):
        # Without an explicit HTML request Threads often omits the post data.
        request.add_header("Accept", "text/html")
    if site(referer) == 'bilibili.com' and domains == CDNS['bilibili.com']:
        request.add_header('Range', 'bytes=0-')
    try:
        with build_opener(Redirects(domains)).open(request, timeout=timeout) as stream:
            yield stream
    except HTTPError as error:
        with error:
            raise source_http_error(error.code) from None
    except OSError:
        raise Failure("network") from None


def document(url, domains, referer, user_agent="Mozilla/5.0"):
    with response(url, domains, referer, user_agent=user_agent) as stream:
        check_page_path(stream.geturl())
        body = stream.read(8 * 1024 * 1024 + 1)
    if len(body) > 8 * 1024 * 1024:
        raise Failure("too_large")
    return body.decode("utf-8", "replace")


def asset(kind, url, thumbnail=None):
    return {"kind": kind, "url": url, **({'thumbnail': thumbnail} if isinstance(thumbnail, str) and thumbnail else {})}


def weibo_original(pic):
    # "original" and "large" can point at orj1080 and orj960, respectively.
    # Only the /large/ file from "largest" is the full public image.
    largest = pic.get("largest") if isinstance(pic, dict) else None
    url = largest.get("url") if isinstance(largest, dict) else None
    if not isinstance(url, str):
        raise Failure("unsupported_media")
    url = safe_remote(url, CDNS["weibo.com"])
    if not re.fullmatch(r"/large/[^/]+\.(?:jpe?g|png|gif)", urlsplit(url).path, re.I):
        raise Failure("unsupported_media")
    preview = pic.get("bmiddle") or pic.get("thumbnail")
    return asset("image", url, preview.get("url") if isinstance(preview, dict) else None)


def weibo_media(status, ref):
    author, post_id = ref[-2:]
    if (status.get("ok") != 1 or "retweeted_status" in status or "ori_mid" in status
            or post_id not in (str(status.get("idstr") or status.get("id")), status.get("mblogid"))
            or (author.isdigit() and author != str((status.get("user") or {}).get("id")))):
        raise Failure("unavailable")
    mixed = status.get("mix_media_info")
    if mixed:
        photos = [item.get("data") for item in mixed["items"] if item.get("type") == "pic"]
    else:
        ids = status.get("pic_ids") or []
        if str(status.get("pic_num", len(ids))) != str(len(ids)):
            raise Failure("unavailable")
        infos = status.get("pic_infos") or {}
        photos = [infos.get(pid) for pid in ids]
    if status.get("count", len(photos)) != len(photos):
        raise Failure("unavailable")
    return [weibo_original(pic) for pic in photos]


def gallery_media(records, post):
    """gallery-dl -j messages: URL=3, Directory=2, Queue=6 (do not follow unrelated posts)."""
    out = []
    seen = set()
    ref = urlsplit(post).path.split("/")
    for record in records:
        if record and record[0] == -1:
            error = str(record[-1]).lower()
            if "401" in error or "login" in error or "authentication" in error:
                raise Failure("need_login")
            if "429" in error:
                raise Failure("rate_limited")
            if "403" in error:
                raise Failure("blocked")
            raise Failure("unavailable")
        if site(post) == "weibo.com":
            if len(record) == 2 and record[0] == 2:
                try:
                    return weibo_media(record[1], ref)
                except (KeyError, TypeError, AttributeError):
                    raise Failure("unavailable") from None
            continue
        if len(record) != 3 or record[0] != 3:
            continue
        _, url, meta = record
        if site(post) == "x.com" and str(meta.get("tweet_id", ref[ref.index("status") + 1])) != ref[ref.index("status") + 1]:
            continue
        if site(post) == "instagram.com" and meta.get("post_shortcode", ref[-1]) != ref[-1]:
            continue
        if site(post) == "tiktok.com" and str(meta.get("id", "")) != ref[-1]:
            continue
        if url.startswith("ytdl:"):
            url = url[5:]
        if url in seen:
            continue
        seen.add(url)
        parsed = urlsplit(url)
        extension = str(meta.get('extension') or parse_qs(parsed.query).get('format', [''])[0]
                        or parsed.path.rsplit('.', 1)[-1].split(':')[0]).lower()
        if extension in ('mp4', 'webm', 'm3u8', 'mov', 'm4v', 'mkv', 'avi', 'flv', 'mpeg', 'mpg', 'ts'):
            kind = 'video'
        elif extension in ('jpg', 'jpeg', 'png', 'apng', 'gif', 'webp', 'avif', 'heif', 'heic', 'bmp', 'tiff', 'tif'):
            kind = 'image'
        else:
            continue
        out.append(asset(kind, safe_remote(url, CDNS[site(post)]), meta.get('thumbnail') if kind == 'video' else None))
    return out


def bili_media(item):
    major = item.get("modules", {}).get("module_dynamic", {}).get("major") or {}
    pictures = (major.get("draw") or {}).get("items") or (major.get("opus") or {}).get("pics") or []
    return [asset("image", pic.get("src") or pic["url"]) for pic in pictures]


def rednote_image_url(photo):
    # H5_DTL / !h5_1080jpg adds a central platform watermark. The published
    # fileId addresses the original asset without a lossy image transform.
    file_id = photo.get('fileId')
    if (isinstance(file_id, str) and 0 < len(file_id) <= 512
            and re.fullmatch(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*(?:/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)*', file_id)):
        return 'https://sns-img-qc.xhscdn.com/' + file_id
    infos = photo.get('infoList') or []
    return photo.get('urlDefault') or photo.get('url') or next((v['url'] for v in infos if v.get('url')), '')


def rednote_media(note):
    if note.get("type") == "video":
        streams = note.get("video", {}).get("media", {}).get("stream", {})
        for variant in streams.get("h264") or []:
            if variant.get("masterUrl"):
                photos = note.get('imageList') or [{}]
                return [asset("video", variant["masterUrl"], rednote_image_url(photos[0]))]
        return []
    out = []
    for photo in note.get("imageList", []):
        infos = photo.get("infoList") or []
        url = rednote_image_url(photo)
        if not url:
            raise Failure("unsupported_media")
        thumbnail = next((v.get('url') for v in infos if v.get('imageScene') == 'H5_PRV' and v.get('url')), None)
        out.append(asset("image", url, thumbnail))
        clips = (photo.get("stream") or {}).get("h264") or []
        if clips and clips[0].get("masterUrl"):
            out.append(asset("video", clips[0]["masterUrl"]))
    return out


def meta_item(item):
    videos = item.get("video_versions") or []
    url = item.get("video_url") or (videos and videos[0].get("url"))
    if url:
        photos = (item.get('image_versions2') or {}).get('candidates') or [{}]
        return asset("video", url, item.get('display_url') or photos[0].get('url'))
    if item.get("is_video") or item.get("media_type") == 2:
        return None
    photos = (item.get("image_versions2") or {}).get("candidates") or []
    url = item.get("display_url") or (photos and photos[0].get("url"))
    return asset("image", url) if url else None


def meta_objects(tree):
    pending = [tree]
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, dict):
            yield value
            embedded = value.get("contextJSON")
            if isinstance(embedded, str):
                try:
                    pending.append(json.loads(embedded))
                except ValueError:
                    pass
            pending.extend(value.values())


def meta_album(value, read_item=meta_item):
    edges = (value.get("edge_sidecar_to_children") or {}).get("edges", [])
    parts = value.get("carousel_media") or [e["node"] for e in edges] or [value]
    if not isinstance(parts, list) or not all(isinstance(item, dict) for item in parts):
        return []
    out = [read_item(item) for item in parts]
    return out if all(out) else []


def meta_post(tree, code):
    for value in meta_objects(tree):
        if code in (value.get("code"), value.get("shortcode")):
            media = meta_album(value)
            if media:
                return media
    return []


def threads_geo_blocked(info, code):
    route = info.get("route") if isinstance(info, dict) else None
    if not isinstance(route, dict) or not isinstance(route.get("params"), dict):
        return False
    name = str(route.get("canonicalRouteName", "")).rpartition(".")[2]
    return name == "BarcelonaGeoBlockRoute" and route["params"].get("shortcode") == code


def short_edge(video):
    # Match Captae CLI labels for both portrait and landscape.
    w, h = str(video.get('width')), str(video.get('height'))
    if all(re.fullmatch(r'[1-9][0-9]{1,4}', v) for v in (w, h)):
        return min(int(w), int(h))


def threads_dash(manifest):
    # Only accept complete, independent video + audio files. Never pass a
    # manifest or remote reference to FFmpeg, or trust hosts outside Meta.
    if not isinstance(manifest, str) or len(manifest) > 256 * 1024 or '<!' in manifest:
        return {}
    try:
        root = ElementTree.fromstring(manifest)
    except (ValueError, ElementTree.ParseError, LookupError):
        return {}
    if len(root.findall('{*}Period')) != 1 or root.get('type') == 'dynamic':
        return {}
    if any(root.find('.//{*}' + tag) is not None for tag in ('ContentProtection', 'SegmentTemplate', 'SegmentList')):
        return {}
    tracks = {}
    for group in root.iterfind('{*}Period/{*}AdaptationSet'):
        kind = group.get('contentType')
        if kind not in ('video', 'audio'):
            continue
        for rep in group.iterfind('{*}Representation'):
            edge = short_edge(rep) if kind == 'video' else 0
            if edge is None or rep.find('{*}SegmentBase') is None:
                continue
            try:
                url = safe_remote(rep.findtext('{*}BaseURL', '').strip(), META_CDNS)
            except Failure:
                continue
            rate = rep.get('bandwidth', '')
            rate = int(rate) if re.fullmatch(r'[0-9]{1,10}', rate) else 0
            if edge not in tracks or rate > tracks[edge][0]:
                tracks[edge] = (rate, url)
    if 0 not in tracks:
        return {}
    audio = tracks.pop(0)[1]
    return {edge: [url, audio] for edge, (_, url) in tracks.items()}


def threads_item(item):
    media = meta_item(item)
    if not media or media['kind'] != 'video':
        return media
    # Multiple direct URLs often describe the same resolution. Keep the
    # original muxed file when DASH offers the same size.
    variants = {}
    for direct in item.get('video_versions') or []:
        if not isinstance(direct, dict) or not isinstance(direct.get('url'), str):
            continue
        edge = short_edge(direct)
        if edge and edge not in variants:
            try:
                variants[edge] = [safe_remote(direct['url'], META_CDNS)]
            except Failure:
                continue
    for edge, tracks in threads_dash(item.get('video_dash_manifest')).items():
        variants.setdefault(edge, tracks)
    if variants:
        media['variants'] = {f'{edge}p': variants[edge] for edge in sorted(variants, reverse=True)}
    return media


def threads_attachment(post):
    # A reused gallery belongs to a different shortcode. Follow only the
    # requested post's inline attachment, never a quote or a reply.
    info = post.get("text_post_app_info")
    linked = info.get("linked_inline_media") if isinstance(info, dict) else None
    target = post if linked is None else linked
    if not isinstance(target, dict) or (target.get("media_type") == 8 and not target.get("carousel_media")):
        raise Failure("unsupported_media")
    media = meta_album(target, threads_item)
    if linked is not None and not media:
        raise Failure("unsupported_media")
    for item in media:
        item["url"] = safe_remote(item["url"], META_CDNS)
    return media


def threads_page(scripts, code):
    # Check the active route before accepting any cached media in the page.
    matches = []
    for script in scripts:
        if code not in script:
            continue
        try:
            tree = json.loads(script)
        except ValueError:
            continue
        for obj in meta_objects(tree):
            if threads_geo_blocked(obj.get("initialRouteInfo"), code):
                raise Failure("geo")
            if code in (obj.get("code"), obj.get("shortcode")):
                matches.append(obj)
    for post in matches:
        media = threads_attachment(post)
        if media:
            return media
    return []


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        self.active = tag == "script"

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.scripts.append(data)


class ThreadsEmbed(HTMLParser):
    """Only accept body stickers and complete media containers from the requested post."""
    def __init__(self, code):
        super().__init__()
        self.code = code
        self.stack = []
        self.post_codes = []
        self.stickers = []
        self.unavailable = False
        self.containers = 0
        self.media_depth = None
        self.slots = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        classes = (fields.get("class") or "").split()
        parent = self.stack[-1][1] if self.stack else ()
        if tag == "a" and "LinkContainer" in parent:
            link = urlsplit(fields.get("href") or "")
            host = (link.hostname or "").removeprefix("www.")
            path = link.path.rstrip("/").rpartition("/post/")[2]
            self.post_codes.append(path if host in ("threads.com", "threads.net") else None)
        elif tag == "img" and "InlineSticker" in classes and "BodyTextContainer" in parent:
            self.stickers.append(fields.get("src"))
        elif tag == "div":
            if "EmbedError" in classes:
                self.unavailable = True
            self.start_div(classes, parent)
        elif tag in ("img", "source", "video") and self.media_depth is not None:
            self.read_slot(tag, fields.get("src"))
        if tag in ("div", "span", "video"):
            self.stack.append((tag, classes))

    def start_div(self, classes, parent):
        if "SoloMediaContainer" in classes or ("MediaContainer" in classes and "MediaScrollContainer" in parent):
            self.containers += 1
            self.media_depth = len(self.stack) + 1
        elif self.media_depth == len(self.stack) and "TransparentScroll" not in classes:
            # An unknown or incomplete slot invalidates the album instead of silently losing an item.
            self.slots.append(None)

    def read_slot(self, tag, src):
        if not src or not self.slots:
            return
        # Treat <video><source src=...></video> like <video src=...>.
        depth = len(self.stack)
        if tag == "source" and self.stack[-1][0] == "video":
            tag, depth = "video", depth - 1
        if depth != self.media_depth + 1:
            return
        classes = self.stack[self.media_depth][1]
        if "SingleInnerMediaContainerVideo" in classes:
            if tag == "video":
                self.slots[-1] = (tag, src)
        elif tag == "img" and ("MediaScrollImageContainer" in classes or "SingleInnerMediaContainer" in classes):
            self.slots[-1] = ("image", src)

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1][0] == tag:
            if self.media_depth == len(self.stack):
                self.media_depth = None
            self.stack.pop()

    def media(self):
        if self.unavailable:
            raise Failure("unavailable")
        if self.post_codes != [self.code] or not all(self.stickers):
            return []
        if self.containers and (self.containers != 1 or not self.slots or not all(self.slots)):
            return []
        stickers = [safe_remote(url, THREADS_STICKER_CDNS) for url in self.stickers]
        if any(not urlsplit(url).path.lower().endswith(".gif") for url in stickers):
            raise Failure("unsupported_media")
        return ([asset("image", url) for url in stickers] +
                [asset(kind, safe_remote(url, META_CDNS)) for kind, url in self.slots])


class InstagramEmbed(Scripts):
    def __init__(self, code):
        super().__init__()
        self.code, self.media_type, self.photo = code, "", ""
        self.post_link = False

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        fields = dict(attrs)
        if fields.get("data-media-type"):
            self.media_type = fields["data-media-type"]
        classes = (fields.get("class") or "").split()
        if tag == "a":
            path = urlsplit(fields.get("href") or "").path
            self.post_link = "EmbeddedMedia" in classes and path.rstrip("/").split("/")[-1] == self.code
        if tag == "img" and self.post_link and "EmbeddedMediaImage" in classes:
            self.photo = fields.get("src", "")

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if tag == "a":
            self.post_link = False


def instagram_embed_media(script, code):
    try:
        return meta_post(json.loads(script), code)
    except ValueError:
        pass
    # ServerJS wraps an escaped contextJSON string in JavaScript. Decode only
    # that JSON value; never execute the surrounding script or accept its cover.
    decoder = json.JSONDecoder()
    for match in re.finditer(r'"contextJSON"\s*:\s*', script):
        try:
            context, _ = decoder.raw_decode(script, match.end())
        except ValueError:
            continue
        if isinstance(context, str):
            media = meta_post({"contextJSON": context}, code)
            if media:
                return media
    return []


def public_album(url):
    platform = site(url)
    code = urlsplit(url).path.rstrip("/").split("/")[-1]
    if platform == "bilibili.com" and "/opus/" in url:
        raw = document("https://api.bilibili.com/x/polymer/web-dynamic/v1/detail?id=" + code,
                       ("api.bilibili.com",), url)
        data = json.loads(raw)
        if data.get("code") != 0:
            raise Failure("unavailable")
        item = data["data"]["item"]
        if str(item.get("id_str")) != code:
            raise Failure("unavailable")
        return bili_media(item)
    if platform not in ("xiaohongshu.com", "threads.com", "instagram.com"):
        return []
    domains = ("xiaohongshu.com", "rednote.com") if platform == "xiaohongshu.com" else (platform,)
    page = Scripts()
    options = {"user_agent": MOBILE_AGENT} if platform == "xiaohongshu.com" else {}
    page.feed(document(url, domains, url, **options))
    if platform == "threads.com":
        items = threads_page(page.scripts, code)
        if items:
            return items
        embed = ThreadsEmbed(code)
        embed.feed(document(url.rstrip("/") + "/embed", domains, url))
        return embed.media()
    for script in page.scripts:
        if platform == "xiaohongshu.com":
            found = re.search(r"window\.__INITIAL_STATE__\s*=\s*", script)
            if not found:
                continue
            # The page embeds JSON with bare JS undefined values. Leave strings intact.
            clean = re.sub(r'"(?:\\.|[^"\\])*"|\bundefined\b',
                           lambda m: "null" if m[0] == "undefined" else m[0], script[found.end():])
            tree, _ = json.JSONDecoder().raw_decode(clean)
            note = tree.get("noteData", {}).get("data", {}).get("noteData")
            if note is not None:
                if note.get("noteId") != code:
                    raise Failure("unavailable")
            else:
                note = tree.get("note", {}).get("noteDetailMap", {}).get(code, {}).get("note", {})
            return rednote_media(note)
        try:
            media = meta_post(json.loads(script), code)
        except ValueError:
            continue
        if media:
            return media
    if platform == "instagram.com":
        embed = InstagramEmbed(code)
        embed.feed(document(url.rstrip("/") + "/embed/captioned/", domains, url))
        if embed.media_type == "GraphImage" and embed.photo:
            return [asset("image", safe_remote(embed.photo, CDNS[platform]))]
        for script in embed.scripts:
            items = instagram_embed_media(script, code)
            if items:
                return items
        if embed.media_type == "GraphSidecar":
            raise Failure("unsupported_media")
    return []
