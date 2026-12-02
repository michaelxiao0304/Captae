const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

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
