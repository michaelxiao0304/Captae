const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createPage, tap } = require('./harness.cjs')
const { createClient } = require('../lib/client')

const paste = (page, value) => page.input({ detail: { value } })

test('粘贴分享文案直接只显示首个网址，保留原始参数，点击解析才发送', async () => {
  const posts = []
  const { page } = createPage({ async request(method, path, body) {
    if (method === 'GET') return { jobs: [] }
    posts.push(body)
    return { id: 'new', state: 'probing' }
  } })
  await page.onShow()
  const link = 'https://www.instagram.com/p/DftMZimlcza/?img_index=2&bqrl=MWdpY2J3Y3JrM3VoOQ=='
  paste(page, '私人文案\n（' + link + '），第二条 https://b23.tv/other')
  assert.equal(page.data.text, link)
  assert.equal(page.data.overseas, true)
  assert.equal(posts.length, 0)
  await page.submit()
  assert.equal(posts.length, 1)
  assert.equal(posts[0].text, link)
  assert.equal(posts[0].overseasConsent, true)
  assert.doesNotMatch(JSON.stringify(posts), /私人|other/)
  page.clearInput()
  for (const url of ['https://v.douyin.com/GBfLgtb13z0/', 'https://xhslink.cn/o/6viyRBxisPX',
    'https://www.xiaohongshu.com/explore/123?xsec_token=abc%2Bdef%3D&xsec_source=pc_share']) {
    paste(page, '复制打开【作品】' + url + '。复制链接')
    assert.equal(page.data.text, url)
    assert.equal(page.data.overseas, false)
  }
  assert.equal(posts.length, 1)
})

test('手动输入保留编辑中的句点、问号，失焦清理标点，清空后不恢复旧网址', () => {
  const { page } = createPage()
  const link = 'https://x.com/user/status/123?a=123&s=46'
  for (const c of link) paste(page, page.data.text + c)
  assert.equal(page.data.text, link)
  paste(page, link + '.')
  page.blur()
  assert.equal(page.data.text, link)
  page.clearInput()
  page.blur({ detail: { value: link } })
  assert.equal(page.data.text, '')
  assert.equal(page.data.overseas, false)
  paste(page, 'https://www.instagram.com/p/DftMZimlcza/?img_index=2&bqrl=MWdpY2J3Y3JrM3VoOQ==')
  paste(page, 'https://b23.tv/xyz 复制打开')
  assert.equal(page.data.text, 'https://b23.tv/xyz')
  assert.equal(page.data.overseas, false)
})

test('结果和历史按平台与素材数量显示，不回显任意帖子标题或分集标题', async () => {
  const job = { id: 'a', state: 'select', title: '外部作品标题', entries: [
    { kind: 'image', n: 1 }, { kind: 'image', n: 2 }, { kind: 'video', n: 3, title: '外部分集标题' },
  ] }
  const { page } = createPage({ async request(method) {
    if (method === 'POST') return { id: 'a', state: 'probing' }
    return { jobs: [job, { ...job, id: 'b', title: '未识别的标题' }] }
  } })
  page.data.authenticated = true
  assert.equal(page.data.l.link, '作品链接')
  assert.equal(page.data.l.resolve, '解析作品')
  assert.equal(page.data.l.jobs, '我的下载记录')
  paste(page, 'https://www.threads.com/share/abc')
  await page.submit()
  page.clearInput()
  await page.refresh()
  assert.equal(page.data.current.title, 'Threads · 2 张图片 · 1 个视频')
  assert.equal(page.data.jobs[0].title, page.data.current.title)
  assert.equal(page.data.jobs[1].title, '2 张图片 · 1 个视频')
  assert.doesNotMatch(JSON.stringify(page.data), /外部作品标题|外部分集标题|未识别的标题/)
  assert.equal(page.data.entries[2].label, '视频 3')
  await page.tapEntry(tap(2))
  assert.equal(page.data.selectedCount, 1)
})

const exampleUrl = 'https://techsync.cn/captae/logo.png'

function exampleFixture(failOnce = false) {
  const calls = []
  const real = { id: 'real', state: 'select', entries: [{ n: 1, kind: 'image' }] }
  const client = createClient({
    login({ success }) { success({ code: 'code' }) },
    request({ url, method, success }) {
      if (url.endsWith('/session')) return success({ statusCode: 200, data: { token: 'user' } })
      calls.push(method)
      success({ statusCode: 200, data: method === 'GET' ? { jobs: [real] } : real })
    },
    downloadFile({ url, header, success }) {
      assert.equal(url, exampleUrl)
      assert.equal(header?.Authorization, undefined)
      calls.push('download')
      if (failOnce) { failOnce = false; return success({ statusCode: 404, tempFilePath: 'wxfile://error.html' }) }
      success({ statusCode: 200, tempFilePath: 'wxfile://sample.png' })
    },
    saveImageToPhotosAlbum({ filePath, success }) {
      calls.push('album')
      assert.equal(filePath, 'wxfile://sample.png')
      success()
    },
  }, 'https://techsync.cn')
  const native = { authorize({ scope, success }) {
    assert.equal(scope, 'scope.writePhotosAlbum')
    calls.push('authorize')
    success()
  } }
  return { ...createPage(client, native), calls }
}

