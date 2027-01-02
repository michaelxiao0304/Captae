const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createClient } = require('../lib/client')
const { createPage, tap, tick } = require('./harness.cjs')

const job = { id: 'movie', state: 'ready', entries: [{ n: 1, kind: 'video' }],
  files: [{ entry: 1, kind: 'video', mime: 'video/mp4' }] }
const interrupted = { errno: 600003, errMsg: 'request:fail interrupted' }

// Run the real page, authentication and album code against a byte-range server.
function phone(edit = () => {}, overrides = {}) {
  const requests = [], saves = [], screen = [], disk = new Map()
  const bytes = Buffer.alloc(3 * 1024 * 1024 + 9)
  for (let i = 0; i < bytes.length; i++) bytes[i] = i % 251
  let logins = 0
  const fs = {
    open({ filePath, flag, success }) {
      assert.equal(flag, 'w')
      disk.set(filePath, Buffer.alloc(0))
      success({ fd: filePath })
    },
    write({ fd, position, data, success }) {
      assert.equal(position, disk.get(fd).length)
      disk.set(fd, Buffer.concat([disk.get(fd), Buffer.from(data)]))
      success({ bytesWritten: data.byteLength })
    },
    close({ fd, success }) { assert.ok(disk.has(fd)); success() },
    stat({ path, success }) { success({ stats: { size: disk.get(path).length } }) },
    unlink({ filePath, success }) { disk.delete(filePath); success() },
  }
  const wx = {
    env: { USER_DATA_PATH: 'wxfile://usr' },
    getFileSystemManager: () => fs,
    setKeepScreenOn({ keepScreenOn }) { screen.push(keepScreenOn) },
    login({ success }) { success({ code: 'login' }) },
    request({ url, header, responseType, success, fail }) {
      if (url.endsWith('/session')) return success({ statusCode: 200, data: { token: 'token' + ++logins } })
      if (url.endsWith('/jobs')) return success({ statusCode: 200, data: { jobs: [job] } })
      assert.equal(url, 'https://techsync.cn/v1/jobs/movie/files/0')
      assert.equal(header.Authorization, 'Bearer token' + logins)
      assert.equal(responseType, 'arraybuffer')
      const [, a, b] = /^bytes=(\d+)-(\d+)$/.exec(header.Range)
      requests.push(Number(a))
      const end = Math.min(Number(b) + 1, bytes.length)
      const response = { statusCode: 206, data: bytes.buffer.slice(Number(a), end),
        header: { 'content-range': 'bytes ' + a + '-' + (end - 1) + '/' + bytes.length, 'content-type': 'video/mp4' } }
      if (!edit({ response, step: requests.length, success, fail, page })) success(response)
    },
    downloadFile({ fail }) { fail({ ...interrupted, errMsg: 'downloadFile:fail interrupted' }) },
    saveVideoToPhotosAlbum({ filePath, success }) {
      assert.match(filePath, /^wxfile:\/\/usr\/[^/]+\.mp4$/)
      saves.push(disk.get(filePath))
      success()
    },
    ...overrides,
  }
  const { page, modals } = createPage(createClient(wx, 'https://techsync.cn', false), wx)
  page.render([job])
  return { page, modals, requests, saves, screen, disk, bytes, fs }
}

test('视频传输中微信报 600003，回到前台仅重取中断段，完整写入一次并释放常亮', async () => {
  const p = phone(({ step, page, fail }) => {
    if (step !== 2) return
    page.onHide()
    fail(interrupted)
    return true
  })
  const pending = p.page.tapEntry(tap(0))
  await tick()
  assert.equal(p.requests.length, 2, p.page.data.error)
  assert.match(p.page.data.saving, /\d+%/)
  assert.ok(p.requests[1] > 0)
  assert.equal(p.screen.at(-1), false)
  assert.equal(p.saves.length, 0)
  assert.equal(p.modals.length, 0)
  await p.page.onShow()
  await pending
  assert.equal(p.requests[2], p.requests[1])
  assert.equal(p.saves.length, 1, p.page.data.error)
  assert.ok(p.bytes.equals(p.saves[0]))
  assert.equal(p.disk.size, 0)
  assert.equal(p.page.data.error, '')
  assert.equal(p.page.data.entries[0].saved, true)
  assert.deepEqual(p.modals.map(m => m.title), ['视频保存成功'])
  assert.deepEqual(p.screen, [true, false, true, false])
})

