"""Check the painted label even if a download prompt suspends the first animation frame."""
import os
import subprocess
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = 'http://127.0.0.1:8791/captae/'


def check_label(page, name):
    button = page.get_by_role('button', name=name, exact=True)
    button.wait_for()
    # Wait only for the enclosing dialog to open. Label animations stay paused.
    dialog = page.get_by_role('dialog')
    if dialog.count():
        expect(dialog).to_have_css('opacity', '1')
    # An accessible name can come from invisible text. Look for contrasting strokes
    # inside the pill, away from the rim, shadows and focus ring.
    png = button.screenshot(scale='css')
    pixels = subprocess.check_output([
        'ffmpeg', '-v', 'error', '-i', 'pipe:0', '-vf', 'crop=iw*0.68:ih*0.56',
        '-pix_fmt', 'gray', '-f', 'rawvideo', '-'
    ], input=png)
    levels = sorted(pixels)
    assert levels[-40] - levels[39] > 90, (name, 'missing label', levels[39], levels[-40])
    return button


def close_dialog(page):
    page.get_by_role('button', name='关闭', exact=True).click()
    page.locator('[data-slot="dialog-content"]').wait_for(state='detached')


def gallery(page, sequential):
    # Eight prepared images as in the reported batch, plus one selectable item.
    job = dict(id='1' * 32, state='ready',
               entries=[dict(n=n, kind='image') for n in range(1, 10)],
               files=[dict(entry=n, name=f'{n}.png', kind='image', mime='image/png') for n in range(1, 9)])
    page.route('**/captae/api/jobs', lambda r: r.fulfill(json={'jobs': [job]}))
    page.goto(BASE)
    # Keep this test focused on the visible progress. image_save_flow checks the actual files.
    page.evaluate("""() => {
        window.downloads = [];
        document.addEventListener('click', event => {
            if (event.target.matches('a[download]')) {
                event.preventDefault();
                window.downloads.push(event.target.download);
            }
        });
    }""")
    # Model a browser pausing animations at the moment it opens native download UI.
    page.add_style_tag(content='button * { animation-play-state: paused !important }')
    check_label(page, '读取链接')
    assert check_label(page, '下载所选素材（0）').is_disabled()
    page.get_by_role('button', name='批量保存图片（8）', exact=True).click()
    if not sequential:
        check_label(page, '批量下载到文件（8）').click()
        assert page.evaluate('window.downloads.length') == 8
        close_dialog(page)
        return
    for n in range(1, 9):
        button = check_label(page, f'下载第 {n} 张（共 8 张）')
        button.click()
        assert page.evaluate('window.downloads.at(-1)').endswith(f'-{n}.png')
    assert check_label(page, '本批下载请求已发起').is_disabled()
    close_dialog(page)
    page.locator('[data-entry="9"] .preview').click()
    assert check_label(page, '下载所选素材（1）').is_enabled()

    # Sharing changes the primary label after the images finish loading.
    page.route('**/files/*', lambda r: r.fulfill(path=Path(__file__).resolve().parents[1] / 'logo.png'))
    page.evaluate("""() => {
        Object.defineProperty(navigator, 'share', {value: async () => {}});
        Object.defineProperty(navigator, 'canShare', {value: () => true});
    }""")
    for trigger, label in ((page.locator('[data-entry="1"] .preview'), '打开系统保存菜单'),
                           (page.get_by_role('button', name='批量保存图片（8）', exact=True), '保存到相册（8 张）')):
        trigger.click()
        assert check_label(page, label).is_enabled()
        close_dialog(page)


def admin(page):
    # Render the two admin states without signing in or changing the billing setting.
    page.goto(BASE + 'admin/')
    check_label(page, '登录')
    page.route('**/admin/api/*', lambda r: r.fulfill(json={'enabled': False, 'tokens': [], 'orders': []}))
    page.reload()
    check_label(page, '生成 token')


def main():
    with sync_playwright() as p:
        if os.environ.get('CAPTAE_TEST_BROWSER') == 'webkit':
            browser = p.webkit.launch()
        else:
            browser = p.chromium.launch(executable_path=os.environ.get(
                'CHROME_BIN', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
        try:
            for theme in ('light', 'dark'):
                page = browser.new_page(locale='zh-CN', color_scheme=theme, is_mobile=True, has_touch=True,
                                        user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile Safari/604.1',
                                        viewport={'width': 390, 'height': 844})
                page.set_default_timeout(10000)
                page.add_init_script("Object.defineProperty(navigator, 'share', {value: undefined, configurable: true})")
                gallery(page, sequential=True)
                admin(page)
                page.close()
                desktop = browser.new_page(locale='zh-CN', color_scheme=theme, viewport={'width': 1440, 'height': 900})
                desktop.add_init_script("Object.defineProperty(navigator, 'share', {value: undefined})")
                gallery(desktop, sequential=False)
                desktop.close()
                print('PASS:', theme, 'read, selection, eight sequential labels, completion, sharing, admin and desktop batch')
        finally:
            browser.close()


if __name__ == '__main__':
    main()
