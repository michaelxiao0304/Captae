const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { createRequire } = require('node:module')
const { createPage, tap } = require('./harness.cjs')
const { createClient } = require('../lib/client')

const url = 'https://www.instagram.com/p/abc/?img_index=2'
const ready = { id: 'one', state: 'ready', files: [{ entry: 1, kind: 'image' }], entries: [{ n: 1, kind: 'image' }] }

function runModule(path, globals) {
  const filename = require.resolve(path)
  const context = { wx: {}, module: {}, require: createRequire(filename), ...globals }
  vm.runInNewContext(fs.readFileSync(filename, 'utf8'), context, { filename })
  return context.module.exports
}

test('正式包在没有设备详情接口的微信中也能启动并走 HTTPS 登录', async () => {
  let app
  const wx = {
    login({ success }) { success({ code: 'wechat-code' }) },
    request({ url, data, header, success }) {
      if (url === 'https://techsync.cn/v1/jobs') {
        assert.equal(header.Authorization, 'Bearer session')
        return success({ statusCode: 200, data: { jobs: [] } })
      }
      assert.equal(url, 'https://techsync.cn/v1/session')
      assert.equal(data.code, 'wechat-code')
      success({ statusCode: 200, data: { token: 'session' } })
    },
  }
  runModule('../app', { wx, App(value) { app = value } })
  app.onLaunch()
  assert.deepEqual((await app.api.request('GET', '/jobs')).jobs, [])
})

test('冷启动只清理上次强制退出遗留的分段视频', () => {
  let app
  const removed = []
  const wx = {
    env: { USER_DATA_PATH: 'wxfile://usr' },
    getFileSystemManager: () => ({
      readdir({ dirPath, success }) {
        assert.equal(dirPath, wx.env.USER_DATA_PATH)
        success({ files: ['captae-100-1.mp4', 'movie.mp4', 'captae-100-2.jpg', 'captae-x-3.mp4', '../captae-1-1.mp4'] })
      },
      unlink({ filePath, success }) { removed.push(filePath); success() },
    }),
  }
  runModule('../app', { wx, App(value) { app = value } })
  app.onLaunch()
  assert.deepEqual(removed, ['wxfile://usr/captae-100-1.mp4'])
})

test('存图咪默认导航、首页标题和本地头像一致，未提供基础信息时仍能显示', () => {
  const name = '存图咪'
  assert.equal(runModule('../lib/i18n').t(name), name)
  assert.equal(require('../app.json').window.navigationBarTitleText, name)
  let title
  const { page } = createPage({}, { setNavigationBarTitle(options) { title = options.title } })
  assert.equal(title, name)
  assert.equal(page.data.l.title, name)
  const home = fs.readFileSync(require.resolve('../pages/download/index.wxml'), 'utf8')
  assert.match(home, /<image[^>]+src="\/logo\.png"/)
  const icon = fs.readFileSync(require.resolve('../logo.png'))
  assert.deepEqual([icon.readUInt32BE(16), icon.readUInt32BE(20)], [144, 144])
})

test('小程序目录内待打包的图片和音频合计不超过 200 KiB', () => {
  const root = path.resolve(__dirname, '..')
  const { ignore } = require('../project.config.json').packOptions
  const assets = []
  let bytes = 0
  for (const file of fs.readdirSync(root, { recursive: true })) {
    if (!/\.(png|jpe?g|gif|webp|svg|bmp|ico|avif|mp3|wav|aac|m4a|ogg|flac)$/i.test(file)) continue
    const name = file.split(path.sep).join('/')
    if (ignore.some(({ type, value }) => type === 'folder' ? name.startsWith(value + '/') : name === value)) continue
    const size = fs.statSync(path.join(root, file)).size
    bytes += size
    assets.push(name + ' (' + size + ' B)')
  }
  assert.ok(bytes <= 200 * 1024, '请将设计原图移出 miniapp，当前共 ' + bytes + ' B\n' + assets.join('\n'))
})