test('最后一段完成时已切到后台，返回之前不调相册，不重复传输', async () => {
  const p = phone(({ page, response }) => {
    const [, end, size] = /-(\d+)\/(\d+)$/.exec(response.header['content-range'])
    if (Number(end) + 1 === Number(size)) page.onHide()
  })
  const pending = p.page.tapEntry(tap(0))
  await tick()
  assert.equal(p.page.visible, false)
  assert.equal(p.saves.length, 0)
  const count = p.requests.length
  await p.page.onShow()
  await pending
  assert.equal(p.requests.length, count)
  assert.equal(p.saves.length, 1, p.page.data.error)
  assert.ok(p.bytes.equals(p.saves[0]))
})

test('分段请求过期可安全重新登录，只有该段重试', async () => {
  const p = phone(({ step, response }) => { if (step === 2) response.statusCode = 401 })
  await p.page.tapEntry(tap(0))
  assert.equal(p.saves.length, 1, p.page.data.error)
  assert.ok(p.bytes.equals(p.saves[0]))
  assert.equal(p.requests[1], p.requests[2])
  assert.equal(p.requests.filter(offset => offset === 0).length, 1)
})

test('错误区间、截断、总长改变或任务过期时清理半成品，不导入相册', async () => {
  for (const corrupt of [
    r => { r.header['content-range'] = 'bytes 0-0/1' },
    r => { r.data = r.data.slice(0, -1) },
    r => { r.header['content-range'] += '0' },
    r => { r.header['content-type'] = 'text/html' },
    r => { r.statusCode = 410 },
    r => { r.statusCode = 200 },
  ]) {
    const p = phone(({ step, response }) => { if (step === 2) corrupt(response) })
    await p.page.tapEntry(tap(0))
    assert.equal(p.requests.length, 2)
    assert.ok(p.page.data.error)
    assert.equal(p.saves.length, 0)
    assert.equal(p.modals.length, 0)
    assert.equal(p.disk.size, 0)
    assert.equal(p.screen.at(-1), false)
  }
})

test('分段响应已截断时立即停止，不下载后续内容', async () => {
  const p = phone(({ response, step }) => {
    if (step === 1) response.data = response.data.slice(0, -1)
  })
  await p.page.tapEntry(tap(0))
  assert.deepEqual(p.requests, [0])
  assert.match(p.page.data.error, /不完整/)
  assert.equal(p.saves.length, 0)
})

test('存储不足、落盘长度不符、用户取消写入时不重试相册或遗留文件', async () => {
  for (const [mode, expected] of [['space', /空间/], ['short', /不完整/], ['cancel', /取消/]]) {
    let writes = 0
    const p = phone(undefined, {
      saveVideoToPhotosAlbum({ fail }) { writes++; fail({ errMsg: 'saveVideoToPhotosAlbum:fail cancel' }) },
    })
    if (mode === 'space') p.fs.write = ({ fail }) => fail({ errMsg: 'write:fail ENOSPC' })
    if (mode === 'short') p.fs.stat = ({ success }) => success({ stats: { size: 2 } })
    await p.page.tapEntry(tap(0))
    assert.match(p.page.data.error, expected)
    assert.equal(writes, mode === 'cancel' ? 1 : 0)
    assert.equal(p.disk.size, 0)
    assert.equal(p.modals.length, 0)
    assert.equal(p.screen.at(-1), false)
  }
})

