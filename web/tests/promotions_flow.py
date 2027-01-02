"""Run on the disposable billing fixture only. Never point it at a live host."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

BASE = 'http://127.0.0.1:8791/captae/'


def test_campaigns(browser):
    admin = browser.new_page(locale='zh-CN', viewport={'width': 390, 'height': 844})
    errors = []
    admin.on('pageerror', lambda e: errors.append(str(e)))
    admin.set_default_timeout(4500)
    admin.goto(BASE + 'admin/')
    admin.get_by_label('密码', exact=True).fill('fixture-admin')
    admin.get_by_role('button', name='登录', exact=True).click()
    admin.get_by_role('button', name='广告管理', exact=True).click()
    master = admin.get_by_role('switch', name='全部广告')
    expect(master).not_to_be_checked()

    def click(label):
        admin.get_by_role('button', name=label, exact=True).click()

    def toggle(label):
        button = admin.get_by_role('switch', name=label, exact=True)
        button.click()
        expect(button).to_be_checked()
        expect(button).to_be_enabled()

    for slot, title in [('entry', '海风'), ('home_top', '山野')]:
        click('新建广告')
        admin.locator('#ad-channel').select_option('web')
        admin.locator('#ad-slot').select_option(slot)
        admin.get_by_label('广告主', exact=True).fill('示例')
        admin.get_by_label('广告标题', exact=True).fill(title)
        admin.get_by_label('点击行为').select_option('detail')
        admin.get_by_label('详情正文', exact=True).fill('图片介绍')
        admin.locator('#ad-image').set_input_files(Path(__file__).parents[1] / 'logo.png')
        expect(admin.locator('.ad-preview img').first).to_be_visible()
        admin.wait_for_function("document.querySelector('.ad-preview img')?.naturalWidth > 0")
        click('发布广告')
        expect(admin.locator('#ad-editor')).to_have_count(0)
    toggle('网页首页')
    toggle('网页横幅')
    toggle('全部广告')
    assert admin.evaluate('document.documentElement.scrollWidth <= innerWidth')
    for width in (320, 1280):
        page = browser.new_page(locale='zh-CN', viewport={'width': width,'height':900})
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(BASE)
        expect(page.locator('.ad-entry')).to_contain_text('海风')
        page.get_by_role('button', name='关闭广告', exact=True).click()
        expect(page.locator('.ad-strip')).to_contain_text('山野')
        page.locator('#share').fill('https://x.com/demo/status/123')
        page.get_by_role('button', name='查看详情', exact=True).click()
        expect(page.locator('.ad-detail')).to_contain_text('图片介绍')
        page.get_by_role('button', name='返回存图咪', exact=True).click()
        page.get_by_role('button', name='关闭广告', exact=True).click()
        expect(page.locator('#share')).to_have_value('https://x.com/demo/status/123')
        page.reload()
        page.wait_for_load_state('networkidle')
        expect(page.locator('.ad-entry, .ad-strip')).to_have_count(0)
        page.close()
    active = browser.new_page(locale='zh-CN')
    active.goto(BASE)
    expect(active.locator('.ad-entry')).to_be_visible()
    active.get_by_role('button', name='进入存图咪', exact=True).click()
    expect(active.locator('.ad-strip')).to_be_visible()
    active.locator('#share').fill('https://x.com/demo/status/456')
    master.click()
    expect(master).not_to_be_checked()
    expect(active.locator('.ad-strip')).to_have_count(0, timeout=30000)
    expect(active.locator('#share')).to_have_value('https://x.com/demo/status/456')
    active.close()
    page = browser.new_page(locale='zh-CN')
    page.goto(BASE)
    page.wait_for_load_state('networkidle')
    expect(page.locator('.ad-entry, .ad-strip')).to_have_count(0)
    expect(page.locator('#share')).to_be_visible()
    assert not errors, errors
    print('Ads: upload, publish, channel switches, two placements, details, close, daily limit, all off OK')


if __name__ == '__main__':
    with sync_playwright() as p:
        engine = p.webkit if os.environ.get('CAPTAE_TEST_BROWSER') == 'webkit' else p.chromium
        options = {} if engine is p.webkit else dict(executable_path=os.environ.get('CHROME_BIN','/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
        with engine.launch(**options) as browser:
            test_campaigns(browser)
