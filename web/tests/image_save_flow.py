"""Real local media, simulated system sharing: batch originals without changing video flow."""
import asyncio, os, subprocess
from pathlib import Path
from playwright.async_api import async_playwright, expect

BASE = os.environ.get('CAPTAE_IMAGE_TEST_BASE', 'http://127.0.0.1:8791')

async def read(page, number):
    await page.get_by_label('分享链接', exact=True).fill('https://x.com/demo/status/' + str(number))
    async with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/api/jobs')) as response:
        await page.get_by_role('button', name='读取链接', exact=True).click()
    created = await (await response.value).json()
    await page.wait_for_function('(id)=>document.querySelector("#result").dataset.jobId===id && document.querySelectorAll(".media-choice").length===3', arg=created['id'])

async def select(page, entries):
    for n in entries: await page.locator(f'.media-choice[data-entry="{n}"]').click()
    await page.get_by_role('button', name='下载所选素材', exact=False).click()

async def downloads(page, trigger, count):
    queue = asyncio.Queue()
    page.on('download', queue.put_nowait)
    try:
        await trigger()
        result = await asyncio.wait_for(asyncio.gather(*(queue.get() for _ in range(count))), 15)
        for item in result: assert await item.failure() is None
        # Parallel browser downloads may arrive out of order (notably in WebKit).
        return sorted(result, key=lambda item: item.suggested_filename)
    finally: page.remove_listener('download', queue.put_nowait)

async def individual_downloads(page, count):
    seen = []
    on_download = lambda item: seen.append(item)
    page.on('download', on_download)
    try:
        for n in range(1, count + 1):
            async with page.expect_download() as event:
                await page.get_by_role('button', name=f'下载第 {n} 张（共 {count} 张）', exact=True).click(timeout=5000)
            item = await event.value
            assert await item.failure() is None
            assert len(seen) == n, 'Each tap must request exactly one image'
        assert await page.get_by_role('button',name='本批下载请求已发起',exact=True).is_disabled()
        assert await page.get_by_role('button',name=f'批量下载到文件（{count}）',exact=True).count()==0
        async with page.expect_download() as retry:
            await page.get_by_role('link',name=f'重新下载第 {count} 张',exact=True).click()
        assert Path(await (await retry.value).path()).read_bytes()==Path(await seen[count-1].path()).read_bytes()
        assert await page.get_by_role('button',name='本批下载请求已发起',exact=True).is_disabled()
        return sorted(seen[:count],key=lambda item:item.suggested_filename)
    finally: page.remove_listener('download',on_download)

async def check_button_face(page, button):
    # Compare the visible middle row at both ends and further in, away from the text.
    # Reading just the glass canvas misses the paint from other layers of the page.
    box = await button.bounding_box()
    clip = dict(x=box['x'], y=box['y'] + box['height'] / 2, width=box['width'], height=1)
    png = await page.screenshot(clip=clip, scale='css')
    row = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', 'pipe:0', '-vf', 'crop=iw:1:0:0',
                                   '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'], input=png)
    width = len(row) // 3
    samples = [row[x*3:x*3+3] for x in (5, 40, width-41, width-6)]
    assert all(max(channel)-min(channel) < 8 for channel in zip(*samples)), samples
    assert min(samples[0]) < 240, 'The button should be distinguishable from the white dialog'

async def check_link_button(page):
    button = page.get_by_role('button', name='查看单张下载链接（2）', exact=True)
    await expect(button).to_be_visible()
    dialog = page.locator('[data-slot="dialog-content"]')
    await expect(dialog).to_have_css('opacity', '1')
    await check_button_face(page, button)
    await dialog.evaluate('async d => Promise.all(d.getAnimations().map(a => a.finished))')
    await check_button_face(page, button)
    await check_button_face(page, page.get_by_role('button', name='下载第 1 张（共 2 张）', exact=True))
    await button.tap()
    popup = page.locator('[data-glass-popup]')
    await expect(popup.locator('.image-file-links a')).to_have_count(2)
    await expect(popup).to_have_css('width', await button.evaluate('b => b.offsetWidth + "px"'))
    # Keep one Close action visible when the open list rotates into a short viewport.
    portrait = page.viewport_size
    await page.set_viewport_size({'width': 568, 'height': 320})
    await expect(popup).to_be_in_viewport(ratio=0.99)
    await expect(dialog.locator('.dialog-dismiss')).to_be_hidden()
    await expect(popup.get_by_role('button', name='关闭', exact=True)).to_be_in_viewport(ratio=0.99)
    await popup.get_by_role('button', name='关闭', exact=True).tap()
    await expect(popup).to_have_count(0)
    await page.set_viewport_size(portrait)
    await expect(dialog.locator('.dialog-dismiss')).to_be_visible()

