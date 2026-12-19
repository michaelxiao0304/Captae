const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createClient } = require('../lib/client')

test('默认配置通过同一 HTTPS 域名登录、查询任务和下载预览与文件', async () => {
  const { apiBase } = require('../config')
  assert.equal(require('../project.config.json').setting.urlCheck, true)
  const urls = []
  const wx = {
    getDeviceInfo: () => ({ platform: 'ios' }),
    login: ({ success }) => success({ code: 'wx-code' }),
    request({ url, success }) {
      urls.push(url)
      success({ statusCode: 200, data: url.endsWith('/session') ? { token: 'token' } : { jobs: [] } })
    },
    downloadFile({ url, success }) {
      urls.push(url)
      success({ statusCode: 200, tempFilePath: 'temp' })
    },
    saveImageToPhotosAlbum: ({ success }) => success({}),
  }
  const client = createClient(wx, apiBase, false)
  await client.request('GET', '/jobs')
  await client.preview('post', 1)
  await client.save('post', 0, 'image')
  assert.deepEqual(urls, [
    'https://techsync.cn/v1/session', 'https://techsync.cn/v1/jobs',
    'https://techsync.cn/v1/jobs/post/previews/1', 'https://techsync.cn/v1/jobs/post/files/0',
  ])
})

test('真机会在微信登录前检查 HTTPS 服务地址', async () => {
  for (const base of ['', 'http://api.example.test']) {
    await assert.rejects(createClient({}, base, false).request('GET', '/jobs'), /missing_server/)
  }
})

test('手机不会将临时 IP 入口当成可用的正式服务地址', async () => {
  const wx = { getDeviceInfo: () => ({ platform: 'ios' }), login: () => assert.fail('must validate before wx.login') }
  await assert.rejects(createClient(wx, 'https://101.132.60.65', false).request('GET', '/jobs'),
    error => error.message === 'device_server_required' && error.retryable === false)
})

test('保留开发者工具 IP 调试和手机 HTTPS 域名请求', async () => {
  for (const [platform, base] of [['devtools', 'https://101.132.60.65'], ['ios', 'https://test.example']]) {
    const wx = {
      getDeviceInfo: () => ({ platform }),
      login: ({ success }) => success({ code: 'wx-code' }),
      request: ({ url, success }) => success({ statusCode: 200,
        data: url.endsWith('/session') ? { token: 'token' } : { jobs: [] } }),
    }
    assert.deepEqual(await createClient(wx, base, false).request('GET', '/jobs'), { jobs: [] })
  }
})

test('微信原生失败保留原因，并区分域名、证书、超时与登录错误', async () => {
  for (const [native, expected, retryable] of [
    ['request:fail url not in domain list', 'domain_not_allowed', false],
    ['request:fail NSURLErrorDomain Code=-1009 Internet connection is not allowed.', 'network', true],
    ['request:fail ssl hand shake error', 'tls_error', false],
    ['request:fail -1202 The certificate for this server is invalid.', 'tls_error', false],
    ['request:fail timeout', 'timeout', true],
    ['request:fail internet disconnected', 'network', true],
  ]) {
    const wx = {
      login: ({ success }) => success({ code: 'wx-code' }),
      request: ({ fail }) => fail({ errMsg: native }),
    }
    await assert.rejects(createClient(wx, 'https://test.example', false).request('GET', '/jobs'),
      error => error instanceof Error && error.message === expected && error.errMsg === native && error.retryable === retryable)
  }
  await assert.rejects(createClient({ login: ({ fail }) => fail({ errMsg: 'login:fail unknown' }) },
    'https://test.example', false).request('GET', '/jobs'), /login_failed/)
})

test('服务入口返回 HTML 拦截页时不伪装成微信登录失败', async () => {
  const wx = {
    login: ({ success }) => success({ code: 'wx-code' }),
    request: ({ success }) => success({ statusCode: 403, data: '<html>Non-compliance ICP Filing</html>' }),
  }
  await assert.rejects(createClient(wx, 'https://test.example', false).request('GET', '/jobs'),
    error => error.message === 'invalid_response' && error.retryable === false)
})

test('文件下载证书失败与相册权限拒绝保留不同原因', async () => {
  let downloadFails = true
  const wx = {
    login: ({ success }) => success({ code: 'wx-code' }),
    request: ({ success }) => success({ statusCode: 200, data: { token: 'token' } }),
    downloadFile: ({ success, fail }) => downloadFails
      ? fail({ errMsg: 'downloadFile:fail ssl handshake failed' })
      : success({ statusCode: 200, tempFilePath: 'photo' }),
    saveImageToPhotosAlbum: ({ fail }) => fail({ errMsg: 'saveImageToPhotosAlbum:fail auth deny' }),
  }
  const client = createClient(wx, 'https://test.example', false)
  await assert.rejects(client.save('job', 0, 'image'), /tls_error/)
  downloadFails = false
  await assert.rejects(client.save('job', 0, 'image'), error => /auth deny/.test(error.errMsg))
})

