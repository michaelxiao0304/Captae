"""Run with the loopback fixture server: uv run --with playwright python web/tests/browser_flow.py."""
import asyncio, json, os, subprocess, tempfile
from pathlib import Path
from playwright.async_api import async_playwright, expect

async def main():
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True,executable_path=os.environ.get('CHROME_BIN','/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
        try:
            page=await browser.new_page(locale='zh-CN',viewport={'width':1280,'height':950},accept_downloads=True)
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            await page.goto('http://127.0.0.1:8791/captae/')
            await page.get_by_label('分享链接', exact=True).fill('https://x.com/demo/status/123')
            await page.get_by_role('button',name='读取链接',exact=True).click()
            await page.locator('.media-choice img').first.wait_for(timeout=10000)
            assert await page.locator('.media-choice').count() == 3
            assert await page.locator('#result select').count() == 0
            await page.wait_for_function('Array.from(document.querySelectorAll(".media-choice img")).every(i=>i.complete && i.naturalWidth>0)')
            assert await page.get_by_alt_text('视频首帧').count() == 1
            # Desktop, narrow windows/tablets, and phone landscape share one layout.
            for width,height in ((768,1024),(1024,768),(1440,900),(1920,1080),(844,390)):
                await page.set_viewport_size({'width':width,'height':height})
                assert not await page.evaluate('document.documentElement.scrollWidth > innerWidth')
                result,history = await page.locator('.result').bounding_box(),await page.locator('.history').bounding_box()
                if width <= 960:
                    assert history['y'] >= result['y'] + result['height'], 'Narrow windows must stack history below media'
                else:
                    assert history['x'] >= result['x'] + result['width'], 'Wide screens keep history alongside media'
                assert (await page.locator('main').bounding_box())['width'] <= 1280
            await page.set_viewport_size({'width':1440,'height':900})
            assert await page.title() == '存图咪'
            assert await page.locator('.brand').inner_text() == '存图咪'
            logo = page.locator('.brand img')
            assert await logo.evaluate('img => img.naturalWidth === 144 && img.naturalHeight === 144')
            assert await page.locator('link[rel="icon"]').get_attribute('href') == await logo.get_attribute('src')
            # Multi-selection uses checkboxes; arrows move focus without changing selection.
            await page.get_by_role('checkbox').first.focus()
            await page.keyboard.press('Space')
            assert await page.get_by_role('checkbox').first.get_attribute('aria-checked') == 'true'
            await page.keyboard.press('ArrowRight')
            assert await page.get_by_role('checkbox').nth(1).evaluate('e=>e===document.activeElement')
            assert await page.get_by_role('checkbox',checked=True).count() == 1
            await page.keyboard.press('Space')
            await page.get_by_role('checkbox').nth(2).click()
            await page.get_by_role('button',name='下载所选素材',exact=False).click()
            await page.get_by_role('combobox',name='清晰度').wait_for()
            assert await page.get_by_role('dialog').evaluate('e=>e.contains(document.activeElement)')
            await page.keyboard.press('Escape')
            await expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)
            assert await page.get_by_role('button',name='下载所选素材').evaluate('e=>e===document.activeElement')
            await page.screenshot(path='/tmp/captae-desktop-gallery.png',full_page=True)
            await page.get_by_role('button',name='下载所选素材',exact=False).click(timeout=10000)
            await page.get_by_role('button',name='开始下载',exact=True).click()
            await page.locator('.media-choice[data-state="ready"]').nth(2).wait_for(timeout=10000)
            assert await page.locator('a[href*="/archive"]').count()==0
            with tempfile.TemporaryDirectory() as tmp:
                for entry, name in [(2,'2.gif'), (3,'3.mp4')]:
                    async with page.expect_download() as event: await page.locator(f'.media-choice[data-entry="{entry}"]').click()
                    await (await event.value).save_as(Path(tmp)/name)
                def streams(name):
                    result = subprocess.check_output(['ffprobe', '-v', 'error', '-count_frames',
                        '-show_entries', 'stream=codec_name,nb_read_frames', '-of', 'json', str(Path(tmp)/name)])
                    return json.loads(result)['streams']
                assert int(streams('2.gif')[0]['nb_read_frames']) == 4
                assert {s['codec_name'] for s in streams('3.mp4')} == {'h264', 'aac'}
            await page.set_viewport_size({'width':390,'height':844})
            assert not await page.evaluate('document.documentElement.scrollWidth > innerWidth')
            await page.reload();await page.locator('.media-choice[data-state="ready"]').nth(2).wait_for(timeout=10000)
            # Hold an old task-list response while a new task is created.
            captured,release=asyncio.Event(),asyncio.Event()
            async def stale_list(route):
                if route.request.method=='GET' and not captured.is_set():
                    response=await route.fetch();captured.set();await release.wait();await route.fulfill(response=response)
                else: await route.continue_()
            await page.route('**/api/jobs',stale_list)
            await page.get_by_role('button',name='刷新',exact=True).click();await asyncio.wait_for(captured.wait(),5)
            await page.get_by_label('分享链接', exact=True).fill('https://x.com/demo/status/456')
            async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/jobs')) as event:
                await page.get_by_role('button',name='读取链接',exact=True).click()
            created=await (await event.value).json()
            release.set()
            await page.get_by_role('checkbox').first.wait_for(timeout=10000)
            for box in await page.get_by_role('checkbox').all(): await box.click()
            await page.get_by_role('button',name='下载所选素材',exact=False).click(timeout=10000)
            await page.get_by_role('button',name='开始下载',exact=True).click()
            await page.locator(f'.media-choice[data-state="ready"] img[src*="{created["id"]}/previews/"]').nth(2).wait_for(timeout=10000)
            await page.unroute('**/api/jobs')
            await page.route('**/api/jobs', lambda route: route.abort('internetdisconnected'))
            await page.get_by_role('button',name='刷新',exact=True).click()
            await page.get_by_text('网络连接失败，请重试。',exact=True).wait_for(timeout=5000)
            # Old/incomplete responses cannot fabricate a video or offer an empty download.
            empty_page = await browser.new_page(locale='zh-CN')
            fixture = {}
            await empty_page.route('**/captae/api/**',lambda route: route.fulfill(
                status=200,content_type='application/json',body=json.dumps({'jobs':[fixture]})))
            for fixture in ({'id':'empty','state':'select','entries':[],'album':True},
                            {'id':'empty','state':'ready','files':[]},
                            {'id':'empty','state':'select','entries':[{'n':1,'kind':'audio'}]},
                            {'id':'empty','state':'failed','error':'no_media'}):
                await empty_page.goto('http://127.0.0.1:8791/captae/')
                await empty_page.locator('#result').get_by_text('未发现可下载的图片、动图或视频，请尝试其他链接。',exact=True).wait_for(timeout=5000)
                assert await empty_page.locator('#result .media-choice, #result .file, #result button, #result a, #result select').count() == 0
            fixture = {'id':'note','state':'failed','error':'xhs_images_unavailable'}
            await empty_page.goto('http://127.0.0.1:8791/captae/')
            result = empty_page.locator('#result')
            await result.get_by_text('未能从小红书分享页读取到可下载的图片或视频。请确认笔记可公开访问，重新复制分享链接后再试。', exact=True).wait_for(timeout=5000)
            assert await result.locator('.media-choice, .file, button, a, select').count() == 0
            await empty_page.close()
            # Phone layout and saving: test the UI with iPhone and Android user agents.
            for device, agent in [('ios', 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile Safari/604.1'), ('android', 'Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 Chrome/130 Mobile Safari/537.36')]:
                context = await browser.new_context(locale='zh-CN', user_agent=agent, viewport={'width':390,'height':844}, is_mobile=True, has_touch=True)
                phone = await context.new_page()
                await phone.goto('http://127.0.0.1:8791/captae/')
                await phone.get_by_label('分享链接', exact=True).fill('https://x.com/demo/status/987')
                await phone.get_by_role('button',name='读取链接',exact=True).click()
                await phone.locator('.media-choice img').first.wait_for(timeout=10000)
                for width in (320, 375, 390, 430):
                    await phone.set_viewport_size({'width':width,'height':844})
                    assert not await phone.evaluate('document.documentElement.scrollWidth > innerWidth')
                    assert await phone.locator('#share').evaluate('e=>parseFloat(getComputedStyle(e).fontSize)') >= 16
                assert await phone.title() == '存图咪'
                await phone.screenshot(path='/tmp/captae-'+device+'-gallery.png', full_page=True)
                await phone.set_viewport_size({'width':844,'height':390})
                for box in await phone.get_by_role('checkbox').all(): await box.click()
                await phone.get_by_role('button',name='下载所选素材').click()
                bounds = await phone.get_by_role('dialog').bounding_box()
                assert bounds['y'] >= 0 and bounds['y'] + bounds['height'] <= 390
                await phone.get_by_role('button',name='开始下载').click()
                await phone.set_viewport_size({'width':390,'height':844})
                await phone.locator('.media-choice[data-state=ready]').nth(2).wait_for(timeout=10000)
                # The selected images now offer one batch-save action; video controls stay separate.
                await phone.get_by_role('heading',name='批量保存图片',exact=True).wait_for()
                await phone.get_by_role('button',name='关闭',exact=True).click()
                await expect(phone.locator('[data-slot="dialog-content"]')).to_have_count(0)
                # Loopback is secure. Simulate a supported system share target and its cancellation.
                await phone.evaluate("Object.defineProperty(navigator, 'canShare', {configurable:true,value:()=>true}); Object.defineProperty(navigator,'share',{configurable:true,value:(data)=>{window.sharedName=data.files[0].name;return Promise.reject(new DOMException('cancel','AbortError'))}})")
                await phone.locator('.media-choice[data-state=ready]').first.click()
                await phone.get_by_role('button',name='打开系统保存菜单').click(timeout=10000)
                await phone.get_by_text('已取消，可再次打开系统菜单。',exact=True).wait_for()
                assert (await phone.evaluate('window.sharedName')).endswith('.jpg')
                await phone.get_by_role('button',name='关闭',exact=True).click()
                await expect(phone.locator('[data-slot="dialog-content"]')).to_have_count(0)
                # HTTP/unsupported API fallback still exposes the original and native video player.
                await phone.evaluate("Object.defineProperty(navigator,'share',{configurable:true,value:undefined})")
                await phone.locator('.media-choice[data-state=ready]').nth(2).click()
                await phone.get_by_role('dialog').locator('video').wait_for()
                for _ in range(100):
                    state = await phone.get_by_role('dialog').locator('video').evaluate('(video)=>({ready:video.readyState,error:video.error && video.error.message})')
                    if state['ready'] >= 1: break
                    await asyncio.sleep(.1)
                assert state['ready'] >= 1, state
                assert await phone.get_by_role('link',name='打开视频',exact=True).count() == 1
                await phone.screenshot(path='/tmp/captae-'+device+'-save.png', full_page=True)
                await context.close()
            assert not errors,errors
            print('PASS: titles, 320–1920px layouts, desktop keyboard and dialog focus, phone landscape, thumbnails, original GIF/video downloads, mobile saving UI, share cancellation, Range playback, reload, stale polling, offline error')
        finally: await browser.close()

asyncio.run(main())
