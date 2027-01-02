"""Public mobile-page fallback when the existing CLI cannot read a Bilibili video."""
import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit

import media
from media import Failure


def resolve(url, entry=0, quality=''):
    source = urlsplit(url)
    video_id = source.path.rstrip('/').split('/')[-1]
    query = parse_qs(source.query)
    explicit = query.get('p', [''])[0]
    if explicit and (not explicit.isdecimal() or int(explicit) < 1):
        raise Failure('bad_selection')
    page = media.Scripts()
    mobile = 'https://m.bilibili.com/video/' + video_id
    page.feed(media.document(mobile, ('m.bilibili.com',), url, user_agent=media.MOBILE_AGENT))
    state = next((s for s in page.scripts if re.match(r'window\.__INITIAL_STATE__\s*=', s)), '')
    match = re.match(r'window\.__INITIAL_STATE__\s*=\s*', state)
    if not match:
        raise Failure('unavailable')
    tree, _ = json.JSONDecoder().raw_decode(state[match.end():])
    view = tree.get('video', {}).get('viewInfo', {})
    expected = str(view.get('aid')) if video_id.startswith('av') else view.get('bvid')
    if expected != (video_id[2:] if video_id.startswith('av') else video_id):
        raise Failure('unavailable')
    if any(view.get('rights', {}).get(k) for k in ('pay', 'ugc_pay', 'ugc_pay_preview')):
        raise Failure('need_login')
    parts = view.get('pages') or []
    selected = entry or int(explicit or 1)
    if explicit and entry and entry != int(explicit):
        raise Failure('bad_selection')
    part = next((p for p in parts if p.get('page') == selected), None)
    if not part or not part.get('cid'):
        raise Failure('bad_selection')
    params = urlencode({'bvid': view['bvid'], 'cid': part['cid'], 'qn': 64, 'fnval': 16})
    result = json.loads(media.document('https://api.bilibili.com/x/player/playurl?' + params,
                                      ('api.bilibili.com',), url))
    if result.get('code') != 0:
        raise Failure({-101: 'need_login', -10403: 'need_login', -404: 'unavailable',
                       -403: 'blocked', -352: 'need_verify'}.get(result.get('code'), 'unavailable'))
    play = result.get('data') or {}
    duration = (play.get('timelength') or 0) / 1000
    expected = part.get('duration') or 0
    if play.get('is_preview') or (expected and duration + max(2, expected * .02) < expected):
        raise Failure('need_login')
    streams, qualities = select_streams(play, quality)
    entries = [{'n': p['page'], 'title': p.get('part') or str(p['page']),
                'thumbnail': p.get('first_frame') or view.get('pic')} for p in parts] if not explicit and len(parts) > 1 else []
    # Each part can expose a different set of resolutions. Resolve its best public
    # stream after selection; a URL with ?p= can advertise that part's exact choices.
    if entries:
        qualities = []
    return {'info': {'title': view.get('title') or video_id, 'entries': entries,
                     'thumbnail': part.get('first_frame') or view.get('pic'),
                     '_previews': {selected if entries else 0: {'kind': 'video', 'url': streams[0]}},
                     'qualities': [{'label': q} for q in qualities]}, 'streams': streams}


def select_streams(play, quality):
    dash = play.get('dash') or {}
    videos = [v for v in dash.get('video', []) if v.get('height') and (v.get('baseUrl') or v.get('base_url'))]
    if videos:
        heights = sorted({min(v.get('width') or v['height'], v['height']) for v in videos}, reverse=True)
        labels = [str(h) + 'p' for h in heights]
        if quality and quality not in labels:
            raise Failure('bad_selection')
        height = int(quality[:-1]) if quality else heights[0]
        candidates = [v for v in videos if min(v.get('width') or v['height'], v['height']) == height]
        video = max(candidates, key=lambda v: (str(v.get('codecs', '')).startswith('avc'), v.get('bandwidth') or 0))
        audio = max(dash.get('audio') or [], key=lambda a: a.get('bandwidth') or 0, default=None)
        tracks = [video] + ([audio] if audio else [])
        return [media.safe_remote(t.get('baseUrl') or t.get('base_url'), media.CDNS['bilibili.com']) for t in tracks], labels
    segments = play.get('durl') or []
    if len(segments) != 1:
        raise Failure('unsupported_media')
    label = {16: '360p', 32: '480p', 64: '720p', 80: '1080p'}.get(play.get('quality'))
    if not label or (quality and quality != label):
        raise Failure('bad_selection')
    return [media.safe_remote(segments[0]['url'], media.CDNS['bilibili.com'])], [label]
