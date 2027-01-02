const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createPage, tap, tick } = require('./harness.cjs')

test('小红书无法识别素材时不猜测笔记类型或登录状态，也不展示可保存内容', () => {
  const { page } = createPage()
  page.render([{ id: 'note', state: 'failed', error: 'xhs_images_unavailable' }])
  assert.match(page.data.failure, /小红书.*图片或视频.*分享链接/)
  assert.doesNotMatch(page.data.failure, /登录|失效/)
  assert.equal(page.data.entries.length, 0)
  page.render([{ id: 'login', state: 'failed', error: 'need_login' }])
  assert.equal(page.data.failure, '来源平台要求登录')
})

test('没有图片或视频时显示提示且不能准备或保存空任务', async () => {
  const { page } = createPage()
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
    await page.saveImages()
    assert.equal(requested, false)
    assert.equal(page.data.entries.some(item => item.saved), false)
  }
  page.render([{ id: 'empty', state: 'select', entries: [{ n: 1, kind: 'image' }] }])
  assert.equal(page.data.current.state, 'select', 'thumbnail failure must not hide a valid image/GIF')
  assert.equal(page.data.entries.length, 1)
})

test('不可重试的连接配置错误明确显示，停止自动重试且允许手动恢复', async () => {
  const { page, scheduled } = createPage()
  page.data.jobs = [{ id: 'pending-job', state: 'downloading' }]
  page.api = { request: async () => { throw Object.assign(new Error('tls_error'), { retryable: false }) } }
  await page.refresh()
  assert.match(page.data.syncError, /安全连接|证书/)
  assert.deepEqual(scheduled, [])
  page.api.request = async () => ({ jobs: [] })
  await page.refresh()
  assert.equal(page.data.syncError, '')
  page.api.request = async () => ({ jobs: [{ id: 'job', state: 'downloading' }] })
  await page.refresh()
  page.api.request = async () => { throw Object.assign(new Error('network'), { retryable: true }) }
  await page.refresh()
  assert.deepEqual(scheduled, [1500, 5000])
})

function album() {
  return { id: 'album', state: 'select', files: [], album: true,
    entries: [{ n: 1, kind: 'image', preview: 'image' }, { n: 2, kind: 'image', preview: 'image' },
      { n: 3, kind: 'video', preview: 'frame' }], qualities: [{ label: '720p' }, { label: '360p' }] }
}

function fixture(job = album()) {
  let current = job
  const requests = [], previews = [], saved = []
  const api = {
    async request(method, path, data) {
      if (method === 'GET') return { jobs: [current] }
      requests.push([path, JSON.parse(JSON.stringify(data))])
      current = { ...current, state: 'downloading', downloadEntries: data.entries }
      return current
    },
    async preview(id, n) { previews.push([id, n]); return 'tmp://' + id + '/' + n },
    async save(id, index, kind) { saved.push([id, index, kind]) },
  }
  const harness = createPage(api)
  harness.page.data.authenticated = true
  harness.page.render([current])
  function complete(files, errors = {}) {
    current = { ...current, state: 'ready', files, downloadEntries: [], downloadErrors: errors }
    return harness.page.refresh()
  }
  return { ...harness, requests, previews, saved, complete }
}

test('分享文案一键清空，清除重试号但保留当前任务', () => {
  const { page } = fixture()
  page.input({ detail: { value: '分享链接' } })
  page.pendingRequest = 'old-request'
  page.clearInput()
  assert.equal(page.data.text, '')
  assert.equal(page.pendingRequest, null)
  assert.equal(page.data.current.id, 'album')
})

test('点击缩略图只改选择状态，轮询和切换任务不重下预览', async () => {
  const { page, previews, patches } = fixture()
  await tick()
  assert.equal(previews.length, 3)
  assert.equal(page.data.entries[2].src, 'tmp://album/3')
  patches.length = 0
  page.tapEntry(tap(0)); page.tapEntry(tap(1)); page.tapEntry(tap(0))
  assert.equal(page.data.selectedCount, 1)
  assert.ok(patches.every(fields => fields.every(field => !['current', 'jobs', 'entries'].includes(field))))
  await page.refresh()
  const another = { id: 'other', state: 'select', entries: [{ n: 2, kind: 'video' }] }
  page.render([album(), another])
  const pick = id => page.selectJob({ currentTarget: { dataset: { id } } })
  pick('other')
  assert.equal(page.data.selectedCount, 0)
  pick('album')
  assert.equal(page.data.entries[1].selected, true)
  assert.equal(previews.length, 3)
})