function coldStart(failAt, times) {
  const attempts = []
  let logins = 0
  const client = createClient({
    login({ success }) { success({ code: 'code-' + ++logins }) },
    request({ url, data, success, fail }) {
      const session = url.endsWith('/session')
      attempts.push(session ? data.code : 'jobs')
      if (url.endsWith(failAt) && times-- > 0) return fail({ errMsg: 'request:fail url not in domain list' })
      success({ statusCode: 200, data: session ? { token: 'test' } : { jobs: [] } })
    },
  }, 'https://techsync.cn', false)
  return { ...createPage(client), attempts }
}

test('冷启动首次域名校验失败后自动恢复，登录重取凭据，任务列表复用已有登录', async () => {
  for (const step of ['/session', '/jobs']) {
    const { page, attempts, runTimer, scheduled } = coldStart(step, 1)
    await page.onShow()
    assert.equal(page.data.syncError, '')
    assert.equal(page.data.authenticated, false)
    assert.equal(scheduled.length, 1)
    await runTimer()
    assert.ok(page.data.authenticated)
    assert.deepEqual(attempts, step === '/session' ? ['code-1', 'code-2', 'jobs'] : ['code-1', 'jobs', 'jobs'])
    assert.equal(scheduled.length, 1)
  }
})

test('持续校验失败时只重试两次，保留手动重试，进入后台取消重试', async () => {
  const { page, attempts, runTimer, scheduled } = coldStart('/session', 3)
  await page.onShow()
  await runTimer()
  await runTimer()
  await runTimer()
  assert.equal(attempts.length, 3)
  assert.equal(scheduled.length, 2)
  assert.match(page.data.syncError, /校验|访问/)
  assert.doesNotMatch(page.data.syncError, /未登记|尚未/)
  await page.retry()
  assert.ok(page.data.authenticated)
  const hidden = coldStart('/jobs', 1)
  await hidden.page.onShow()
  hidden.page.onHide()
  await hidden.runTimer()
  assert.equal(hidden.attempts.length, 2)
  await hidden.page.onShow()
  assert.ok(hidden.page.data.authenticated)
})

test('境外分享保留确认按钮，点一次只发一次，不弹窗，不发送周围的文字', async () => {
  for (const link of [url, 'https://www.threads.com/share/ABC', 'https://threads.net/t/a',
    'https://x.com/abc/status/1', 'https://twitter.com/abc/status/2', 'https://vt.tiktok.com/abc/']) {
    const requests = []
    const { page } = createPage({ async request(method, path, data) {
      if (method === 'GET') return { jobs: [ready] }
      requests.push(data)
      if (!data.overseasConsent) throw new Error('overseas_confirmation_required')
      return ready
    } }, { showModal() { assert.fail('unexpected modal') } })
    page.data.authenticated = true
    page.input({ detail: { value: '这里是私人文案 ' + link + '。复制后打开' } })
    assert.equal(page.data.overseas, true)
    assert.equal(page.data.l.agree, '同意并解析作品')
    assert.equal(requests.length, 0)
    await Promise.all([page.submit(), page.submit()])
    assert.equal(requests.length, 1)
    assert.equal(requests[0].text, link)
    assert.equal(requests[0].overseasConsent, true)
    assert.equal(page.data.current.id, 'one')
    page.clearInput()
    assert.equal(page.data.overseas, false)
  }
})

test('境内链接、伪装域名、清空和切后台不会得到境外确认', async () => {
  const requests = []
  const { page } = createPage({ async request(method, path, data) {
    if (method === 'GET') return { jobs: [] }
    requests.push(data)
    return ready
  } })
  page.data.authenticated = true
  for (const link of ['https://xhslink.cn/o/a', 'https://x.com.evil.example/', 'https://www.x.com@evil.example/',
    'https://b23.tv/abc?to=https://instagram.com/']) {
    page.input({ detail: { value: url } })
    page.input({ detail: { value: link } })
    assert.equal(page.data.overseas, false)
    await page.submit()
    assert.equal(requests.at(-1).overseasConsent, undefined)
  }
  page.input({ detail: { value: url } })
  page.onHide()
  await page.submit()
  assert.equal(requests.length, 4)
})

