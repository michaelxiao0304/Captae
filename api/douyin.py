"""Read the requested work from Douyin's public mobile share page."""
import json
import re
from urllib.parse import parse_qs, unquote, urlsplit

import media
from media import DOUYIN_IMAGES, DOUYIN_VIDEO, Failure, asset, safe_remote


def share_item(html, kind, ident):
    scripts = media.Scripts()
    scripts.feed(html)
    for script in scripts.scripts:
        match = re.match(r'\s*window\._ROUTER_DATA\s*=\s*', script)
        if not match:
            continue
        try:
            data, _ = json.JSONDecoder().raw_decode(script, match.end())
            result = data['loaderData'][kind + '_(id)/page']['videoInfoRes']
            if result['status_code'] != 0:
                raise Failure('unavailable')
            for item in result['item_list']:
                if isinstance(item, dict) and str(item.get('aweme_id')) == ident:
                    return item
        except (KeyError, ValueError, TypeError):
            raise Failure('unavailable') from None
    raise Failure('unavailable')


def sources(address, domains, key=None):
    if not isinstance(address, dict):
        return
    urls = address.get(key) if key else (address.get('url_list') or address.get('download_url_list'))
    if not isinstance(urls, list):
        return
    for raw in urls:
        if isinstance(raw, str) and raw:
            try:
                yield safe_remote(raw, domains)
            except Failure:
                continue  # Never fetch an untrusted mirror.


def playback_url(address):
    # Prefer a supplied player/CDN URL. The share page sometimes only lists
    # playwm. Its public player uses the same video ID and opaque query.
    player = None
    for url in sources(address, DOUYIN_VIDEO):
        parts = urlsplit(url)
        if parts.hostname != 'aweme.snssdk.com' or parts.path not in ('/aweme/v1/playwm/', '/aweme/v1/playwm'):
            return url
        if not player and parse_qs(parts.query).get('video_id'):
            player = parts._replace(path='/aweme/v1/play/').geturl()
    return player


def image_url(image):
    # The signed download variant can add an account stamp. Never rewrite
    # signed image paths. Prefer native files to another lossy encode.
    for key in ('url_list', 'download_url_list'):
        fallback = None
        for url in sources(image, DOUYIN_IMAGES, key):
            path = unquote(urlsplit(url).path).lower()
            if '~tplv-dy-water' in path:
                continue
            if path.endswith(('.jpeg', '.jpg', '.png', '.gif')):
                return url
            fallback = fallback or url
        if fallback:
            return fallback


def attachments(item, kind):
    risk = item.get('risk_infos') or {}
    if item.get('is_preview') or item.get('is_private') or item.get('prevent_download'):
        raise Failure('need_login')
    if not isinstance(risk, dict) or risk.get('reflow_unplayable'):
        raise Failure('unavailable')
    # Notes have a synthetic video/play_addr even when the post contains
    # only pictures. Never use it, the soundtrack or the cover as a file.
    if kind == 'note' or item.get('images'):
        images = item.get('images')
        if not isinstance(images, list) or not images:
            raise Failure('no_media')
        urls = [image_url(image) for image in images]
        if not all(urls):
            raise Failure('unsupported_media')
        return [asset('image', url) for url in urls]
    video = item.get('video')
    if not isinstance(video, dict):
        raise Failure('no_media')
    play = playback_url(video.get('play_addr'))
    if not play:
        raise Failure('no_media')
    return [asset('video', play, image_url(video.get('cover')))]


def resolve(url):
    _, kind, ident = urlsplit(url).path.split('/')
    share = f'https://www.iesdouyin.com/share/{kind}/{ident}/'
    html = media.document(share, ('www.iesdouyin.com', 'www.douyin.com'), url, media.MOBILE_AGENT)
    item = share_item(html, kind, ident)
    return {'title': 'douyin.com · ' + ident, 'media': attachments(item, kind)}