test('纯图片直接准备原图，按实际文件索引保存，同一任务可以继续下载其他素材', async () => {
  const { page, requests, complete, saved } = fixture()
  page.tapEntry(tap(1)); await page.prepare()
  assert.deepEqual(requests, [['/jobs/album/download', { entries: [2], quality: '' }]])
  await page.tapEntry(tap(1))
  assert.equal(page.data.selectedCount, 0)
  const second = { entry: 2, kind: 'image' }
  await complete([second])
  await page.refresh()
  await page.tapEntry(tap(1))
  assert.equal(page.data.entries[1].saved, true)
  assert.equal(page.data.selectedCount, 0)
  await page.tapEntry(tap(0)); await page.prepare()
  assert.deepEqual(requests[1], ['/jobs/album/download', { entries: [1], quality: '' }])
  await complete([second, { entry: 1, kind: 'image' }])
  assert.deepEqual(saved, [['album', 0, 'image'], ['album', 1, 'image']])
})

test('自动保存等最后一张写入后仅提示一次，轮询和上批已保存图片不影响本次数量', async () => {
  const { page, complete, modals } = fixture()
  page.tapEntry(tap(0))
  await page.prepare()
  const first = { entry: 1, kind: 'image' }
  await complete([first])
  assert.equal(modals.length, 1)
  assert.equal(modals[0].title, '图片保存结果')
  assert.equal(modals[0].showCancel, false)
  assert.equal(modals[0].content, '本次待保存 1 张，成功保存 1 张。')
  page.tapEntry(tap(1))
  await page.prepare()
  let finish
  page.api.save = () => new Promise(resolve => { finish = resolve })
  const saving = complete([first, { entry: 2, kind: 'image' }])
  await tick()
  await page.refresh()
  assert.equal(modals.length, 1)
  finish()
  await saving
  await page.refresh()
  assert.equal(modals.length, 2)
  assert.equal(modals[1].content, modals[0].content)
})

test('图片没有下载成功也计入本次总数，只有微信实际写入的图片计入成功数', async () => {
  const { page, complete, modals } = fixture()
  page.tapEntry(tap(0)); page.tapEntry(tap(1))
  await page.prepare()
  await complete([{ entry: 2, kind: 'image' }], { 1: 'network' })
  assert.equal(modals.length, 1)
  assert.match(modals[0].content, /^本次待保存 2 张，成功保存 1 张。/)
  assert.match(modals[0].content, /重新选择/)
  page.tapEntry(tap(0))
  await page.prepare()
  await complete([{ entry: 2, kind: 'image' }], { 1: 'network' })
  assert.match(modals[1].content, /^本次待保存 1 张，成功保存 0 张。/)
})

test('自动保存中切到后台不弹出过期结果，回到前台后单独保存没有批量提示', async () => {
  const { page, complete, modals } = fixture()
  page.tapEntry(tap(0)); page.tapEntry(tap(1))
  await page.prepare()
  page.api.save = async () => page.onHide()
  await complete([{ entry: 1, kind: 'image' }, { entry: 2, kind: 'image' }])
  await page.onShow()
  assert.equal(modals.length, 0)
  assert.equal(page.data.imageCount, 1)
  page.api.save = async () => {}
  await page.tapEntry(tap(1))
  assert.ok(page.data.entries[1].saved)
  assert.equal(modals.length, 0)
})

test('图视频混选，取消画质保留选择，确认后只自动保存图片，视频单独保存', async () => {
  const { page, requests, complete, saved, modals } = fixture()
  page.tapEntry(tap(0)); page.tapEntry(tap(2)); await page.prepare()
  assert.equal(page.data.qualityOpen, true)
  page.chooseQuality({ detail: { value: '2' } })
  page.cancelQuality()
  assert.equal(page.data.selectedCount, 2)
  assert.equal(requests.length, 0)
  await page.prepare()
  assert.equal(page.data.qualities[page.data.quality].value, '720p')
  await page.confirmQuality()
  assert.deepEqual(requests, [['/jobs/album/download', { entries: [1, 3], quality: '720p' }]])
  await complete([{ entry: 3, kind: 'video' }, { entry: 1, kind: 'image' }])
  assert.deepEqual(saved, [['album', 1, 'image']])
  assert.equal(page.data.entries[2].ready, true)
  await page.tapEntry(tap(2))
  assert.deepEqual(saved[1], ['album', 0, 'video'])
  assert.deepEqual(modals.map(m => m.content), ['本次待保存 1 张，成功保存 1 张。', '视频已保存到相册。'])
})

