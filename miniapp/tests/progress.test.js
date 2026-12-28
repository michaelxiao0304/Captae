const test = require('node:test')
const assert = require('node:assert/strict')
const { createPage, tick } = require('./harness.cjs')
const { createClient } = require('../lib/client')
const { createActivity, progressText } = require('../lib/activity')
const t = x => x

test('reports real stages, counts and bytes without guessing a percentage', () => {
  assert.match(progressText({ stage: 'previews', done: 2, total: 7 }, t), /2\/7/)
  assert.match(progressText({ stage: 'transfer', done: 1, total: 3, bytes: 524288, size: 1048576 }, t), /2\/3.*50%/)
  assert.doesNotMatch(progressText({ stage: 'transfer', done: 0, total: 1, bytes: 65536 }, t), /%/)
  assert.equal(progressText(null, t), '')
})

test('use HTTP for state changes, ignore stale messages and return to polling on loss', () => {
  let receive, fail, closed = 0, refresh = 0, painted = 0
  const channel = createActivity((data, end) => {
    receive = data; fail = end
    return () => { closed++ }
  }, () => refresh++, () => painted++)
  const job = { id: 'one', state: 'probing', completed: 0 }
  channel.watch([job])
  receive(JSON.stringify({ active: [job] }))
  assert.ok(channel.online())
  assert.equal(painted, 1)
  receive(JSON.stringify({ active: [] }))
  assert.equal(refresh, 1)
  fail()
  assert.equal(refresh, 2)
  assert.equal(channel.online(), false)
  channel.stop()
  receive(JSON.stringify({ active: [job] }))
  assert.equal(painted, 1)
  assert.equal(closed, 1)
})

test('mini program uses the existing login header, never puts it in the socket URL', async () => {
  let options, closed = 0
  const api = createClient({
    login: o => o.success({ code: 'test' }),
    request: o => o.success({ statusCode: 200, data: { token: 'secret' } }),
    connectSocket(o) {
      options = o
      return { onMessage() {}, onClose() {}, onError() {}, close() { closed++ } }
    },
  }, 'https://test.example', false)
  const stop = api.activity(() => {}, () => assert.fail())
  await tick()
  assert.equal(options.url, 'wss://test.example/v1/events')
  assert.equal(options.header.Authorization, 'Bearer secret')
  stop()
  assert.equal(closed, 1)
})

test('page patches progress without rebuilding thumbnails and disconnects on hide', async () => {
  let receive, closed = 0
  const job = { id: 'demo', state: 'downloading', entries: [{n: 1, kind: 'image'}], files: [], downloadEntries: [1] }
  const { page, patches } = createPage({
    request: async () => ({jobs: [job]}),
    activity(data) { receive = data; return () => closed++ },
  })
  await page.onShow()
  patches.length = 0
  const message = JSON.stringify({ active: [{ id: job.id, state: job.state, completed: 0,
    progress: { stage: 'transfer', bytes: 100, size: 400, total: 1, done: 0 } }] })
  receive(message)
  assert.match(page.data.current.label, /25%/)
  assert.ok(!patches.flat().includes('entries'))
  page.onHide()
  assert.equal(closed, 1)
  patches.length = 0
  receive(message)
  assert.equal(patches.length, 0)
})
