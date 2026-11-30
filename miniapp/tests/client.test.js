const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createClient } = require('../lib/client')

test('真机会在微信登录前检查 HTTPS 服务地址', async () => {
  for (const base of ['', 'http://api.example.test']) {
    await assert.rejects(createClient({}, base, false).request('GET', '/jobs'), /missing_server/)
  }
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
    assert.ok(markup.includes('bindtap='))
    for (const [, key] of source.matchAll(/\bt\('([^']+)'\)/g)) assert.ok(en[key], key)
  }
})