test('服务端要求确认新站点时只更新按钮，不自动授权重发', async () => {
  const requests = []
  const { page } = createPage({ async request(method, path, data) {
    if (method === 'GET') return { jobs: [ready] }
    requests.push(data)
    if (!data.overseasConsent) throw new Error('overseas_confirmation_required')
    return ready
  } })
  page.data.authenticated = true
  page.input({ detail: { value: 'https://new.example/p/one' } })
  await page.submit()
  assert.equal(requests.length, 1)
  assert.equal(requests[0].overseasConsent, undefined)
  assert.ok(page.data.overseas)
  await page.submit()
  assert.equal(requests[1].overseasConsent, true)
  assert.equal(requests[0].requestId, requests[1].requestId)
})

test('迟到的境外路由校验不改变新粘贴的境内链接', async () => {
  let reject
  const { page } = createPage({ request() { return new Promise((_, fail) => { reject = fail }) } })
  page.data.authenticated = true
  page.input({ detail: { value: 'https://new.example/post' } })
  const submitted = page.submit()
  page.input({ detail: { value: 'https://v.douyin.com/abc/' } })
  reject(new Error('overseas_confirmation_required'))
  await submitted
  assert.equal(page.data.overseas, false)
  assert.equal(page.data.error, '')
})

test('下载首页保留关于入口，不展示平台列表、源码和仓库链接', () => {
  const home = fs.readFileSync(require.resolve('../pages/download/index.wxml'), 'utf8')
  assert.doesNotMatch(home, /l\.platforms|支持 B 站/)
  assert.equal(createPage().page.data.l.platforms, undefined)
  assert.doesNotMatch(home, /github\.com|AGPL|l\.source/)
  assert.match(home, /pages\/about\/index/)
  assert.doesNotMatch(home, /l\.(loggedIn|free|transfer)|AWS|新加坡/)
  assert.match(home, /!authenticated && !syncError/)
  assert.match(home, /disabled="{{reading \|\| busy \|\| !authenticated \|\| !!saving}}" bindtap="submit"/)
  assert.ok(require('../app.json').pages.includes('pages/about/index'))
})

function openAbout(getAccountInfoSync) {
  let page, title
  const wx = { getAccountInfoSync, setNavigationBarTitle(options) { title = options.title } }
  const load = createRequire(require.resolve('../pages/about/index'))
  runModule('../pages/about/index', {
    wx, Page(options) { page = options },
    require: name => name === '../../lib/i18n' ? runModule('../lib/i18n', { wx }) : load(name),
  })
  page.setData = patch => { page.data = { ...page.data, ...patch } }
  page.onLoad()
  assert.equal(title, '关于')
  return page.data.version
}

test('关于页正文只有版本号，正式版显示微信实际返回的版本', () => {
  const markup = fs.readFileSync(require.resolve('../pages/about/index.wxml'), 'utf8')
  assert.equal(markup.replace(/<[^>]+>/g, '').trim(), '{{version}}')
  assert.doesNotMatch(markup, /<image|<navigator|github\.com/)
  assert.equal(openAbout(() => ({ miniProgram: { envVersion: 'release', version: '3.0.1' } })), '3.0.1')
})

test('开发版、体验版及微信未能提供版本时显示随包版本号', () => {
  const { buildVersion } = require('../config')
  assert.match(buildVersion, /^\d+\.\d+\.\d+$/)
  for (const envVersion of ['develop', 'trial']) {
    assert.equal(openAbout(() => ({ miniProgram: { envVersion, version: '0.0.0' } })), buildVersion)
  }
  assert.equal(openAbout(() => ({ miniProgram: { envVersion: 'release', version: '' } })), buildVersion)
  assert.equal(openAbout(), buildVersion)
  assert.equal(openAbout(() => { throw new Error('unavailable') }), buildVersion)
})

test('发布包不包含支付入口、下单接口或收费文案', () => {
  const root = path.resolve(__dirname, '..')
  const blocked = /request(?:Virtual)?Payment|\/payment\b|payment_|checkPayment|charging|billing|支付|付款|收费|付费|购买|[¥￥]|\b(?:pay|paid|payment)\b/i
  for (const file of fs.readdirSync(root, { recursive: true })) {
    if (file.startsWith('tests' + path.sep) || !/\.(?:js|json|wxml|wxs|wxss)$/.test(file)) continue
    assert.doesNotMatch(fs.readFileSync(path.join(root, file), 'utf8'), blocked, file)
  }
  const { page } = createPage()
  assert.equal(page.pay, undefined)
  assert.equal(page.checkPayment, undefined)
})