async def large_album(browser, android):
    ua = 'Mozilla/5.0 (Linux; Android 14) Chrome/131.0 Mobile' if android else 'Mozilla/5.0 (iPhone) Mobile Safari'
    page = await browser.new_page(locale='zh-CN', user_agent=ua, is_mobile=True, has_touch=True,
                                  viewport={'width': 360, 'height': 740})
    job = dict(id='b' * 32, state='ready', entries=[dict(n=n, kind='image') for n in range(1, 13)],
               files=[dict(entry=n, name=f'{n}.png', kind='image', mime='image/png') for n in range(1, 13)])
    await page.route('**/api/jobs', lambda route: route.fulfill(json={'jobs': [job]}))
    await page.route('**/files/*', lambda route: route.fulfill(path=Path(__file__).resolve().parents[1] / 'logo.png'))
    await page.add_init_script("""window.groups = []; window.fail = false;
        Object.defineProperty(navigator, 'canShare', {value: () => true});
        Object.defineProperty(navigator, 'share', {value: ({files}) => {
            if (window.fail) throw new DOMException('blocked', 'NotAllowedError');
            if (!navigator.userActivation.isActive) throw Error('missing activation');
            window.groups.push(files.map(f=>f.name.split('-').at(-1)));
            return Promise.resolve();
        }});""")
    await page.goto(BASE+'/captae/')
    await page.get_by_role('button', name='批量保存图片（12）').tap()
    async def save(label):
        button = page.get_by_role('button', name=label, exact=True)
        await expect(button).to_be_enabled(timeout=12000)
        await expect(button).to_be_in_viewport()
        await button.tap()
    names = [f'{n}.png' for n in range(1, 13)]
    if android:
        await save('保存第 1–10 张（共 12 张）')
        assert await page.evaluate('groups') == [names[:10]]
        await save('保存第 11–12 张（共 12 张）')
        assert await page.evaluate('groups') == [names[:10], names[10:]]
    else:
        await save('保存到相册（12 张）')
        assert await page.evaluate('groups') == [names]
    assert not await page.evaluate('document.documentElement.scrollWidth > innerWidth')
    await page.get_by_role('button', name='关闭', exact=True).tap()
    await expect(page.get_by_role('dialog')).to_have_count(0)
    await page.evaluate('window.fail = true')
    await page.get_by_role('button', name='批量保存图片（12）').tap()
    await save('保存第 1–10 张（共 12 张）' if android else '保存到相册（12 张）')
    await expect(page.get_by_role('button', name='批量下载到文件（12）' if android else '下载第 1 张（共 12 张）')).to_be_visible()
    await page.close()