test('按数字选最高画质，手动降档后确认使用该档，取消重开恢复最高档', async () => {
  const qualities = ['720p', '1080p', '360p'].map(label => ({ label, bytes: 2097152 }))
  const { page, requests } = fixture({ ...album(), qualities })
  await page.tapEntry(tap(2))
  const selected = () => page.data.qualities[page.data.quality].value
  const low = () => page.chooseQuality({ detail: { value: page.data.qualities.findIndex(q => q.value === '360p') } })
  await page.prepare()
  assert.equal(selected(), '1080p')
  assert.equal(page.data.qualities[page.data.quality].label, '1080p', '不要把预估大小误作最终文件大小')
  low()
  assert.equal(selected(), '360p')
  page.cancelQuality()
  await page.prepare()
  assert.equal(selected(), '1080p')
  low()
  await page.confirmQuality()
  assert.equal(requests[0][1].quality, '360p')
})

test('多视频分开选各自的最高档，混选优先各取最高，手动只能选共同档位', async () => {
  const entries = [{ n: 1, kind: 'video', qualities: ['1080p', '360p'] }, { n: 2, kind: 'video', qualities: ['720p', '360p'] }]
  const { page } = fixture({ ...album(), entries, qualities: ['360p', '720p', '1080p'].map(label => ({ label })) })
  await page.tapEntry(tap(1))
  await page.prepare()
  assert.equal(page.data.qualities[page.data.quality].value, '720p')
  assert.ok(!page.data.qualities.some(q => q.value === '1080p'))
  page.cancelQuality()
  await page.tapEntry(tap(0))
  await page.prepare()
  assert.deepEqual([...page.data.qualities.map(q => q.value)], ['', '360p'])
  assert.equal(page.data.qualities[page.data.quality].value, '')
})

test('视频就绪仅提醒一次，保存过程中只标记当前卡片，微信写入成功才弹窗', async () => {
  const single = { ...album(), entries: [{ n: 0, kind: 'video' }], qualities: [{label:'720p'}] }
  const { page, requests, complete, modals, toasts } = fixture(single)
  await page.tapEntry(tap(0))
  await page.prepare()
  await page.confirmQuality()
  assert.equal(requests[0][1].quality, '720p')
  assert.equal(toasts.length, 0)
  await complete([{ entry: 0, kind: 'video' }])
  await page.refresh()
  assert.deepEqual(toasts.map(t => t.title), ['视频已就绪，点击卡片保存'])
  assert.equal(modals.length, 0)
  let finish
  page.api.save = () => new Promise(resolve => { finish = resolve })
  const saving = page.tapEntry(tap(0))
  await tick()
  assert.equal(page.data.savingVideo, page.data.entries[0].key)
  assert.equal(modals.length, 0)
  finish()
  await saving
  assert.ok(page.data.entries[0].saved)
  assert.ok(!page.data.savingVideo)
  await page.tapEntry(tap(0))
  await page.refresh()
  assert.deepEqual(modals.map(m => m.content), ['视频已保存到相册。'])
  assert.equal(modals[0].showCancel, false)
})

test('视频保存取消不弹成功，允许重试，离开页面不弹旧任务通知', async () => {
  const { page, modals, toasts } = fixture({ ...album(), state: 'ready', files: [{entry:3,kind:'video'}] })
  page.api.save = async () => { throw new Error('save_cancelled') }
  await page.tapEntry(tap(2))
  assert.ok(!page.data.entries[2].saved && page.data.error)
  assert.equal(modals.length, 0)
  page.api.save = async () => page.onHide()
  await page.tapEntry(tap(2))
  assert.equal(modals.length, 0)
  assert.equal(toasts.length, 0)
})

test('已完成的历史视频和本次失败的视频不触发就绪提醒', async () => {
  const { page, toasts, modals, complete } = fixture({ ...album(), state: 'ready',
    entries: [{n:1,kind:'video'}, {n:2,kind:'video'}], files:[{entry:1,kind:'video'}] })
  await page.tapEntry(tap(1))
  await page.prepare()
  await page.confirmQuality()
  await complete([{entry:1,kind:'video'}], {2:'network'})
  assert.equal(toasts.length, 0)
  assert.equal(modals.length, 0)
  assert.equal(page.data.entries[1].failed, true)
})

