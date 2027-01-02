"""Use the release bundle with a controlled socket to force disconnects mid-download."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://techsync.cn/captae/'


def check(browser, width):
    page = browser.new_page(locale='zh-CN', viewport={'width': width, 'height': 800})
    job = {'id': 'one', 'state': 'downloading', 'title': 'demo', 'files': [],
           'downloadEntries': [1], 'entries': [{'n': 1, 'kind': 'image', 'preview': 'cover'}]}
    requests, sockets, images = [], [], []

    def serve(route):
        path = route.request.url.removeprefix(BASE)
        if path in ('', 'app.js', 'style.css'):
            return route.fulfill(path=ROOT / 'dist' / (path or 'index.html'))
        if path == 'api/jobs':
            requests.append(path)
            return route.fulfill(json={'jobs': [job]})
        if '/previews/' in path or 'logo.png' in path:
            if '/previews/' in path:
                images.append(path)
            return route.fulfill(path=ROOT / 'logo.png')
        return route.fulfill(json={})

    try:
        page.route('**/*', serve)
        page.route_web_socket('wss://techsync.cn/captae/api/events', lambda sock: sockets.append(sock))
        page.goto(BASE)
        preview = page.locator('.media-choice img')
        expect(preview).to_be_visible()
        preview.scroll_into_view_if_needed()
        preview.evaluate('image => image.decode()')
        assert len(images) == 1, images
        assert len(sockets) == 1
        page.evaluate("window.original = document.querySelector('.media-choice img')")
        update = dict(id='one', state='downloading', completed=0)
        for count in (1, 3):
            update['progress'] = dict(stage='transfer', done=0, total=1, bytes=count, size=4)
            sockets[0].send(json.dumps({'active': [update]}))
            expect(page.locator('#result .status')).to_contain_text(str(25 * count) + '%')
        assert page.evaluate("window.original === document.querySelector('.media-choice img')")
        assert len(images) == 1, images
        # Drop the final event. HTTP reconciliation must still enable saving.
        before = len(requests)
        job.update(state='ready', files=[dict(entry=1, name='1.jpg', kind='image', mime='image/jpeg')])
        sockets[0].close()
        expect(page.locator('.media-choice[data-state="ready"] button')).to_be_visible(timeout=4500)
        assert len(requests) > before
        assert len(sockets) == 1
    finally:
        page.close()


if __name__ == '__main__':
    with sync_playwright() as playwright:
        for engine, width in [('chromium', 1280), ('webkit', 375)]:
            options = {} if engine == 'webkit' else {'executable_path': os.environ.get(
                'CHROME_BIN', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')}
            with getattr(playwright, engine).launch(**options) as browser:
                check(browser, width)
                print('PASS', engine, 'progress, stable thumbnails, disconnect recovery')
