"""Exercise the real quality dialog and completion notification on phone and desktop."""
import os
from playwright.sync_api import sync_playwright, expect


def check(browser, mobile, manual=False):
    page = browser.new_page(locale='zh-CN', viewport={'width': 375 if mobile else 1280, 'height': 812},
                            is_mobile=mobile, has_touch=mobile)
    downloads, errors = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    job = dict(id='a' * 32, title='douyin.com · 7722701635251719443', state='select', files=[],
               entries=[dict(n=1, kind='video', qualities=['1080p', '720p', '576p'])],
               qualities=[dict(label=v, bytes=None) for v in ('720p', '576p', '1080p')])

    def respond(route):
        if route.request.url.endswith('/download'):
            downloads.append(route.request.post_data_json)
            # The confirmation dialog stays open until the request is accepted.
            expect(page.get_by_role('dialog')).to_be_visible()
            job.update(state='downloading', downloadEntries=[1])
            return route.fulfill(json=job)
        return route.fulfill(json={'jobs': [job]})

    page.route('**/api/jobs**', respond)
    page.goto('http://127.0.0.1:8791/captae/')
    expect(page.locator('.intro > *')).to_have_text(['让喜欢的内容，留在手边。', '粘贴分享链接，下载图片、动图与视频。'])
    page.locator('.media-choice').click()
    prepare = page.get_by_role('button', name='下载所选素材', exact=False)
    field = page.get_by_role('combobox', name='清晰度')
    prepare.click()
    expect(field).to_contain_text('1080p')
    expect(page.get_by_role('dialog')).to_contain_text('共 3 种清晰度，最高 1080p。')
    expect(field).not_to_contain_text('MB')
    field.click()
    options = page.get_by_role('listbox')
    expect(options).to_be_visible()
    expect(options).not_to_have_css('background-color', 'rgba(0, 0, 0, 0)')
    expect(page.locator('[data-slot="select-content"]')).to_have_css('width', field.evaluate('b => getComputedStyle(b).width'))
    expect(page.get_by_role('option', name='自动选择', exact=True)).to_be_visible()
    expect(page.get_by_role('option', name='720p', exact=True)).to_be_visible()
    page.get_by_role('option', name='576p', exact=True).click()
    expect(field).to_have_attribute('aria-expanded', 'false')
    expect(field).to_contain_text('576p')
    if not manual:
        page.get_by_role('button', name='取消', exact=True).click()
        expect(page.get_by_role('dialog')).to_have_count(0)
        prepare.click()
        expect(field).to_contain_text('1080p')
    page.get_by_role('button', name='开始下载', exact=True).click()
    expect(page.locator('.media-choice')).to_have_attribute('data-state', 'pending')
    assert downloads == [dict(entries=[1], quality='576p' if manual else '1080p')]
    notice = page.locator('[data-slot="toast-title"]').filter(has_text='视频已就绪，点击卡片保存')
    expect(notice).not_to_be_visible()
    job.update(state='ready', downloadEntries=[], files=[dict(entry=1, kind='video', name='test.mp4', mime='video/mp4')])
    refresh = page.get_by_role('button', name='刷新', exact=True)
    refresh.click()
    expect(notice).to_be_visible()
    expect(page.locator('.media-choice')).to_contain_text('点击保存')
    assert '已保存到相册' not in page.locator('body').inner_text()
    assert '已下载表示' not in page.locator('#result').inner_text()
    assert not page.evaluate('document.documentElement.scrollWidth > innerWidth')
    expect(notice).not_to_be_visible(timeout=10000)
    with page.expect_response('**/api/jobs'):
        refresh.click()
    expect(notice).not_to_be_visible()
    assert not errors, errors
    page.close()


def single(browser):
    page = browser.new_page(locale='zh-CN', viewport={'width': 320, 'height': 650}, is_mobile=True, has_touch=True)
    job = dict(id='b' * 32, title='Video', state='select', files=[], entries=[dict(n=1, kind='video')],
               qualities=[dict(label='720p')])
    page.route('**/api/jobs', lambda route: route.fulfill(json={'jobs': [job]}))
    page.goto('http://127.0.0.1:8791/captae/')
    page.locator('.media-choice').click()
    page.get_by_role('button', name='下载所选素材', exact=False).click()
    field = page.get_by_role('combobox', name='清晰度')
    expect(field).to_contain_text('720p')
    expect(field).to_be_disabled()
    expect(page.get_by_role('dialog')).to_contain_text('当前仅提供 720p。')
    assert not page.evaluate('document.documentElement.scrollWidth > innerWidth')
    page.close()


with sync_playwright() as p:
    engine = os.environ.get('ENGINE', 'chromium')
    browser = p.webkit.launch() if engine == 'webkit' else p.chromium.launch(
        executable_path=os.environ.get('CHROME_BIN', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
    try:
        check(browser, True)
        check(browser, False, manual=True)
        single(browser)
        print('PASS:', engine, 'mobile and desktop, default and manual quality, video notification')
    finally:
        browser.close()
