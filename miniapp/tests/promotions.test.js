const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createPage, tick } = require('./harness.cjs')
const { createPromotions } = require('../lib/promotions')

const image = 'b'.repeat(64) + '.jpg'
const config = { now: 1800000000, revision: 1,
  entry: { title: '海风', brand: 'A', image, detail: '海报介绍', end: 0 },
  home_top: { title: '森林', brand: 'B', image, detail: '图片介绍', end: 0 } }

function setup(state = {}, load = () => config, imageReady = true) {
  const result = createPage({ request: async () => ({ jobs: [] }) }, {
    getStorageSync(key) { return state[key] },
    setStorageSync(key, value) { state[key] = value },
    request({ method, url, success }) {
      assert.equal(method, 'GET')
      assert.equal(url, 'https://techsync.cn/v1/promotions?channel=miniapp')
      success({ statusCode: 200, data: load() })
    },
    downloadFile(options) {
      if (!imageReady) return options.fail()
      assert.ok(options.url.endsWith(image))
      options.success({ statusCode: 200, tempFilePath: 'wxfile://example.jpg' })
    },
  })
  return result.page
}
test('首页和横幅分别展示，详情返回、关闭与登录下载相互独立', async t => {
  const state = {}
  const page = setup(state)
  t.after(() => page.onUnload())
  await page.onShow()
  await tick()
  assert.equal(page.data.authenticated, true)
  assert.equal(page.data.promoEntry?.title, '海风')
  page.enterTool()
  assert.equal(page.data.promoEntry, null)
  assert.equal(page.data.promoTop.title, '森林')
  page.input({ detail: { value: 'https://x.com/demo/status/123' } })
  page.promoInfo({ currentTarget: { dataset: { slot: 'home_top' } } })
  assert.equal(page.data.promoDetail.detail, '图片介绍')
  page.enterTool()
  page.dismissBanner()
  assert.equal(page.data.promoTop, null)
  assert.equal(page.data.text, 'https://x.com/demo/status/123')
  const again = setup(state)
  t.after(() => again.onUnload())
  await again.onShow()
  await tick()
  assert.equal(again.data.promoEntry, null)
  assert.equal(again.data.promoTop, null)
})

test('单个素材卡住不阻塞其他展示位的定时下线，操作中不补弹', async t => {
  let view
  let current = { ...config, entry: { ...config.entry, image: 'c'.repeat(64) + '.jpg' } }
  const controller = createPromotions({
    fetchConfig: async () => current,
    preload: url => url.endsWith(image) ? Promise.resolve(url) : new Promise(() => {}),
    read() {}, write() {}, render: patch => { view = patch },
  })
  t.after(() => controller.hide())
  await controller.show()
  assert.equal(view.promoEntry, null)
  assert.equal(view.promoTop.title, '森林')
  controller.touch()
  controller.hide()
  current = { ...config, home_top: null }
  await controller.show()
  assert.equal(view.promoTop, null)
  assert.equal(view.promoEntry, null)
})

test('两个位置可单独投放，北京时间跨日后重置频次', async t => {
  for (const key of ['entry', 'home_top']) {
    const state = {}
    const before = { ...config, [key]: null }
    const first = setup(state, () => before)
    t.after(() => first.onUnload())
    await first.onShow()
    await tick()
    assert.equal(!!first.data.promoEntry, key !== 'entry')
    assert.equal(!!first.data.promoTop, key !== 'home_top')
    first.enterTool()
    first.dismissBanner()
    const next = setup(state, () => ({ ...config, now: before.now + 86400 }))
    t.after(() => next.onUnload())
    await next.onShow()
    await tick()
    assert.equal(next.data.promoEntry.title, '海风')
    assert.equal(next.data.promoTop.title, '森林')
  }
})
test('广告不可用或已开始操作时直接使用原主页', async t => {
  for (const page of [setup({}, () => ({})), setup({}, () => config, false), setup()]) {
    t.after(() => page.onUnload())
    const login = page.onShow()
    page.touchTool()
    await login
    await tick()
    assert.equal(page.data.promoEntry, null)
    assert.equal(page.data.promoTop, null)
    assert.equal(page.data.authenticated, true)
  }
})
test('后台停投后回前台会收起首页、横幅和详情，不重复弹出', async t => {
  let active = config
  const page = setup({}, () => active)
  t.after(() => page.onUnload())
  await page.onShow()
  await tick()
  page.promoInfo({currentTarget:{dataset:{slot:'entry'}}})
  assert.equal(page.data.promoDetail.title, '海风')
  page.onHide()
  active = { ...config, entry: null, home_top: null, revision: 2 }
  await page.onShow()
  await tick()
  assert.equal(page.data.promoEntry, null)
  assert.equal(page.data.promoDetail, null)
  assert.equal(page.data.promoTop, null)
})
