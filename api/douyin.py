"""Read the requested work from Douyin's public mobile share page."""
import json
import re
import os
import tempfile
from http.client import HTTPException
from pathlib import Path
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


def player_urls(play):
    yield play
    # Keep direct CDN and opaque/signed URLs byte-for-byte intact.
    parts = urlsplit(play)
    if parts.hostname != 'aweme.snssdk.com' or parts.path not in ('/aweme/v1/play/', '/aweme/v1/play'):
        return
    query = parts.query.split('&')
    if not all(re.fullmatch(r'video_id=[A-Za-z0-9_-]+|ratio=[0-9]{3,4}p|line=[0-9]+', p) for p in query):
        return
    keys = [p.split('=')[0] for p in query]
    if sorted(keys) not in (['ratio', 'video_id'], ['line', 'ratio', 'video_id']):
        return
    index = keys.index('ratio')
    for ratio in ('1080p', '720p', '540p'):
        candidate = query.copy()
        candidate[index] = 'ratio=' + ratio
        if candidate != query:
            yield parts._replace(query='&'.join(candidate)).geturl()


def probe_video(url, referer, max_size, run):
    # The player can silently serve a different size (e.g. 540p -> 576p).
    # Only a bounded, local MP4 prefix reaches ffprobe, never a remote URL.
    try:
        with media.response(url, DOUYIN_VIDEO, referer, timeout=5) as stream:
            if int(stream.headers.get('Content-Length', 0)) > max_size:
                return
            prefix = stream.read(512 * 1024)
        if b'ftyp' not in prefix[:128]:
            return
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'prefix.mp4'
            source.write_bytes(prefix)
            result = run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file', '-format_whitelist', 'mov',
                          '-select_streams', 'v:0', '-show_entries', 'stream=width,height,codec_name,pix_fmt',
                          '-of', 'json', str(source)], Path(tmp), {'PATH': os.environ['PATH'], 'HOME': tmp},
                         4, 'no_media', 32)
        streams = json.loads(result).get('streams')
        edge = media.short_edge(streams[0]) if streams else None
        if edge:
            return edge, prefix, streams[0].get('codec_name') == 'h264' and streams[0].get('pix_fmt') == 'yuv420p'
    except Failure as err:
        if err.code == 'busy':
            raise
        return None
    except (HTTPException, OSError, ValueError):
        return None


def video_variants(play, referer, max_size, run):
    # Probe serially. Prefer a compatible stream only at the same measured resolution.
    variants = {}
    for link in player_urls(play):
        probe = probe_video(link, referer, max_size, run)
        if probe:
            edge, prefix, compatible = probe
            if edge not in variants or (compatible and not variants[edge][2]):
                variants[edge] = (link, prefix, compatible)
    ranked = sorted(variants, reverse=True)
    return {f'{edge}p': [variants[edge][0]] for edge in ranked}, variants[ranked[0]][1] if ranked else None


def resolve(url, max_size, run):
    _, kind, ident = urlsplit(url).path.split('/')
    share = f'https://www.iesdouyin.com/share/{kind}/{ident}/'
    html = media.document(share, ('www.iesdouyin.com', 'www.douyin.com'), url, media.MOBILE_AGENT)
    item = share_item(html, kind, ident)
    files = attachments(item, kind)
    result = {'title': 'douyin.com · ' + ident, 'media': files}
    if files[0]['kind'] == 'video':
        variants, sample = video_variants(files[0]['url'], url, max_size, run)
        if variants:
            files[0]['variants'] = variants
            # Only the media list is persisted. Reuse the probe while this job is in memory.
            result['_preview_samples'] = {1: sample}
    return result
