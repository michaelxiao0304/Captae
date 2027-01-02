const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createPage, tap } = require('./harness.cjs')
const { createClient } = require('../lib/client')

// Exercise the page and the network client together. Model a phone which
// cannot import a temporary image with the extensionless /files/0 URL.
function album(overrides = {}, types = ['jpeg', 'png', 'gif', 'jpeg']) {
  const events = []
  const disk = new Set()
  const saved = []
  const wx = {
    env: { USER_DATA_PATH: 'wxfile://usr' },
    getFileSystemManager: () => ({
      unlink({ filePath, success }) { disk.delete(filePath); events.push('unlink'); success() },
    }),
    requirePrivacyAuthorize({ success }) { events.push('privacy'); success() },
    authorize({ scope, success }) { events.push(scope); success() },
    login({ success }) { success({ code: 'login' }) },
    request({ success }) { success({ statusCode: 200, data: { token: 'test-token' } }) },
    downloadFile({ header, url, filePath, success }) {
      assert.equal(header.Authorization, 'Bearer test-token')
      events.push(url.split('/').pop())
      if (!filePath) return success({ statusCode: 200, tempFilePath: 'wxfile://tmp/0' })
      assert.match(filePath, /^wxfile:\/\/usr\/[^/]+\.(jpg|png|gif)$/)
      assert.equal(disk.size, 0)
      disk.add(filePath)
      success({ statusCode: 200, filePath })
    },
    saveImageToPhotosAlbum({ filePath, success, fail }) {
      if (!disk.has(filePath)) return fail({ errMsg: 'saveImageToPhotosAlbum:fail invalid file type' })
      saved.push(filePath.split('.').pop())
      success()
    },
    ...overrides,
  }
  const { page, modals } = createPage(createClient(wx, 'https://techsync.cn', false), wx)
  page.render([{ id: 'photos', state: 'ready',
    entries: types.map((_, n) => ({ n, kind: 'image' })),
    files: types.map((type, entry) => ({ entry, kind: 'image', mime: 'image/' + type })).reverse(),
  }])
  return { page, events, disk, saved, modals }
}

test('四张图按回执使用正确的后缀，逐张落盘、写入、清理，只授权一次', async () => {
  const { page, events, disk, saved, modals } = album()
  await Promise.all([page.saveImages(), page.saveImages()])
  assert.deepEqual(saved, ['jpg', 'png', 'gif', 'jpg'])
  assert.deepEqual(events, ['privacy', 'scope.writePhotosAlbum', '3', 'unlink', '2', 'unlink', '1', 'unlink', '0', 'unlink'])
  assert.ok(page.data.entries.every(item => item.saved))
  assert.equal(page.data.imageCount, 0)
  assert.equal(disk.size, 0)
  await page.saveImages()
  assert.equal(saved.length, 4)
  assert.deepEqual(modals.map(m => m.content), ['本次待保存 4 张，成功保存 4 张。'])
})

test('相册授权被拒时不下载原图，保留四张待保存项', async () => {
  const { page, events, modals } = album({ authorize({ fail }) { fail({ errMsg: 'authorize:fail auth deny' }) } })
  await page.saveImages()
  assert.deepEqual(events, ['privacy'])
  assert.equal(page.data.denied, true)
  assert.equal(page.data.imageCount, 4)
  assert.equal(modals.length, 1)
  assert.match(modals[0].content, /^本次待保存 4 张，成功保存 0 张。.*相册权限/s)
})

test('微信未声明隐私能力时不会错误引导用户去更改相册权限', async () => {
  for (const detail of ['is not declared', 'need to be declared']) {
    const { page, events } = album({
      authorize({ fail }) { fail({ errMsg: 'authorize:fail the api ' + detail + ' in the privacy agreement' }) },
    })
    await page.saveImages()
    assert.deepEqual(events, ['privacy'])
    assert.match(page.data.error, /隐私声明/)
    assert.equal(page.data.denied, false)
    assert.equal(page.data.systemDenied, false)
  }
})

test('有文件扩展名但图片未能导入时保留原失败，低版本不调用新 API', async () => {
  const { page, disk } = album({
    canIUse: () => false,
    saveImageToPhotosAlbum({ fail }) { fail({ errMsg: 'saveImageToPhotosAlbum:fail invalid image' }) },
    saveMediaToPhotosAlbum: () => assert.fail('unsupported method'),
  }, ['jpeg'])
  await page.saveImages()
  assert.equal(page.data.imageCount, 1)
  assert.match(page.data.error, /文件/)
  assert.equal(disk.size, 0)
})

