"""Public Zhibo8 short-video pages with an embedded Tencent Cloud player."""
import html
import json
import re
from urllib.parse import urlsplit

from media import CDNS, MOBILE_AGENT, ZHIBO8_APP_ID, Failure, asset, document, safe_remote

HOST = 'm.zhibo8.com'
MAX_PIXELS = 1920 * 1080
SHORT_VIDEO = r'/[a-z]{2,24}/20[0-9]{2}/[0-9]{4}-pt[0-9]{1,12}-svideo\.htm'
PLAYER = (rf'https://vodjzhs\.duoduocdn\.com/vod-player/{ZHIBO8_APP_ID}/([0-9]{{10,24}})'
          r'/tcplayer/console/vod-player\.html(?:\?[^"\'\s]*)?')


def playback(url, page):
    # Read only the player declared for this post. Never evaluate page scripts
    # or request a player URL supplied by the page.
    post = re.search(r'''(?:[{,]|\n)\s*url\s*:\s*['"]([^'"]+)['"]''', page)
    video = re.search(r'''(?:[{,]|\n)\s*video_url\s*:\s*['"]([^'"]+)['"]''', page)
    if not post or post[1] != urlsplit(url).path:
        raise Failure('unavailable')
    player = video and re.fullmatch(PLAYER, video[1])
    if not player:
        raise Failure('no_media')
    info_url = f'https://playvideo.qcloud.com/getplayinfo/v4/{ZHIBO8_APP_ID}/{player[1]}'
    try:
        result = json.loads(document(info_url, ('playvideo.qcloud.com',), url))
    except ValueError:
        raise Failure('unavailable') from None
    if not isinstance(result, dict) or result.get('code') != 0:
        raise Failure('unavailable')
    return result


def media_url(value, suffixes):
    if not isinstance(value, str):
        return None
    try:
        url = safe_remote(value, CDNS[HOST])
    except Failure:
        return None
    parts = urlsplit(url)
    if parts.hostname == CDNS[HOST][0] and parts.path.lower().endswith(suffixes):
        return url
    return None


def variants(info, limit):
    if not isinstance(info, dict):
        raise Failure('no_media')
    tracks = info.get('transcodeList')
    by_size = {}
    oversized = False
    # Source first so a same-resolution transcode never replaces the original.
    for track in [info.get('sourceVideo'), *(tracks if isinstance(tracks, list) else [])]:
        if not isinstance(track, dict) or track.get('encryptType') or track.get('drmType'):
            continue
        url = media_url(track.get('url'), '.mp4')
        dimensions = (track.get('width'), track.get('height'))
        if not url or not all(type(d) is int and 10 <= d <= 99999 for d in dimensions):
            continue
        size = track.get('size') or track.get('totalSize')
        if type(size) is not int or size <= 0:
            continue
        if size > limit or dimensions[0] * dimensions[1] > MAX_PIXELS:
            oversized = True
            continue
        by_size.setdefault(min(dimensions), [url])
    if not by_size:
        raise Failure('too_large' if oversized else 'no_media')
    return {f'{p}p': by_size[p] for p in sorted(by_size, reverse=True)}


def resolve(url, limit):
    page = document(url, (HOST,), url, MOBILE_AGENT)
    result = playback(url, page)
    streams = variants(result.get('videoInfo'), limit)
    cover = result.get('coverInfo')
    thumb = media_url(cover.get('coverUrl'), ('.jpg', '.jpeg', '.png')) if isinstance(cover, dict) else None
    item = asset('video', next(iter(streams.values()))[0], thumb)
    item['variants'] = streams
    title = re.search(r'<title>([^<]{1,512})</title>', page, re.I)
    return {'title': html.unescape(title[1]).strip() if title else HOST, 'media': [item]}