test('单视频编号 0 保留，只有自动选项也需确认，未付款和受限任务不能展示或下载', async () => {
  const single = { ...album(), entries: [{ n: 0, kind: 'video', preview: 'frame' }], qualities: [] }
  const { page, requests, previews, saved, complete, modals } = fixture(single)
  page.tapEntry(tap(0)); await page.prepare()
  await page.confirmQuality()
  assert.deepEqual(requests[0][1], { entries: [0], quality: '' })
  await complete([{ entry: 0, kind: 'video' }])
  assert.equal(modals.length, 0)
  for (const state of ['payment_required', 'unknown', 'failed']) {
    page.render([{ ...single, state, id: state, files: [{ entry: 0, kind: 'video' }] }])
    assert.equal(page.data.entries.length, 0)
    assert.equal(page.data.current.state, 'failed')
    if (state !== 'failed') {
      assert.equal(page.data.current.title, '')
      assert.match(page.data.failure, /重新读取/)
    }
    await page.tapEntry(tap(0)); await page.prepare(); await page.saveImages()
  }
  assert.equal(requests.length, 1)
  assert.equal(previews.length, 1)
  assert.equal(saved.length, 0)
})

test('逐项保存被拒后可续存，避免重复写入成功的原图', async () => {
  const { page, complete, saved, modals } = fixture()
  page.tapEntry(tap(1)); page.tapEntry(tap(0))
  await page.prepare()
  const save = page.api.save
  page.api.save = async (...args) => {
    if (args[1] === 1) throw Object.assign(new Error('save_failed'), { errMsg: 'auth deny' })
    await save(...args)
  }
  await complete([{ entry: 1, kind: 'image' }, { entry: 2, kind: 'image' }])
  assert.equal(page.data.denied, true)
  assert.match(modals[0].content, /^本次待保存 2 张，成功保存 1 张。.*相册权限/s)
  assert.equal(page.data.imageCount, 1)
  page.api.save = save
  await page.saveImages()
  assert.equal(page.data.imageCount, 0)
  assert.deepEqual(saved, [['album', 0, 'image'], ['album', 1, 'image']])
  assert.equal(modals[1].content, '本次待保存 1 张，成功保存 1 张。')
})

test('部分下载失败只重试失败项，切到后台或重新打开任务不自动保存', async () => {
  const { page, requests, complete, saved } = fixture()
  page.tapEntry(tap(0)); page.tapEntry(tap(1))
  await page.prepare()
  await complete([{ entry: 2, kind: 'image' }], { 1: 'network' })
  assert.equal(page.data.entries[0].failed, true)
  page.tapEntry(tap(0)); await page.prepare()
  assert.deepEqual(requests[1][1].entries, [1])
  page.onHide()
  page.visible = true
  await complete([{ entry: 2, kind: 'image' }, { entry: 1, kind: 'image' }])
  assert.deepEqual(saved, [['album', 0, 'image']])
  assert.equal(page.data.imageCount, 1)
})

test('切换任务后才返回的缩略图不会覆盖当前任务，预览失败时仍可选择', async () => {
  const { page } = createPage({})
  let finish
  page.api.preview = (id, n) => id === 'album' && n === 1
    ? new Promise(resolve => { finish = resolve }) : Promise.reject(new Error('network'))
  page.render([album()])
  page.render([{ ...album(), id: 'new' }])
  finish('tmp://old')
  await tick()
  assert.equal(page.data.entries[0].src, '')
  assert.equal(page.data.entries[0].previewFailed, true)
  page.tapEntry(tap(0))
  assert.equal(page.data.selectedCount, 1)
})

test('相同任务轮询和逐张保存不替换整组缩略图', async () => {
  const { page, complete, patches } = fixture()
  await tick()
  patches.length = 0
  await page.refresh()
  assert.ok(!patches.some(fields => fields.includes('entries')))
  await complete([{ entry: 1, kind: 'image' }, { entry: 2, kind: 'image' }])
  patches.length = 0
  await page.saveImages()
  assert.ok(!patches.some(fields => fields.includes('entries')))
  assert.equal(page.data.entries[1].saved, true)
  assert.equal(page.data.entries[2].saved, false, '未下载的视频仍可选择')
})

test('刷新只重试失败的预览，缩略图同时最多加载三张', async () => {
  const albumJob = { ...album(), entries: Array.from({ length: 8 }, (_, i) => ({ n: i, kind: 'image', preview: 'image' })) }
  let active = 0, max = 0
  const calls = []
  const { page } = createPage({
    async request() { return { jobs: [albumJob] } },
    async preview(id, n) {
      calls.push(n)
      max = Math.max(max, ++active)
      await tick()
      active--
      if (n === 1 && calls.length < 9) throw new Error('network')
      return 'tmp://' + n
    },
  })
  await page.refresh()
  for (let i = 0; i < 6; i++) await tick()
  assert.equal(max, 3)
  assert.equal(page.data.entries[1].previewFailed, true)
  await page.retry()
  await tick()
  assert.deepEqual(calls, [0, 1, 2, 3, 4, 5, 6, 7, 1])
  assert.equal(page.data.entries[1].src, 'tmp://1')
})