test('网页开关与旧版服务配置不影响微信登录、免费读取与无效链接校验', async () => {
  for (const billing of [undefined, { enabled: false }, { enabled: true, paymentReady: false }, { enabled: true, paymentReady: true }]) {
    const requests = []
    const jobs = []
    const { page } = createPage({ async request(method, path, data) {
      assert.equal(path, '/jobs')
      if (method === 'GET') return { jobs, billing }
      requests.push(data)
      jobs.push({ id: 'local', state: 'select', entries: [{ n: 1, kind: 'image' }] })
      return jobs[0]
    } })
    page.input({ detail: { value: 'https://b23.tv/abc' } })
    await page.submit()
    assert.equal(requests.length, 0)
    await page.refresh()
    await page.submit()
    assert.equal(requests.length, 1)
    assert.deepEqual(Object.keys(requests[0]).sort(), ['requestId', 'text'])
    assert.equal(page.data.entries.length, 1)
    assert.equal(page.data.reading, false)
    page.input({ detail: { value: '内容中没有链接' } })
    await page.submit()
    assert.equal(requests.length, 1)
    assert.match(page.data.error, /链接/)
  }
})

test('隐私拒绝不会打开相册权限设置，重新同意后可保存', async () => {
  let allow = false, saves = 0
  const { page } = createPage({ async save() { saves++ } }, {
    requirePrivacyAuthorize({ success, fail }) {
      if (allow) success()
      else fail({ errMsg: 'requirePrivacyAuthorize:fail auth deny' })
    },
  })
  page.render([ready])
  await page.saveImages()
  assert.equal(saves, 0)
  assert.match(page.data.error, /隐私/)
  assert.equal(page.data.denied, false)
  allow = true
  await page.saveImages()
  assert.equal(saves, 1)
  assert.ok(page.data.entries[0].saved)
})

test('相册权限设置返回后提示用户重试，权限变更本身不自动写入', async () => {
  let saves = 0
  const { page } = createPage({ async save() {
    if (++saves === 1) throw Object.assign(new Error('save_failed'), { errMsg: 'saveImageToPhotosAlbum:fail auth deny' })
  } })
  page.render([ready])
  await page.tapEntry(tap(0))
  assert.ok(page.data.denied)
  page.settingsChanged({ detail: { authSetting: { 'scope.writePhotosAlbum': true } } })
  assert.equal(page.data.denied, false)
  assert.equal(saves, 1)
  await page.tapEntry(tap(0))
  assert.equal(saves, 2)
  assert.ok(page.data.entries[0].saved)
})

test('权限 API 不可用时有可执行的提示，不能直接尝试写相册', async () => {
  let saves = 0
  const { page } = createPage({ async save() { saves++ } }, {
    requirePrivacyAuthorize: undefined, openPrivacyContract: undefined,
  })
  page.render([ready])
  await page.saveImages()
  assert.equal(saves, 0)
  assert.match(page.data.error, /更新微信/)
  page.privacy()
  assert.match(page.data.error, /更新微信/)
})

test('区分文件过期、请求限流、超时和设备存储空间不足', async () => {
  const client = createClient({
    request({ success }) { success({ statusCode: 200, data: { token: 't' } }) },
    downloadFile({ url, success, fail }) {
      if (url.endsWith('/0')) success({ statusCode: 404 })
      else if (url.endsWith('/1')) success({ statusCode: 429 })
      else if (url.endsWith('/2')) fail({ errMsg: 'downloadFile:fail timeout' })
      else fail({ errMsg: 'downloadFile:fail no space left on device' })
    },
  }, 'http://localhost', true)
  for (const [i, code] of ['not_found', 'rate_limited', 'timeout', 'storage_full'].entries()) {
    await assert.rejects(client.save('job', i, 'image'), error => error.message === code)
  }
})