test('体验示例需登录，仅在选择后才下载自有图片并写相册，个人记录和原选择不变', async () => {
  const { page, modals, calls } = exampleFixture()
  await page.tryExample()
  assert.equal(page.data.text, '')
  await page.onShow()
  await page.tapEntry(tap(0))
  await page.tryExample()
  assert.equal(page.data.text, exampleUrl)
  assert.match(page.data.current.title, /存图咪.*示例/)
  assert.equal(page.data.entries[0].src, '/logo.png')
  assert.equal(page.data.selectedCount, 0)
  assert.equal(page.data.overseas, false)
  await page.prepare()
  assert.deepEqual(calls, ['GET'])
  await page.tapEntry(tap(0))
  page.onHide()
  await page.onShow()
  assert.equal(page.data.selectedCount, 1)
  assert.deepEqual(page.data.jobs.map(j => j.id), ['real'])
  await Promise.all([page.prepare(), page.prepare()])
  assert.deepEqual(calls, ['GET', 'GET', 'authorize', 'download', 'album'])
  assert.equal(page.data.entries[0].saved, true)
  assert.equal(page.data.selectedCount, 0)
  assert.equal(modals.length, 1)
  assert.match(modals[0].content, /成功保存 1 张/)
  page.clearInput()
  assert.equal(page.data.text, '')
  assert.equal(page.data.focus, false)
  assert.equal(page.data.current.id, 'real')
  assert.equal(page.data.selectedCount, 1)
})

test('点击已有记录离开示例，重新体验时不串用已保存状态', async () => {
  const { page, calls } = exampleFixture()
  await page.onShow()
  await page.tryExample()
  await page.tapEntry(tap(0))
  await page.prepare()
  page.selectJob({ currentTarget: { dataset: { id: 'real' } } })
  assert.equal(page.data.text, '')
  assert.equal(page.data.current.id, 'real')
  await page.tryExample()
  assert.equal(page.data.current.example, true)
  assert.equal(page.data.entries[0].saved, false)
  assert.equal(page.data.entries[0].selected, false)
  assert.equal(calls.filter(c => c === 'album').length, 1)
})

test('体验示例不会覆盖正在编辑的链接、未完成的解析或下载，也不接管其他网址', async () => {
  const { page, calls } = exampleFixture()
  await page.onShow()
  const url = 'https://v.douyin.com/GBfLgtb13z0/'
  paste(page, url)
  await page.tryExample()
  assert.equal(page.data.text, url)
  page.clearInput()
  for (const key of ['busy', 'reading', 'downloading', 'qualityOpen', 'saving']) {
    page.data[key] = true
    await page.tryExample()
    assert.equal(page.data.current.id, 'real')
    page.data[key] = false
  }
  paste(page, exampleUrl)
  await page.submit()
  assert.match(page.data.current.title, /示例/)
  paste(page, exampleUrl + '?redirect=https://example.org')
  await page.submit()
  assert.equal(calls.filter(method => method === 'POST').length, 1)
  assert.equal(page.data.current.id, 'real')
})

test('各平台域名与别名显示固定名称，境外确认只对对应域名生效', async () => {
  const all = [
    ['B 站', false, 'bilibili.com', 'm.bilibili.com', 'b23.tv'],
    ['小红书', false, 'xiaohongshu.com', 'rednote.com', 'xhslink.cn', 'xhslink.com'],
    ['微博', false, 'weibo.com', 'weibo.cn', 'm.weibo.cn', 'm.weibo.com'],
    ['抖音', false, 'douyin.com', 'v.douyin.com', 'iesdouyin.com'],
    ['X', true, 'x.com', 'twitter.com'],
    ['Instagram', true, 'www.instagram.com'],
    ['Threads', true, 'threads.com', 'threads.net'],
    ['TikTok', true, 'tiktok.com', 'vt.tiktok.com', 'vm.tiktok.com'],
  ]
  for (const [name, overseas, ...sites] of all) {
    for (const host of sites) {
      const job = { id: host, state: 'select', entries: [{ n: 0, kind: 'video' }] }
      const { page } = createPage({ async request(method) {
        return method === 'GET' ? { jobs: [job] } : job
      } })
      page.data.authenticated = true
      paste(page, '作品链接 https://' + host + '/abc 。')
      assert.equal(page.data.overseas, overseas, host)
      await page.submit()
      assert.equal(page.data.current.title, name + ' · 1 个视频', host)
    }
  }
})

test('示例图片下载失败不计成功，点击卡片只重试该张，退出后仍能解析真实作品', async () => {
  const { page, modals, calls } = exampleFixture(true)
  await page.onShow()
  await page.tryExample()
  await page.tapEntry(tap(0))
  await page.prepare()
  assert.equal(calls.includes('album'), false)
  assert.match(page.data.error, /服务入口返回异常/)
  assert.match(modals[0].content, /成功保存 0 张/)
  assert.equal(page.data.entries[0].saved, false)
  await page.tapEntry(tap(0))
  assert.equal(page.data.entries[0].saved, true)
  assert.equal(calls.filter(c => c === 'album').length, 1)
  page.clearInput()
  paste(page, 'https://v.douyin.com/GBfLgtb13z0/')
  await page.submit()
  assert.equal(page.data.current.title, '抖音 · 1 张图片')
  assert.equal(page.data.entries[0].saved, false)
})
