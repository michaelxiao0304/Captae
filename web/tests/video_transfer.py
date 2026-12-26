"""Run against api/tests/serve_browser_fixture.py. Uses its generated MP4."""
import os
import tempfile
from pathlib import Path
from playwright.sync_api import expect, sync_playwright


def check(browser, agent):
    page = browser.new_page(locale='zh-CN', viewport={'width': 390, 'height': 844},
                            is_mobile=True, has_touch=True, user_agent=agent, accept_downloads=True)
    page.set_default_timeout(15000)
    page.add_init_script("""
        const release = URL.revokeObjectURL.bind(URL)
        URL.revokeObjectURL = url => { window.released = url; release(url) }
        Object.defineProperty(navigator, 'canShare', {value: () => true})
        Object.defineProperty(navigator, 'share', {value: async ({files}) => {
          if (window.cancelShare) throw new DOMException('cancel', 'AbortError')
          window.shared = Array.from(new Uint8Array(await files[0].arrayBuffer()))
        }})
    """)
    transfers = []
    page.on('request', lambda req: transfers.append(req.resource_type) if '/files/' in req.url else None)
    page.goto('http://127.0.0.1:8791/captae/')
    page.locator('#share').fill('https://x.com/demo/status/123')
    page.locator('#read').click()
    card = page.locator('.media-choice[data-entry="3"]')
    card.locator('.preview').click()
    page.get_by_role('button', name='下载所选素材').click()
    page.get_by_role('button', name='开始下载', exact=True).click()
    expect(card).to_have_attribute('data-state', 'ready')
    card.locator('.preview').click()
    share = page.get_by_role('button', name='打开系统保存菜单')
    page.evaluate('window.cancelShare = true')
    share.click()
    expect(page.get_by_text('已取消，可再次打开系统菜单。')).to_be_visible()
    page.evaluate('window.cancelShare = false')
    share.click()
    expect(page.get_by_role('status').filter(has_text='已交给系统')).to_be_visible()
    shared = bytes(page.evaluate('window.shared'))
    assert shared[4:8] == b'ftyp'
    download = page.get_by_role('link', name='下载到文件', exact=True)

    def check_download():
        with page.expect_download() as event:
            download.click()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'video.mp4'
            event.value.save_as(target)
            assert target.read_bytes() == shared

    check_download()
    assert transfers == ['fetch'], transfers
    player = page.locator('video.save-preview')
    local = download.get_attribute('href')
    assert local.startswith('blob:') and player.get_attribute('src') == local
    expect(page.get_by_role('link', name='打开视频')).to_have_attribute('href', local)
    expect(player).to_have_js_property('videoWidth', 320)
    page.get_by_role('button', name='关闭', exact=True).click()
    expect(player).to_have_count(0)
    assert page.evaluate('window.released') == local

    # Hold the next share request. A direct download should cancel it immediately.
    page.evaluate("""() => {
      const original = window.fetch
      window.fetch = (url, init) => String(url).includes('/files/')
        ? new Promise((_, reject) => {
            window.fetch = original
            window.preparing = init.signal
            init.signal.addEventListener('abort', () => reject(new DOMException('cancel', 'AbortError')))
          })
        : original(url, init)
    }""")
    card.locator('.preview').click()
    expect(page.get_by_role('button', name='正在准备系统分享…')).to_be_visible()
    assert page.evaluate('window.preparing.aborted') is False
    assert '/files/' in download.get_attribute('href')
    check_download()
    assert page.evaluate('window.preparing.aborted') is True
    retry = page.get_by_role('button', name='重新准备系统分享')
    expect(retry).to_be_visible()
    page.evaluate("""() => {
      const original = window.fetch
      window.fetch = (url, init) => {
        if (!String(url).includes('/files/')) return original(url, init)
        window.fetch = original
        window.partial = true
        return Promise.resolve(new Response(new Uint8Array(10), {status: 206, headers: {'Content-Type':'video/mp4'}}))
      }
    }""")
    retry.click()
    expect(retry).to_be_visible()
    assert page.evaluate('window.partial') and '/files/' in download.get_attribute('href')
    retry.click()
    share.click()
    expect(page.get_by_role('status').filter(has_text='已交给系统')).to_be_visible()
    expect(player).to_have_js_property('videoWidth', 320)
    assert download.get_attribute('href').startswith('blob:')
    assert bytes(page.evaluate('window.shared')) == shared
    page.close()


with sync_playwright() as pw:
    engine = os.environ.get('ENGINE', 'chromium')
    if engine == 'webkit':
        browser = pw.webkit.launch()
        agent = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile Safari/604.1'
    else:
        browser = pw.chromium.launch(executable_path=os.environ.get('CHROME_BIN', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
        agent = 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/136.0 Mobile Safari/537.36'
    try:
        check(browser, agent)
        print('PASS', engine, 'one video transfer, playable preview, identical share/download, early cancellation')
    finally:
        browser.close()
