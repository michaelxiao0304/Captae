"""Read the requested work from Douyin's public mobile share page."""
import json
import re
from urllib.parse import urlsplit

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


def sources(address, domains):
    if not isinstance(address, dict):
        return
    urls = address.get('url_list') or address.get('download_url_list')
    if not isinstance(urls, list):
        return
    for raw in urls:
        if isinstance(raw, str) and raw:
            try:
                yield safe_remote(raw, domains)
            except Failure:
                continue  # Never fetch an untrusted mirror.


def image_url(image):
    # The same photo is often offered as WebP and JPEG. Keep native files
    # when possible to avoid another lossy encode in Engine.save_image.
    fallback = None
    for url in sources(image, DOUYIN_IMAGES):
        if urlsplit(url).path.lower().endswith(('.jpeg', '.jpg', '.png', '.gif')):
            return url
        fallback = fallback or url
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
    play = next(sources(video.get('play_addr'), DOUYIN_VIDEO), None)
    if not play:
        raise Failure('no_media')
    return [asset('video', play, image_url(video.get('cover')))]


def resolve(url):
    _, kind, ident = urlsplit(url).path.split('/')
    share = f'https://www.iesdouyin.com/share/{kind}/{ident}/'
    html = media.document(share, ('www.iesdouyin.com', 'www.douyin.com'), url, media.MOBILE_AGENT)
    item = share_item(html, kind, ident)
    return {'title': 'douyin.com · ' + ident, 'media': attachments(item, kind)}