test('微信用户文件额度不足时关闭并释放分段文件，再走临时文件通道，校验总长', async () => {
  for (const complete of [true, false]) {
    const events = []
    const temp = 'wxfile://tmp/movie.mp4'
    const p = phone(undefined, {
      downloadFile({ success }) {
        assert.equal(p.disk.size, 0)
        events.push('download')
        p.disk.set(temp, complete ? p.bytes : p.bytes.subarray(0, 14))
        success({ statusCode: 200, tempFilePath: temp })
      },
      saveVideoToPhotosAlbum({ filePath, success }) {
        assert.equal(filePath, temp)
        events.push('save')
        success()
      },
    })
    const write = p.fs.write
    p.fs.write = options => options.position ? options.fail({ errno: 1300202 }) : write(options)
    p.fs.close = ({ success }) => { events.push('close'); success() }
    await p.page.tapEntry(tap(0))
    assert.deepEqual(events, complete ? ['close', 'download', 'save'] : ['close', 'download'])
    assert.equal(p.modals.length, Number(complete))
    if (!complete) assert.match(p.page.data.error, /不完整/)
  }
})

test('大文件和不支持分段的服务器用原生临时文件保存，不占用用户文件额度', async () => {
  for (const large of [true, false]) {
    const writes = []
    const p = phone(({ response }) => {
      if (large) response.header['content-range'] = response.header['content-range'].replace(/\d+$/, '150000000')
      else response.statusCode = 200
    }, {
      downloadFile({ url, header, success }) {
        assert.equal(url, 'https://techsync.cn/v1/jobs/movie/files/0')
        assert.equal(header.Authorization, 'Bearer token1')
        success({ statusCode: 200, tempFilePath: 'wxfile://tmp/large.mp4' })
      },
      saveVideoToPhotosAlbum({ filePath, success }) { writes.push(filePath); success() },
    })
    p.fs.stat = ({ path, success }) => {
      assert.equal(path, 'wxfile://tmp/large.mp4')
      success({ stats: { size: 150000000 } })
    }
    await p.page.tapEntry(tap(0))
    assert.deepEqual(writes, ['wxfile://tmp/large.mp4'])
    assert.deepEqual(p.requests, [0])
    assert.equal(p.disk.size, 0)
  }
})

test('微信传给文件接口后可释放二进制缓冲区，不改变下一段偏移', async () => {
  const p = phone(({ response, step }) => {
    if (step > 5) response.statusCode = 410
    response.header = { 'Content-Range': response.header['content-range'], 'Content-Type': 'video/mp4' }
  })
  const write = p.fs.write
  p.fs.write = opts => write({ ...opts, data: opts.data.transfer() })
  await p.page.tapEntry(tap(0))
  assert.equal(p.saves.length, 1, p.page.data.error)
  assert.ok(p.bytes.equals(p.saves[0]))
})

test('卸载已暂停的页面时取消并清理，不在新页面执行旧保存', async () => {
  const p = phone(({ step, page }) => { if (step === 1) page.onHide() })
  const pending = p.page.tapEntry(tap(0))
  await tick()
  assert.equal(p.requests.length, 1)
  assert.equal(p.disk.size, 1)
  p.page.onUnload()
  await pending
  assert.equal(p.disk.size, 0)
  assert.equal(p.saves.length, 0)
  assert.equal(p.modals.length, 0)
})

test('持续中断时有限重试并显示明确的前台提示，允许再次点击', async () => {
  let broken = true
  const p = phone(({ fail }) => {
    if (broken) { fail(interrupted); return true }
  })
  await p.page.tapEntry(tap(0))
  assert.ok(p.requests.length > 1 && p.requests.length <= 3)
  assert.match(p.page.data.error, /前台.*600003/)
  assert.equal(p.page.data.saving, '')
  assert.equal(p.saves.length, 0)
  broken = false
  await p.page.tapEntry(tap(0))
  assert.equal(p.saves.length, 1, p.page.data.error)
  assert.ok(p.bytes.equals(p.saves[0]))
})