async def main():
    async with async_playwright() as p:
        browser = await p.webkit.launch(headless=True) if os.environ.get('CAPTAE_TEST_BROWSER') == 'webkit' else await p.chromium.launch(
            headless=True, executable_path=os.environ.get('CHROME_BIN', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
        try:
            context = await browser.new_context(locale='zh-CN', viewport={'width':390,'height':844}, is_mobile=True, has_touch=True,
                user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile Safari/604.1')
            await context.add_init_script("""window.shares=[]; window.cancelShare=true;
                Object.defineProperty(navigator,'canShare',{configurable:true,value:({files})=>files.every(f=>f.type.startsWith('image/'))});
                Object.defineProperty(navigator,'share',{configurable:true,value:({files})=>{
                    if(!navigator.userActivation.isActive) throw Error('Share must run in the click');
                    window.shares.push(files);return window.cancelShare?Promise.reject(new DOMException('cancel','AbortError')):Promise.resolve();}});""")
            page = await context.new_page(); errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
            await page.goto(BASE+'/captae/'); await read(page, 321)
            await select(page, [1,2])
            await page.get_by_role('heading',name='批量保存图片',exact=True).wait_for(timeout=15000)
            assert await page.locator('a[href*="/archive"]').count()==0, 'Batch saving must never offer a ZIP'
            share=page.get_by_role('button',name='保存到相册（2 张）',exact=True)
            await share.wait_for(timeout=5000)
            assert not await page.get_by_role('button',name='下载第 1 张（共 2 张）').count()
            await expect(page.get_by_role('dialog')).to_contain_text('存储图像')
            assert await page.evaluate('window.shares.length')==0, 'No automatic system share without a user gesture'
            await share.click();await page.get_by_text('已取消，可再次打开系统菜单。',exact=True).wait_for()
            await page.evaluate('window.cancelShare=false');await share.click()
            await page.get_by_text('已交给系统，请在相册中确认保存结果。',exact=True).wait_for()
            shared=await page.evaluate('async()=>Promise.all(window.shares.at(-1).map(async f=>({type:f.type,bytes:[...new Uint8Array(await f.arrayBuffer())]})))')
            assert [f['type'] for f in shared]==['image/jpeg','image/gif']
            await page.get_by_role('button',name='其他下载方式',exact=True).tap()
            # The WebGL layer can still have its previous size as the controls appear.
            await expect(page.get_by_role('dialog')).not_to_have_css('background-color', 'rgba(0, 0, 0, 0)')
            image_downloads=await individual_downloads(page,2)
            assert [Path(d.suggested_filename).suffix for d in image_downloads]==['.jpg','.gif']
            for download,file in zip(image_downloads,shared): assert Path(await download.path()).read_bytes()==bytes(file['bytes'])
            await page.get_by_role('button',name='关闭',exact=True).click()
            await expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)
            await page.get_by_role('button',name='刷新',exact=True).click()
            await expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)  # Polling must not reopen a completed batch.
            # Pure video still opens its quality selection, then its original save UI.
            await select(page,[3]);await page.get_by_role('heading',name='选择下载清晰度',exact=True).wait_for()
            field = page.get_by_role('combobox', name='清晰度')
            await expect(field).to_be_disabled()
            await expect(field).to_have_css('opacity', '1')
            await expect(page.get_by_role('dialog')).to_contain_text('没有可切换的清晰度')
            await page.get_by_role('button',name='开始下载',exact=True).click()
            await page.locator('.media-choice[data-entry="3"][data-state="ready"]').wait_for(timeout=10000)
            await expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)
            await page.locator('.media-choice[data-entry="3"]').click();await page.get_by_role('dialog').locator('video').wait_for()
            await page.get_by_role('button',name='关闭',exact=True).click()
            await expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)
            # A new mixed selection shares images only, and a later batch excludes prior images.
            share=page.get_by_role('button',name='保存到相册（1 张）',exact=True)
            await read(page,322);await select(page,[1,3])
            await page.get_by_role('heading',name='选择下载清晰度',exact=True).wait_for()
            await page.get_by_role('button',name='开始下载',exact=True).click()
            await share.wait_for(timeout=15000);await share.click()
            assert await page.evaluate('window.shares.at(-1).map(f=>f.type)')==['image/jpeg']
            await page.get_by_role('button',name='关闭',exact=True).click()
            await expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)
            await select(page,[2]);await share.wait_for(timeout=15000);await share.click()
            assert await page.evaluate('window.shares.at(-1).map(f=>f.type)')==['image/gif']
            await page.get_by_role('button',name='关闭',exact=True).click()
            await expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)
            await page.reload();await page.locator('.media-choice[data-state="ready"]').first.wait_for()
            await expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)  # Reload must not repeat saving.
            # HTTP/unsupported sharing sends separate originals, never an archive or a video.
            await page.evaluate("Object.defineProperty(navigator,'share',{configurable:true,value:undefined})")
            await read(page,323);await select(page,[1,2,3])
            # Let the glass finish its initial paint while the dialog is still scaled down.
            # WebKit can attribute an unrelated blocked SVG from the glass snapshot
            # to add_style_tag. Check the applied rule without changing the page CSP.
            delay = await page.evaluate_handle("""() => {
                const style = document.createElement('style')
                style.textContent = '.save-dialog:not([data-ending-style]) { transition-delay: 0s, 1.6s !important }'
                document.head.append(style)
                return style
            }""")
            await expect(page.locator('.save-dialog')).to_have_css('transition-delay', '0s, 1.6s')
            await page.get_by_role('button',name='开始下载',exact=True).tap()
            await page.get_by_role('heading',name='批量保存图片',exact=True).wait_for(timeout=15000)
            assert await page.get_by_role('button', name='保存到相册', exact=False).count()==0
            await check_link_button(page)
            await delay.evaluate('style => style.remove()')
            image_downloads=await individual_downloads(page,2)
            assert sorted(Path(d.suggested_filename).suffix for d in image_downloads)==['.gif','.jpg']
            for download in image_downloads: assert not Path(await download.path()).read_bytes().startswith(b'PK\x03\x04')
            await page.get_by_role('button',name='查看单张下载链接（2）',exact=True).click()
            assert await page.locator('.image-file-links a').count()==2
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
            await page.screenshot(path='/tmp/captae-batch-image-save.png')
            assert not errors,errors
            # Desktop automatically downloads separate original files to its default destination.
            desktop=await browser.new_page(locale='zh-CN',viewport={'width':1440,'height':900})
            await desktop.goto(BASE+'/captae/');await read(desktop,324)
            image_downloads=await downloads(desktop,lambda:select(desktop,[1,2]),2)
            for download,file in zip(image_downloads,shared): assert Path(await download.path()).read_bytes()==bytes(file['bytes'])
            await desktop.get_by_role('button',name='批量保存图片（2）',exact=True).click()
            await desktop.get_by_role('button',name='批量下载到文件（2）',exact=True).wait_for()
            await large_album(browser, android=False)
            await large_album(browser, android=True)
            print('PASS: single iOS share, Android Chrome groups, cancel/retry, share failure, JPEG/GIF bytes, no ZIP/video, mixed/later selections, fallback, reload, desktop and video')
        finally: await browser.close()

asyncio.run(main())