test('旧轮询响应不得覆盖更新后的任务；重试不会再次自动保存', async () => {
  const { page, complete, saved } = fixture()
  const request = page.api.request
  let finish
  page.api.request = () => new Promise(resolve => { finish = resolve })
  const stale = page.refresh()
  page.api.request = request
  page.tapEntry(tap(1))
  await page.prepare()
  await complete([{ entry: 2, kind: 'image' }])
  finish({ jobs: [album()] })
  await stale
  assert.equal(page.data.entries[1].saved, true)
  await page.refresh()
  assert.deepEqual(saved, [['album', 0, 'image']])
})

test('手动保存旧视频时新一批图片就绪，等待相册空闲后自动续存', async () => {
  const video = { entry: 3, kind: 'video' }
  const { page, saved, complete } = fixture({ ...album(), state: 'ready', files: [video] })
  page.tapEntry(tap(0))
  await page.prepare()
  let finish
  const original = page.api.save
  page.api.save = async (id, index, kind) => {
    if (kind === 'video') await new Promise(resolve => { finish = resolve })
    await original(id, index, kind)
  }
  const saving = page.tapEntry(tap(2))
  await tick()
  await complete([video, { entry: 1, kind: 'image' }])
  assert.equal(saved.length, 0)
  finish()
  await saving
  assert.deepEqual(saved, [['album', 0, 'video'], ['album', 1, 'image']])
})

test('读取锁跟随提交的任务，轮询、切换历史和回到前台都不能重复提交，解析完成后解锁', async () => {
  let posts = 0
  const previous = { id: 'previous', state: 'downloading' }
  const job = { id: 'active', state: 'probe_queued' }
  const { page, runTimer } = createPage({ async request(method) {
    if (method === 'GET') return { jobs: [{ ...job }, previous] }
    posts++
    return { ...job }
  } })
  page.data.authenticated = true
  page.input({ detail: { value: 'https://www.threads.com/share/demo' } })
  await page.submit()
  assert.equal(page.data.reading, true)
  page.selectJob({ currentTarget: { dataset: { id: 'previous' } } })
  job.state = 'probing'
  await runTimer()
  page.onHide()
  await page.onShow()
  await page.submit()
  assert.equal(posts, 1)
  assert.ok(page.data.reading)
  job.state = 'select'
  job.entries = [{ n: 1, kind: 'image' }]
  await runTimer()
  assert.equal(page.data.reading, false)
  await page.submit()
  assert.equal(posts, 2)
})

test('清空后可立即读新链接，旧请求迟到或失败不会解除新锁、覆盖新任务', async () => {
  for (const late of ['success', 'failure']) {
    let resolveOld, rejectOld, posts = 0
    const current = { id: 'new', state: 'probing' }
    const { page } = createPage({ async request(method) {
      if (method === 'GET') return { jobs: [current] }
      if (++posts === 1) return new Promise((resolve, reject) => { resolveOld = resolve; rejectOld = reject })
      return current
    } })
    page.data.authenticated = true
    page.input({ detail: { value: 'https://x.com/a/status/1' } })
    const first = page.submit()
    page.clearInput()
    assert.equal(page.data.busy, false)
    assert.equal(page.data.reading, false)
    page.input({ detail: { value: 'https://x.com/a/status/2' } })
    await page.submit()
    if (late === 'success') resolveOld({ id: 'old', state: 'failed' })
    else rejectOld(new Error('timeout'))
    await first
    assert.equal(page.data.current.id, 'new')
    assert.equal(page.data.reading, true)
    assert.equal(page.data.error, '')
    page.input({ detail: { value: '' } })
    assert.equal(page.data.reading, false)
  }
})

test('创建失败能重试，复用请求号；解析失败或过期后解锁', async () => {
  const ids = []
  const job = { id: 'active', state: 'probing' }
  const { page, runTimer } = createPage({ async request(method, path, body) {
    if (method === 'GET') return { jobs: [job] }
    ids.push(body.requestId)
    if (ids.length === 1) throw new Error('timeout')
    return job
  } })
  page.data.authenticated = true
  page.input({ detail: { value: 'https://x.com/a/status/1' } })
  await page.submit()
  assert.equal(page.data.reading, false)
  await page.submit()
  assert.equal(ids[0], ids[1])
  assert.equal(page.data.reading, true)
  job.state = 'failed'
  await runTimer()
  assert.equal(page.data.reading, false)
})
