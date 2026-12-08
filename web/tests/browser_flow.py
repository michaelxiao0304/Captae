"""Run with the loopback fixture server: uv run --with playwright python web/tests/browser_flow.py."""
import asyncio, json, os, subprocess, tempfile, zipfile
from pathlib import Path
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True,executable_path=os.environ.get('CHROME_BIN','/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
        try:
            page=await browser.new_page(locale='zh-CN',viewport={'width':1280,'height':950},accept_downloads=True)
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            await page.goto('http://127.0.0.1:8791/captae/')
            await page.get_by_label('分享链接').fill('https://x.com/demo/status/123')
            await page.get_by_role('button',name='读取链接',exact=True).click()
            await page.get_by_role('button',name='准备下载',exact=True).click(timeout=10000)
            await page.get_by_role('link',name='整组下载 ZIP').wait_for(timeout=10000)
            async with page.expect_download() as event:
                await page.get_by_role('link',name='整组下载 ZIP').click()
            download=await event.value
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/'files.zip';await download.save_as(path)
                with zipfile.ZipFile(path) as bundle:
                    assert bundle.namelist()==['1.jpg','2.gif','3.mp4'] and bundle.testzip() is None
                    bundle.extractall(tmp)
                def streams(name):
                    result = subprocess.check_output(['ffprobe', '-v', 'error', '-count_frames',
                        '-show_entries', 'stream=codec_name,nb_read_frames', '-of', 'json', str(Path(tmp)/name)])
                    return json.loads(result)['streams']
                assert int(streams('2.gif')[0]['nb_read_frames']) == 4
                assert {s['codec_name'] for s in streams('3.mp4')} == {'h264', 'aac'}
            await page.set_viewport_size({'width':390,'height':844})
            assert not await page.evaluate('document.documentElement.scrollWidth > innerWidth')
            await page.reload();await page.get_by_role('link',name='整组下载 ZIP').wait_for(timeout=10000)
            # Hold an old task-list response while a new task is created.
            captured,release=asyncio.Event(),asyncio.Event()
            async def stale_list(route):
                if route.request.method=='GET' and not captured.is_set():
                    response=await route.fetch();captured.set();await release.wait();await route.fulfill(response=response)
                else: await route.continue_()
            await page.route('**/api/jobs',stale_list)
            await page.get_by_role('button',name='刷新',exact=True).click();await asyncio.wait_for(captured.wait(),5)
            await page.get_by_label('分享链接').fill('https://x.com/demo/status/456')
            async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/jobs')) as event:
                await page.get_by_role('button',name='读取链接',exact=True).click()
            created=await (await event.value).json()
            release.set()
            await page.get_by_role('button',name='准备下载',exact=True).click(timeout=10000)
            await page.locator(f'a[href*="{created["id"]}/archive"]').wait_for(timeout=10000)
            await page.unroute('**/api/jobs')
            await page.route('**/api/jobs', lambda route: route.abort('internetdisconnected'))
            await page.get_by_role('button',name='刷新',exact=True).click()
            await page.get_by_text('网络连接失败，请重试。',exact=True).wait_for(timeout=5000)
            assert not errors,errors
            print('PASS: browser files, ZIP, GIF frames, video/audio, mobile layout, reload, stale polling, and offline error')
        finally: await browser.close()

asyncio.run(main())
