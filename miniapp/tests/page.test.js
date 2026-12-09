const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

test('没有图片或视频时显示提示且不能准备或保存空任务', async () => {
  let page
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../pages/download/index.js'), 'utf8'), {
    require: () => ({ t: text => text }), Page: definition => { page = definition },
  })
  page.setData = data => Object.assign(page.data, data)
  page.data.l = { best: '最高可用', all: '全部素材' }
  let requested = false
  page.action = async () => { requested = true }
  for (const job of [
    { id: 'empty', state: 'select', entries: [], album: true },
    { id: 'empty', state: 'ready', files: [] },
    { id: 'empty', state: 'select', entries: [{ n: 1, kind: 'audio' }] },
    { id: 'empty', state: 'failed', error: 'no_media' },
  ]) {
    page.render([job])
    assert.equal(page.data.current.state, 'failed')
    assert.match(page.data.failure, /未发现可下载的图片、动图或视频/)
    assert.equal(page.data.entries.length, 0)
    await page.prepare()
    await page.save()
    assert.equal(requested, false)
    assert.equal(page.data.saved, false)
  }
  page.render([{ id: 'empty', state: 'select', entries: [{ n: 1, kind: 'image' }] }])
  assert.equal(page.data.current.state, 'select', 'thumbnail failure must not hide a valid image/GIF')
  assert.equal(page.data.entries.length, 1)
})

test('不可重试的连接配置错误明确显示，停止自动重试且允许手动恢复', async () => {
  let page
  const scheduled = []
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../pages/download/index.js'), 'utf8'), {
    require: () => ({ t: text => text }),
    Page: definition => { page = definition },
    clearTimeout() {}, setTimeout(callback, delay) { scheduled.push(delay) },
  })
  page.visible = true
  page.data.jobs = [{ id: 'pending-job', state: 'downloading' }]
  page.setData = data => Object.assign(page.data, data)
  page.api = { request: async () => { throw Object.assign(new Error('tls_error'), { retryable: false }) } }
  await page.refresh()
  assert.match(page.data.syncError, /安全连接|证书/)
  assert.deepEqual(scheduled, [])
  page.api.request = async () => ({ jobs: [] })
  page.data.l = { best: '最高可用' }
  await page.refresh()
  assert.equal(page.data.syncError, '')
  page.api.request = async () => ({ jobs: [{ id: 'job', state: 'downloading' }] })
  await page.refresh()
  page.api.request = async () => { throw Object.assign(new Error('network'), { retryable: true }) }
  await page.refresh()
  assert.deepEqual(scheduled, [1500, 5000])
})
