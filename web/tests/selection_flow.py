"""Regression for stable thumbnails, multi-selection and cumulative in-place downloads."""
import asyncio, os
from pathlib import Path
from playwright.async_api import async_playwright, expect

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, executable_path=os.environ.get('CHROME_BIN','/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
        try:
            page = await browser.new_page(locale='zh-CN', viewport={'width':1280,'height':900}, accept_downloads=True)
            errors=[]; page.on('pageerror', lambda err: errors.append(str(err)))
            previews=[]; page.on('request', lambda req: previews.append(req.url) if '/previews/' in req.url else None)
            await page.goto('http://127.0.0.1:8791/captae/')
            await page.get_by_label('分享链接', exact=True).fill('https://x.com/demo/status/123')
            await page.get_by_role('button',name='读取链接',exact=True).click()
            await page.locator('.media-choice img').first.wait_for(timeout=10000)
            assert not await page.get_by_text('全部素材',exact=True).count()
            await page.wait_for_function('Array.from(document.querySelectorAll(".media-choice img")).every(i=>i.complete&&i.naturalWidth>0)')
            count=len(previews)
            await page.evaluate('window.originalImages=[...document.querySelectorAll(".media-choice img")]')
            for n in (1,3,1,1): await page.locator(f'.media-choice[data-entry="{n}"]').click()
            await expect(page.get_by_role('checkbox',checked=True)).to_have_count(2)
            assert await page.get_by_role('button',name='下载所选素材（2）',exact=True).count()==1
            assert await page.evaluate('originalImages.every((img,i)=>img===document.querySelectorAll(".media-choice img")[i])')
            assert len(previews)==count, 'Selecting must not request thumbnails again'
            await page.get_by_role('button',name='下载所选素材',exact=False).click()
            await page.get_by_role('button',name='开始下载',exact=True).click()
            await page.locator('.media-choice[data-entry="3"][data-state="ready"]').wait_for(timeout=10000)
            assert await page.locator('.media-choice').count()==3
            assert await page.locator('.media-choice[data-state="ready"]').count()==2
            await expect(page.get_by_role('checkbox',checked=True)).to_have_count(0)
            assert await page.evaluate('originalImages.every((img,i)=>img===document.querySelectorAll(".media-choice img")[i])')
            assert len(previews)==count, 'Download completion must keep the existing thumbnail nodes'
            async with page.expect_download() as event: await page.locator('.media-choice[data-entry="1"]').click()
            download=await event.value
            assert download.suggested_filename.endswith('.jpg')
            assert await page.locator('.media-choice[data-entry="1"]').get_by_role('button').count()==1
            await page.locator('.media-choice[data-entry="2"]').click()
            await page.get_by_role('button',name='下载所选素材',exact=False).click()
            await page.locator('.media-choice[data-entry="2"][data-state="ready"]').wait_for(timeout=10000)
            assert await page.locator('.media-choice[data-state="ready"]').count()==3
            assert await page.get_by_role('button',name='下载所选素材',exact=False).is_disabled()
            assert await page.locator('a[href*="/archive"]').count()==0
            await page.get_by_role('button',name='批量保存图片（2）',exact=True).click()
            queue=asyncio.Queue();page.on('download',queue.put_nowait)
            await page.get_by_role('button',name='批量下载到文件（2）',exact=True).click()
            files=await asyncio.wait_for(asyncio.gather(queue.get(),queue.get()),10)
            page.remove_listener('download',queue.put_nowait)
            files.sort(key=lambda item:item.suggested_filename)
            assert [Path(d.suggested_filename).suffix for d in files]==['.jpg','.gif']
            assert Path(await files[1].path()).read_bytes()[:6] in (b'GIF87a',b'GIF89a')
            await page.get_by_role('button',name='关闭',exact=True).click()
            await expect(page.locator('[data-slot="dialog-content"]')).to_have_count(0)
            await page.screenshot(path='/tmp/captae-batch-desktop.png',full_page=True)
            await page.reload(); await page.locator('.media-choice[data-state="ready"]').first.wait_for()
            assert await page.locator('.media-choice[data-state="ready"]').count()==3
            phone = await browser.new_context(locale='zh-CN', viewport={'width':390,'height':844}, is_mobile=True, has_touch=True,
                user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile Safari/604.1')
            await phone.add_cookies(await page.context.cookies())
            mobile=await phone.new_page(); await mobile.goto('http://127.0.0.1:8791/captae/')
            await mobile.locator('.media-choice[data-state="ready"]').first.wait_for()
            assert not await mobile.evaluate('document.documentElement.scrollWidth > innerWidth')
            await mobile.screenshot(path='/tmp/captae-batch-mobile.png',full_page=True)
            await mobile.locator('.media-choice[data-entry="1"]').click()
            await mobile.get_by_role('dialog').locator('img.save-preview').wait_for()
            assert await mobile.get_by_role('link',name='打开原图',exact=True).count()==1
            await mobile.get_by_role('button',name='关闭',exact=True).click()
            await expect(mobile.locator('[data-slot="dialog-content"]')).to_have_count(0)
            await mobile.locator('.media-choice[data-entry="3"]').click()
            await mobile.get_by_role('dialog').locator('video').wait_for()
            assert await mobile.get_by_role('link',name='打开视频',exact=True).count()==1
            assert not errors,errors
            await phone.close()
            print('PASS: multi-select, no thumbnail remount/refetch, in-place receipts, second batch, repeat save, separate file downloads, reload, mobile image/video saving')
        finally: await browser.close()
asyncio.run(main())
