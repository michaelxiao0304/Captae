const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const { createRequire } = require('node:module')
const { createPage, tap, tick } = require('./harness.cjs')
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

test('未提供基础信息接口时界面仍可显示中文', () => {
  assert.equal(runModule('../lib/i18n').t('多媒体助手'), '多媒体助手')
})

function submission() {
  const requests = []
  let modal
  const { page } = createPage({
    async request(method, path, data) {
      if (method === 'GET') return { jobs: [ready] }
      requests.push(data)
      if (!data.overseasConsent) throw new Error('overseas_confirmation_required')
      return ready
    },
  }, { showModal(opts) { modal = opts } })
  page.data.authenticated = true
  page.input({ detail: { value: '这里是私人文案 ' + url + '。复制后打开' } })
  return { page, requests, getModal: () => modal }
}

test('只提交分享链接，确认境外处理前不自动重发，取消不会创建任务', async () => {
  const { page, requests, getModal } = submission()
  const pending = page.submit()
  await tick()
  assert.equal(requests.length, 1)
  assert.equal(requests[0].text, url)
  assert.match(getModal().content, /新加坡/)
  await page.submit()
  getModal().success({ confirm: false })
  await pending
  assert.equal(requests.length, 1)
  assert.equal(page.data.busy, false)
  assert.equal(page.data.current, null)
  assert.equal(page.data.error, '')
})

test('确认仅限当前链接，切后台或更换输入后不沿用此前确认', async () => {
  for (const action of ['confirm', 'edit', 'hide', 'return']) {
    const { page, requests, getModal } = submission()
    const pending = page.submit()
    await tick()
    if (action === 'edit') page.clearInput()
    if (action === 'hide' || action === 'return') page.onHide()
    if (action === 'return') await page.onShow()
    getModal().success({ confirm: true })
    await pending
    assert.equal(requests.length, action === 'confirm' ? 2 : 1)
    if (action === 'confirm') {
      assert.equal(requests[1].overseasConsent, true)
      assert.equal(requests[0].requestId, requests[1].requestId)
      assert.equal(requests[0].text, requests[1].text)
      assert.equal(page.data.current.id, 'one')
    }
  }
})

test('支付未配置时阻止提交，切回免费模式后恢复，空链接不发请求', async () => {
  const requests = []
  let enabled = true
  const { page } = createPage({ async request(method, path, data) {
    if (method === 'GET') return { jobs: [], billing: { enabled, paymentReady: false } }
    requests.push(data)
    return { id: 'local', state: 'probing' }
  } })
  await page.refresh()
  page.input({ detail: { value: 'https://b23.tv/abc' } })
  await page.submit()
  assert.equal(requests.length, 0)
  assert.equal(page.data.paymentBlocked, true)
  enabled = false
  await page.refresh()
  await page.submit()
  assert.equal(requests.length, 1)
  assert.equal(requests[0].overseasConsent, undefined)
  page.input({ detail: { value: '内容中没有链接' } })
  await page.submit()
  assert.equal(requests.length, 1)
  assert.match(page.data.error, /链接/)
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
  assert.ok(page.data.saved)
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
  assert.ok(page.data.saved)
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
