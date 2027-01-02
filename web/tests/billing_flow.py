"""Local browser acceptance: CAPTAE_BILLING_FIXTURE=1 fixture server on 8791."""
import asyncio, os, secrets
from playwright.async_api import async_playwright, expect

BASE = 'http://127.0.0.1:8791/captae/'


async def check_miniapp_free(p):
    # Same isolated gateway as the admin session. The fixture substitutes wx.login.
    api = await p.request.new_context(base_url=BASE)
    try:
        session = await api.post('/v1/session', data={'code': 'local-simulator'})
        auth = {'Authorization': 'Bearer ' + (await session.json())['token']}
        result = await api.post('/v1/jobs', headers=auth, data={
            'requestId': secrets.token_hex(16), 'text': 'https://www.bilibili.com/opus/123456'})
        assert result.status == 202
        path = '/v1/jobs/' + (await result.json())['id']

        async def wait_for(state):
            for _ in range(100):
                job = await (await api.get(path, headers=auth)).json()
                assert job['state'] != 'failed', job
                if job['state'] == state:
                    return job
                await asyncio.sleep(.1)
            raise AssertionError(job)

        job = await wait_for('select')
        assert len(job['entries']) == 3 and 'amount' not in job
        assert (await api.post(path + '/payment', headers=auth, data={})).status == 404
        assert (await api.post(path + '/download', headers=auth, data={'entries': [1, 2, 3]})).status == 202
        ready = await wait_for('ready')
        assert len(ready['files']) == 3
        for i, mime in enumerate(('image/jpeg', 'image/gif', 'video/mp4')):
            file = await api.get(f'{path}/files/{i}', headers=auth)
            assert file.ok and file.headers['content-type'] == mime and len(await file.body()) > 100
    finally:
        await api.dispose()


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, executable_path=os.environ.get('CHROME_BIN', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
        try:
            admin = await browser.new_page(locale='zh-CN', viewport={'width': 1440, 'height': 900})
            errors = []; admin.on('pageerror', lambda e: errors.append(str(e)))
            await admin.goto(BASE + 'admin/')
            await admin.get_by_label('密码', exact=True).fill('fixture-admin')
            await admin.get_by_role('button', name='登录', exact=True).click()
            await admin.get_by_text('收费已关闭', exact=True).wait_for()
            # A cancelled confirmation must leave both the switch and the server off.
            await admin.set_viewport_size({'width': 320, 'height': 568})
            switch = admin.get_by_role('switch', name='开启收费', exact=True)
            await switch.click()
            alert = admin.get_by_role('alertdialog')
            await expect(alert).to_be_visible()
            await expect(alert).to_contain_text('仅对网页新任务生效')
            await expect(alert).to_contain_text('小程序继续免费使用')
            await alert.get_by_role('button', name='取消', exact=True).click()
            await expect(alert).to_have_count(0)
            await expect(switch).not_to_be_checked()
            await switch.click()
            await admin.get_by_role('button', name='确认开启', exact=True).click()
            await expect(admin.locator('[role=alertdialog]')).to_have_count(0)
            await admin.get_by_text('收费已开启', exact=True).wait_for()
            await check_miniapp_free(p)
            await admin.get_by_label('数量（1–100）').fill('2')
            await admin.get_by_label('备注（选填）').fill('<script>not executable</script>')
            await admin.get_by_role('button', name='生成 token', exact=True).click()
            await admin.locator('#issued-tokens').wait_for()
            await admin.wait_for_function('document.getElementById("issued-tokens").textContent.startsWith("mh_")')
            token, second = (await admin.locator('#issued-tokens').inner_text()).splitlines()
            # Admin also fits phones, with no horizontal scrolling or inaccessible controls.
            for width in (390, 768, 1440):
                await admin.set_viewport_size({'width': width, 'height': 844})
                assert not await admin.evaluate('document.documentElement.scrollWidth > innerWidth')
            await admin.screenshot(path='/tmp/captae-admin-billing.png', full_page=True)
            user = await browser.new_page(locale='zh-CN', viewport={'width': 390, 'height': 844})
            user.on('pageerror', lambda e: errors.append(str(e)))
            await user.goto(BASE)
            await user.get_by_label('单次 token').wait_for()
            await user.get_by_label('单次 token').fill(token)
            await user.get_by_label('分享链接', exact=True).fill('https://x.com/jack/status/20')
            await user.get_by_role('button', name='读取链接', exact=True).click()
            await user.locator('#result').get_by_text('未发现可下载的图片、动图或视频，请尝试其他链接。', exact=True).wait_for(timeout=10000)
            assert await user.locator('.media-choice').count() == 0
            await admin.get_by_role('button', name='刷新', exact=True).click()
            await admin.locator('#token-list').get_by_text('已绑定浏览器', exact=False).wait_for()
            # Same token retries after empty content and is consumed even before download.
            await user.get_by_label('分享链接', exact=True).fill('https://x.com/demo/status/123')
            await user.get_by_role('button', name='读取链接', exact=True).click()
            await user.locator('.media-choice img').first.wait_for(timeout=10000)
            await admin.get_by_role('button', name='刷新', exact=True).click()
            await admin.locator('#token-list').get_by_text('已消耗', exact=False).wait_for()
            await user.get_by_label('分享链接', exact=True).fill('https://x.com/demo/status/124')
            await user.get_by_role('button', name='读取链接', exact=True).click()
            await user.locator('#error').get_by_text('token 无效、已消耗、正在使用或已绑定其他浏览器。', exact=True).wait_for()
            await user.screenshot(path='/tmp/captae-web-token-mobile.png', full_page=True)
            # Free mode works in a fresh browser session without a token.
            await admin.get_by_role('switch', name='关闭收费', exact=True).click()
            await admin.get_by_text('收费已关闭', exact=True).wait_for()
            await user.reload(); await user.get_by_role('button', name='读取链接', exact=True).wait_for()
            assert not await user.get_by_label('单次 token').is_visible()
            await admin.get_by_role('button', name='退出登录', exact=True).click()
            await admin.get_by_role('button', name='登录', exact=True).wait_for()
            assert not errors, errors
            print('PASS: admin login/toggle/issuance/logout, mobile/PC layout, empty read release, successful read consumption, reuse rejected, free mode')
        finally: await browser.close()
asyncio.run(main())
