"""Read should stay disabled through parsing, independently of history and stale responses."""
import asyncio
import os
from playwright.async_api import async_playwright, expect

BASE = 'http://127.0.0.1:8791/captae/'


async def run(browser, width):
    page = await browser.new_page(locale='zh-CN', viewport={'width': width, 'height': 840})
    page.set_default_timeout(6000)
    jobs, posts = [], []
    held, release = asyncio.Event(), asyncio.Event()
    first = dict(id='1', state='probe_queued')
    second = dict(id='2', state='probing')
    previous = dict(id='3', state='failed', title='旧任务', error='no_media')

    async def serve(route):
        if route.request.method == 'GET':
            return await route.fulfill(json={'jobs': jobs})
        posts.append(route.request.post_data_json)
        if len(posts) == 2:
            held.set()
            await release.wait()
            return await route.fulfill(json=first)
        if len(posts) == 4:
            return await route.fulfill(json={'error': 'invalid_link'}, status=400)
        job = first if len(posts) == 1 else second
        jobs[:] = [job, previous]
        await route.fulfill(json=job, status=202)

    try:
        await page.route('**/captae/api/jobs', serve)
        await page.goto(BASE)
        read = page.locator('#read')
        link = page.locator('#share')
        clear = page.get_by_role('button', name='清空分享链接')
        refresh = page.get_by_role('button', name='刷新', exact=True)
        await link.fill('https://x.com/demo/status/1')
        await read.click()
        await page.locator('#result[data-job-id="1"]').wait_for()
        await page.locator('#history').get_by_text('旧任务').click()
        first.update(state='probing')
        await refresh.click()
        await expect(page.locator('#history')).to_contain_text('正在读取帖子')
        await expect(read).to_be_disabled(timeout=1000)
        await expect(read).to_have_attribute('aria-busy', 'true')
        await expect(read).to_have_css('color', 'rgb(86, 89, 101)')
        await page.locator('#share-form').evaluate('form=>form.requestSubmit()')
        first.update(state='failed', error='no_media')
        await refresh.click()
        await expect(read).to_be_enabled()
        assert len(posts) == 1
        await read.click()
        await asyncio.wait_for(held.wait(), 4)
        await expect(read).to_be_disabled()
        await clear.click()
        await expect(read).to_be_enabled()
        await link.fill('https://x.com/demo/status/2')
        await read.click()
        await page.locator('#result[data-job-id="2"]').wait_for()
        async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/jobs')):
            release.set()
        await refresh.click()
        await expect(page.locator('#result')).to_contain_text('正在读取帖子')
        await expect(read).to_be_disabled()
        assert len(posts) == 3 and len({p['requestId'] for p in posts}) == 3
        await link.fill('')
        await expect(read).to_be_enabled()
        await link.fill('bad-link')
        await read.click()
        await expect(page.locator('#error')).to_be_visible()
        await expect(read).to_be_enabled()
        await link.fill('https://x.com/demo/status/3')
        await read.click()
        await expect(read).to_be_disabled()
        second.update(state='select', entries=[dict(n=1, kind='image')], files=[])
        await refresh.click()
        await expect(page.locator('.media-choice')).to_have_count(1)
        await expect(read).to_be_enabled()
        await expect(read).to_have_attribute('aria-busy', 'false')
        print(width, 'read lock and clear passed')
    finally:
        release.set()
        await page.close()


async def main():
    async with async_playwright() as p:
        for name, width in [('chromium', 1280), ('webkit', 390)]:
            options = {} if name == 'webkit' else {'executable_path': os.environ.get(
                'CHROME_BIN', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')}
            browser = await getattr(p, name).launch(headless=True, **options)
            try:
                await run(browser, width)
            finally:
                await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