test('微信没有系统照片权限时提供手机设置入口，不重复调用写入', async () => {
  let opened = 0
  const { page, disk } = album({
    getAppAuthorizeSetting: () => ({ albumAuthorized: 'denied' }),
    saveImageToPhotosAlbum: ({ fail }) => fail({ errMsg: 'saveImageToPhotosAlbum:fail' }),
    saveMediaToPhotosAlbum: () => assert.fail('permission failure must stop'),
    openAppAuthorizeSetting() { opened++ },
  })
  await page.tapEntry(tap(0))
  assert.match(page.data.error, /手机设置/)
  assert.equal(page.data.denied, false)
  assert.ok(page.data.systemDenied)
  page.openSystemSettings()
  assert.equal(opened, 1)
  assert.equal(disk.size, 0)
})

test('单张旧写入接口失败时使用支持的媒体接口，原文件不重复下载', async () => {
  const sources = []
  const { page, events, disk } = album({
    saveImageToPhotosAlbum: ({ fail }) => fail({ errMsg: 'saveImageToPhotosAlbum:fail invalid file type' }),
    saveMediaToPhotosAlbum(options) { sources.push(...options.sources); options.success() },
  })
  await page.tapEntry(tap(0))
  assert.equal(sources.length, 1)
  assert.equal(sources[0].type, 'image')
  assert.match(sources[0].filePath, /\.jpg$/)
  assert.equal(events.filter(e => e === '3').length, 1)
  assert.ok(page.data.entries[0].saved)
  assert.equal(disk.size, 0)
})

test('批量中单张写入失败不阻塞后续项，再试只保存失败项，错误只带数值码', async () => {
  let writes = 0
  const { page, disk, modals } = album({
    saveImageToPhotosAlbum({ success, fail }) {
      if (++writes === 2) return fail({ errMsg: 'saveImageToPhotosAlbum:fail wxfile://private', errno: 1234 })
      success()
    },
  })
  await page.saveImages()
  assert.equal(page.data.imageCount, 1)
  assert.equal(page.data.entries[1].saved, false)
  assert.match(page.data.error, /1234/)
  assert.doesNotMatch(page.data.error, /private/)
  assert.match(modals[0].content, /^本次待保存 4 张，成功保存 3 张。/)
  assert.doesNotMatch(modals[0].content, /private/)
  assert.equal(disk.size, 0)
  await page.saveImages()
  assert.equal(writes, 5)
  assert.equal(modals.length, 2)
  assert.equal(modals[1].content, '本次待保存 1 张，成功保存 1 张。')
  assert.ok(page.data.entries.every(item => item.saved))
  assert.equal(page.data.error, '')
})

test('隐私声明、用户取消与相册拒绝都不重试原生保存或写入其他图片', async () => {
  for (const [detail, expected] of [['the api is not declared in the privacy agreement', /隐私/],
    ['cancel', /取消/], ['auth denied', /相册权限/], ['system deny', /手机设置/]]) {
    let calls = 0
    const { page, disk } = album({
      saveImageToPhotosAlbum({ fail }) { calls++; fail({ errMsg: 'saveImageToPhotosAlbum:fail ' + detail }) },
      saveMediaToPhotosAlbum: () => assert.fail('do not retry'),
    })
    await page.saveImages()
    assert.equal(calls, 1)
    assert.match(page.data.error, expected)
    assert.equal(page.data.imageCount, 4)
    assert.equal(disk.size, 0)
  }
})

test('下载失败清理指定路径，不把服务器错误当作已保存', async () => {
  const { page, events, saved } = album({
    downloadFile({ success, filePath }) { success({ statusCode: 410, filePath }) },
  })
  await page.saveImages()
  assert.match(page.data.error, /过期/)
  assert.ok(events.includes('unlink'))
  assert.equal(saved.length, 0)
  assert.equal(page.data.imageCount, 4)
})

test('隐私声明缺失保留微信 112 和失败步骤，不误判用户拒绝，配置修复后可续存', async () => {
  let declared = false
  const { page, events, saved } = album({
    authorize({ success, fail }) {
      if (declared) success()
      else fail({ errno: 112, errMsg: 'authorize:fail api scope is not declared in the privacy agreement' })
    },
  })
  await page.saveImages()
  assert.match(page.data.error, /相册（仅写入）/)
  assert.match(page.data.error, /112/)
  assert.match(page.data.error, /authorize/)
  assert.equal(page.data.denied, false)
  assert.deepEqual(events, ['privacy'])
  assert.equal(page.data.imageCount, 4)
  declared = true
  await page.saveImages()
  assert.equal(saved.length, 4)
})

test('微信仅返回 112 也识别为缺少声明，停止整批且不换接口重试', async () => {
  let calls = 0
  const { page } = album({
    saveImageToPhotosAlbum({ fail }) { calls++; fail({ errno: 112, errMsg: 'saveImageToPhotosAlbum:fail' }) },
    saveMediaToPhotosAlbum() { assert.fail('must not retry') },
  })
  await page.saveImages()
  assert.equal(calls, 1)
  assert.equal(page.data.imageCount, 4)
  assert.match(page.data.error, /相册（仅写入）/)
  assert.match(page.data.error, /112/)
})
