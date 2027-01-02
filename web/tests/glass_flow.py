"""Liquid Glass forms, fallback accessibility and stable mobile scroll, on isolated fixtures."""
import asyncio, os
from playwright.async_api import async_playwright, expect

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, executable_path=os.environ.get('CHROME_BIN', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
        try:
            page = await browser.new_page(locale='zh-CN', viewport={'width':390,'height':844}, is_mobile=True, has_touch=True)
            errors = []; page.on('pageerror', lambda e: errors.append(str(e)))
            await page.goto('http://127.0.0.1:8791/captae/')
            share = page.get_by_label('分享链接', exact=True)
            await share.fill('https://x.com/demo/status/123')
            await page.get_by_role('button', name='清空分享链接', exact=True).click(timeout=3000)
            assert await share.input_value() == ''
            assert await share.evaluate('e=>e===document.activeElement')
            await share.fill('https://x.com/demo/status/123')
            await page.evaluate('window.scrollTo(0,0)')
            before = await page.locator('#share-form').bounding_box()
            await page.get_by_role('button', name='读取链接', exact=True).click()
            await page.locator('.media-choice img').first.wait_for()
            after = await page.locator('#share-form').bounding_box()
            assert abs(before['y'] - after['y']) < 1, (before, after)
            assert not await page.evaluate('document.documentElement.scrollWidth > innerWidth')
            await page.emulate_media(color_scheme='dark', reduced_motion='reduce')
            await page.get_by_role('checkbox').first.check()
            await expect(page.get_by_role('checkbox').first).to_be_checked()
            await page.screenshot(path='/tmp/captae-glass-dark.png', full_page=True)
            # Exercise the kit's own fallback; no application fallback/engine changes.
            fallback = await browser.new_page(locale='en-US', viewport={'width':320,'height':740}, reduced_motion='reduce')
            await fallback.add_init_script("""const original=HTMLCanvasElement.prototype.getContext;
                HTMLCanvasElement.prototype.getContext=function(type,...args){return type.startsWith('webgl')?null:original.call(this,type,...args)};""")
            fallback.on('pageerror', lambda e: errors.append(str(e)))
            await fallback.goto('http://127.0.0.1:8791/captae/')
            await fallback.get_by_label('Share link', exact=True).fill('https://x.com/demo/status/123')
            await fallback.get_by_role('button', name='Read link', exact=True).click()
            await fallback.locator('.media-choice img').first.wait_for()
            await fallback.get_by_role('checkbox').first.check()
            await expect(fallback.get_by_role('checkbox').first).to_be_checked()
            assert not await fallback.evaluate('document.documentElement.scrollWidth > innerWidth')
            # Controls must fit their panels, not just be clipped by the page boundary.
            assert await fallback.locator('#share-form button, .actions button').evaluate_all('(es)=>es.every(e=>e.getBoundingClientRect().right<=innerWidth && e.getBoundingClientRect().left>=0)')
            await fallback.screenshot(path='/tmp/captae-glass-fallback.png', full_page=True)
            assert not errors, errors
            print('PASS: clear/focus, no read scroll, mobile bounds, dark/reduced motion, English 320px, no-WebGL fallback remains usable')
        finally: await browser.close()
asyncio.run(main())