test('登录过期后重登，下载照片和视频分别交给相册', async () => {
  let logins = 0
  const saved = []
  const wx = {
    login: ({ success }) => success({ code: 'wx-code' }),
    request: ({ url, success, header }) => {
      if (url.endsWith('/session')) return success({ statusCode: 200, data: { token: 'token' + ++logins } })
      success({ statusCode: header.Authorization === 'Bearer token1' ? 401 : 200, data: { jobs: [] } })
    },
    downloadFile: ({ url, header, success }) => {
      assert.equal(header.Authorization, 'Bearer token2')
      success({ statusCode: 200, tempFilePath: url.endsWith('/0') ? 'thumb' : 'movie' })
    },
    saveImageToPhotosAlbum: ({ filePath, success }) => { saved.push(filePath); success({}) },
    saveVideoToPhotosAlbum: ({ filePath, success }) => { saved.push(filePath); success({}) },
  }
  const api = createClient(wx, 'https://test.example', false)
  assert.deepEqual(await api.request('GET', '/jobs'), { jobs: [] })
  await api.save('job', 0, 'image')
  await api.save('job', 1, 'video')
  assert.deepEqual(saved, ['thumb', 'movie'])
  assert.equal(logins, 2)
})

test('页面用到的每条中文都有英文词条，原生页面文件齐全', () => {
  const fs = require('node:fs')
  const path = require('node:path')
  const root = path.join(__dirname, '..')
  const en = require('../lib/en')
  const app = JSON.parse(fs.readFileSync(path.join(root, 'app.json')))
  for (const page of app.pages) {
    const source = fs.readFileSync(path.join(root, page + '.js'), 'utf8')
    const markup = fs.readFileSync(path.join(root, page + '.wxml'), 'utf8')
    if (page === 'pages/download/index') assert.ok(markup.includes('bindtap='))
    else assert.ok(markup.includes('user-select="true"'))
    for (const [, key] of source.matchAll(/\bt\('([^']+)'\)/g)) assert.ok(en[key], key)
  }
})

test('支付价格和参数来自服务端，前端支付成功仍须服务器确认', async () => {
  let confirmed = false, calls = []
  const wx = {
    login: ({ success }) => success({ code: 'wx-code' }),
    request: ({ url, data, success }) => {
      calls.push(url.split('/').pop())
      if (url.endsWith('/session')) return success({ statusCode: 200, data: { token: 'token' } })
      if (url.endsWith('/payment')) {
        assert.deepEqual(data, {})
        return success({ statusCode: 200, data: { payment: { timeStamp: '123', nonceStr: 'nonce', package: 'prepay_id=wx', signType: 'RSA', paySign: 'signature' } } })
      }
      success({ statusCode: 200, data: { paid: confirmed } })
    },
    requestPayment: options => { assert.equal(options.package, 'prepay_id=wx'); options.success({}) },
  }
  const client = createClient(wx, 'https://test.example', false)
  await assert.rejects(client.pay('job'), /payment_pending/)
  confirmed = true
  await client.pay('job')
  assert.deepEqual(calls.slice(-2), ['payment', 'payment-status'])
})

test('取消支付仍核对服务端结果；未付款保持锁定', async () => {
  const wx = {
    login: ({ success }) => success({ code: 'wx-code' }),
    request: ({ url, success }) => success({ statusCode: 200, data: url.endsWith('/session') ? { token: 'token' }
      : url.endsWith('/payment') ? { payment: {} } : { paid: false } }),
    requestPayment: ({ fail }) => fail({ errMsg: 'requestPayment:fail cancel' }),
  }
  await assert.rejects(createClient(wx, 'https://test.example', false).pay('job'), /payment_cancelled/)
})

test('缩略图使用带鉴权的独立通道，过期重登，临时文件不包含登录信息', async () => {
  let count = 0
  const api = createClient({
    login: ({ success }) => success({ code: 'wx-code' }),
    request: ({ success }) => success({ statusCode: 200, data: { token: 'bearer' + ++count } }),
    downloadFile({ url, header, success }) {
      assert.equal(url, 'https://test.example/v1/jobs/mixed/previews/0')
      assert.equal(header.Authorization, 'Bearer bearer' + count)
      success(count === 1 ? { statusCode: 401 } : { statusCode: 200, tempFilePath: 'tmp://frame.jpg' })
    },
  }, 'https://test.example/', false)
  assert.equal(await api.preview('mixed', 0), 'tmp://frame.jpg')
  assert.equal(count, 2)
})
