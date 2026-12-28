const gallery = require('../../lib/gallery')
const { createActivity, progressText } = require('../../lib/activity')
const { shareLink, platform, usesAWS, example } = require('../../lib/links')
const { qualityOptions } = require('../../lib/quality')
const album = require('../../lib/album')
const { t } = require('../../lib/i18n')
const { createPromotions } = require('../../lib/promotions')
const config = require('../../config')

function labels() {
  return {
    ad: t('广告'), closeAd: t('关闭广告'), details: t('查看详情'), enter: t('进入下载主页'),
    intro: t('粘贴作品链接，预览并保存所选素材到相册。'), tool: t('图片与视频保存'),
    back: t('返回存图咪'),
    loggingIn: t('正在微信自动登录'),
    title: t('存图咪'), placeholder: t('请粘贴公开作品链接'),
    platforms: t('支持 B 站、X、Instagram、小红书、抖音、微博图片、Threads 和 TikTok'),
    rights: t('请仅保存自己创作或已获授权的公开内容。'),
    notice: t('微信用户标识用于登录和区分个人任务。提交时只发送链接，保存时才请求相册写入权限。'),
    personal: t('解析结果仅本人可见，不会公开发布。'),
    example: t('体验示例'), exitExample: t('退出示例'), exampleTitle: t('存图咪示例 · 1 张图片'),
    exampleGuide: t('选中下方的存图咪图标，点击「下载所选素材」保存到相册。'),
    agree: t('同意并解析作品'), feedback: t('问题与侵权反馈'), about: t('关于'),
    link: t('作品链接'), clear: t('清空'), resolve: t('解析作品'), jobs: t('我的下载记录'), refresh: t('刷新'),
    sites: { bilibili: t('B 站'), xhs: t('小红书'), douyin: t('抖音'), weibo: t('微博'),
      x: 'X', instagram: 'Instagram', threads: 'Threads', tiktok: 'TikTok' },
    images: t('{n} 张图片'), videos: t('{n} 个视频'),
    get: t('下载所选素材'), best: t('自动选择'), image: t('图片'), video: t('视频'),
    frame: t('视频首帧'), cover: t('视频封面'), loading: t('加载预览中'), noPreview: t('预览暂不可用'),
    guide: t('点击缩略图可多选。图片按原图保存到相册，视频选好清晰度后可单独保存。'),
    choose: t('点击选择'), selected: t('已选择'), waiting: t('正在下载'), again: t('下载失败，可重新选择'),
    ready: t('就绪 · 点击保存'), batch: t('批量保存图片'), saved: t('已保存到相册'),
    qualityTitle: t('选择下载清晰度'), quality: t('清晰度'), cancel: t('取消'), start: t('开始下载'),
    auto: t('没有可切换的清晰度，将按可用画质下载。'), retry: t('重试'), settings: t('打开相册权限设置'),
    systemSettings: t('打开手机设置'),
    privacy: t('隐私保护指引'), saving: t('正在保存'), limits: t('文件保留约 1 小时，每个任务最多 48 项、合计 190 MiB。'),
  }
}
function stateName(state) {
  return {
    probe_queued: t('等待解析'), probing: t('正在解析作品'), select: t('可以选择内容'),
    download_queued: t('等待下载'), downloading: t('服务器正在准备文件'),
    ready: t('文件已就绪'), failed: t('下载失败'),
  }[state]
}
function message(code) {
  const names = {
    conflict: t('任务已变化，请刷新后重试。'), bad_selection: t('请重新选择素材或清晰度。'),
    task_unavailable: t('此任务暂不可用，请重新读取链接。'),
    need_login: t('来源平台要求登录'), need_verify: t('来源平台要求验证'), drm: t('内容受 DRM 保护'),
    unsupported: t('暂时不支持这个作品链接'), no_media: t('未发现可下载的图片、动图或视频，请尝试其他链接。'),
    xhs_images_unavailable: t('未能从小红书分享页读取到可下载的图片或视频。请确认笔记可公开访问，重新复制分享链接后再试。'),
    invalid_link: t('请粘贴完整的作品链接'), unsupported_media: t('暂时无法保存这种媒体格式'),
    too_large: t('素材超过大小或数量上限'), rate_limited: t('请求过于频繁，请稍后再试'),
    missing_server: t('请先配置服务端地址'), login_failed: t('微信登录失败，请重试'),
    device_server_required: t('当前 IP 服务地址仅供电脑调试，手机端需配置 HTTPS 域名'),
    domain_not_allowed: t('微信未通过服务域名校验，请重新打开小程序或稍后重试。'),
    tls_error: t('服务器安全连接失败，请联系维护者检查 HTTPS 证书'),
    invalid_response: t('服务入口返回异常，请联系维护者检查域名接入'),
    invalid_video: t('视频文件不完整，请点击视频卡片重试。'),
    interrupted_download: t('传输已中断，请保持小程序在前台并重试。'),
    wechat_unavailable: t('暂时无法连接微信服务，请稍后重试'),
    request_failed: t('服务请求失败，请稍后重试'),
    save_failed: t('微信未能写入相册。请检查照片权限和剩余空间，重试未保存的素材。'),
    album_file: t('微信无法读取该文件，请重新下载后保存。'),
    album_denied: t('请在小程序设置中开启写入相册权限，再重试保存。'),
    system_denied: t('请在手机设置中允许微信添加照片，再重试保存。'),
    save_cancelled: t('已取消保存，未保存的素材可以重试。'),
    geo: t('内容有地区限制'), unavailable: t('帖子已失效或不可访问。'), interrupted: t('服务重启，请重新读取链接'),
    blocked: t('来源平台拒绝了请求'), timeout: t('读取超时，请重试'),
    not_found: t('任务已过期，请重新读取链接'), live: t('暂不支持正在直播的内容'),
    privacy_denied: t('保存需要同意隐私保护指引。你可以查看指引后再次点击保存。'),
    privacy_missing: t('小程序隐私声明缺少「相册（仅写入）」权限，请联系维护者配置后再保存。'),
    upgrade: t('请更新微信版本后重试。'),
    storage_full: t('设备存储空间不足，请清理空间后再次保存。'),
    expired: t('任务已过期，请重新读取链接'),
    download_failed: t('文件下载失败，请重新选择素材后重试。'),
    unauthorized: t('微信登录已过期，请刷新重试。'),
    network: t('网络连接失败，请重试'), busy: t('下载服务繁忙，请稍后再试'),
  }
  return names[code] || t('操作未完成，请稍后重试')
}
const pending = ['probe_queued', 'probing', 'download_queued', 'downloading']
const startupRetries = [600, 1600]

function showImageResult(total, saved, error) {
  const summary = t('本次待保存 {total} 张，成功保存 {saved} 张。')
    .replace('{total}', total).replace('{saved}', saved)
  const hint = saved < total ? error || message('download_failed') : ''
  wx.showModal({
    title: t('图片保存结果'),
    content: hint ? summary + '\n' + hint : summary,
    showCancel: false,
  })
}

Page({
  data: {
    promoEntry: null, promoTop: null, promoDetail: null,
    text: '', overseas: false, focus: false, jobs: [], current: null, entries: [], selectedCount: 0, imageCount: 0,
    qualities: [], quality: 0, qualityOpen: false, downloading: false, failure: '', syncError: '',
    authenticated: false, busy: false, error: '', saving: '', savingVideo: '',
    denied: false, systemDenied: false, reading: false,
  },
  onLoad(query) {
    this.setData({ l: labels() })
    wx.setNavigationBarTitle({ title: this.data.l.title })
    this.api = getApp().api
    this.live = createActivity(this.api.activity, () => {
      if (this.visible && !this.data.busy) void this.refresh()
    }, active => this.paintProgress(active))
    this.tasks = new Map()
    this.memory = new Map()
    this.activePreviews = 0
    this.version = 0
    if (wx.request && !Object.keys(query || {}).length) {
      const base = (config.apiBase || config.simulatorBase).replace(/\/$/, '')
      this.promos = createPromotions({
        read: key => wx.getStorageSync(key), write: (key, value) => wx.setStorageSync(key, value),
        fetchConfig: () => new Promise((resolve, reject) => wx.request({
          method: 'GET', url: base + '/v1/promotions?channel=miniapp', timeout: 2000, fail: reject,
          success: res => res.statusCode === 200 ? resolve(res.data) : reject(),
        })),
        preload: path => new Promise((resolve, reject) => wx.downloadFile({
          url: base + path, timeout: 2000, fail: reject,
          success: res => res.statusCode === 200 ? resolve(res.tempFilePath) : reject(),
        })),
        render: patch => { if (this.visible && !this.unloaded) this.setData(patch) },
      })
    }
  },
  enterTool() { this.promos?.enter() },
  dismissBanner() { this.promos?.dismiss() },
  promoInfo(e) { this.promos?.info(e.currentTarget.dataset.slot) },
  touchTool() { this.promos?.touch() },
  onShow() {
    this.visible = true
    this.resumeVideo?.()
    this.promos?.show()
    return this.refresh()
  },
  onHide() {
    this.live.stop()
    this.promos?.hide()
    this.visible = false
    this.keepAwake(false)
    this.version++
    this.lastShown = null
    this.pendingBatch = null
    clearTimeout(this.timer)
  },
  onUnload() {
    this.onHide()
    this.unloaded = true
    this.resumeVideo?.()
  },
  keepAwake(enabled) {
    if (!!this.screenOn === enabled) return
    this.screenOn = enabled
    // A device may ignore this hint. Resume still works after a manual lock.
    try { wx.setKeepScreenOn?.({ keepScreenOn: enabled, fail() {} }) } catch (_) {}
  },
  async awaitVideoPage(id) {
    while (!this.visible && !this.unloaded) {
      await new Promise(resolve => { this.resumeVideo = resolve })
      this.resumeVideo = null
    }
    if (this.unloaded || this.currentId !== id) throw new Error('save_cancelled')
    this.keepAwake(true)
  },
  input(e) {
    this.touchTool()
    const value = e.detail.value
    const link = shareLink(value)
    // Don't eat a dot or question mark while a URL is still being typed.
    const typing = value.length === this.data.text.length + 1 && value.startsWith(this.data.text)
    const text = typing ? value : link || value
    this.pendingRequest = null
    if (!text.trim()) this.releaseRead()
    this.setData({ text, overseas: usesAWS(link) })
    return text
  },
  blur() {
    this.setData({ focus: false, text: shareLink(this.data.text) || this.data.text })
  },
  clearInput() {
    const inExample = this.currentId === example.id
    if (inExample && this.data.saving) return
    this.pendingRequest = null
    this.releaseRead()
    this.setData({ text: '', overseas: false, focus: !inExample, error: '' })
    if (inExample) {
      this.showTask(this.tasks.get(this.beforeExample) || this.tasks.values().next().value)
    }
  },
  tryExample() {
    if (this.data.text || this.data.reading || this.data.downloading) return
    return this.resolveLink(example.url)
  },
  showExample(ready = false) {
    if (this.currentId !== example.id) {
      this.beforeExample = this.currentId
      const memory = gallery.session()
      memory.previews.set(1, '/logo.png')
      this.memory.set(example.id, memory)
    }
    this.showTask({
      id: example.id, title: this.data.l.exampleTitle, state: ready ? 'ready' : 'select',
      entries: [{ n: 1, kind: 'image', preview: 'image' }],
      files: ready ? [{ entry: 1, kind: 'image', mime: 'image/png' }] : [],
    })
  },
  releaseRead() {
    if (!this.readAttempt) return
    // Only the creation POST owns busy. A later download can own it instead.
    const creating = !this.readAttempt.id
    this.readAttempt = null
    this.setData({ reading: false, ...(creating ? { busy: false } : {}) })
  },
  selectJob(e) {
    const id = e.currentTarget.dataset.id
    if (this.data.busy || this.data.saving || this.data.qualityOpen || !this.tasks.has(id)) return
    if (this.currentId === example.id) this.setData({ text: '' })
    this.showTask(this.tasks.get(id))
  },
  paintProgress(active) {
    const patch = {}
    for (const item of active) {
      const job = this.tasks.get(item.id)
      if (job?.state !== item.state) continue
      const label = progressText(item.progress, t) || stateName(job.state)
      const i = this.data.jobs.findIndex(row => row.id === item.id)
      if (i >= 0 && label !== this.data.jobs[i].label) patch['jobs[' + i + '].label'] = label
      if (this.data.current?.id === item.id && this.data.current.label !== label) patch['current.label'] = label
      job.progress = item.progress
    }
    if (Object.keys(patch).length) this.setData(patch)
  },
  render(jobs) {
    const list = jobs.map(raw => {
      const job = gallery.displayJob(raw)
      // Responses carry arbitrary third-party titles. Only show local labels and counts.
      const source = this.memory.get(job.id)?.platform
      return { ...job, progress: raw.progress, title: gallery.summary(job, source, this.data.l) }
    })
    this.tasks = new Map(list.map(job => [job.id, job]))
    if (this.readAttempt?.id) {
      const state = this.tasks.get(this.readAttempt.id)?.state
      if (state !== 'probe_queued' && state !== 'probing') this.releaseRead()
    }
    const inExample = this.currentId === example.id
    for (const id of this.memory.keys()) {
      if (!this.tasks.has(id) && !(inExample && id === example.id)) this.memory.delete(id)
    }
    // Keep the history small. Previews and file receipts belong to the active gallery only.
    this.setData({ jobs: list.map(job => ({
      id: job.id, title: job.title || '', label: job.error === 'no_media' ? message(job.error) : progressText(job.progress, t) || stateName(job.state),
    })) })
    if (!inExample) this.showTask(this.tasks.get(this.currentId) || list[0])
  },
  showTask(job) {
    const snapshot = JSON.stringify(job || null)
    if (snapshot === this.lastShown) return
    this.lastShown = snapshot
    const changed = this.currentId !== job?.id
    if (changed) this.pendingBatch = null
    this.currentId = job?.id
    if (job && !this.memory.has(job.id)) this.memory.set(job.id, gallery.session())
    const memory = this.memory.get(this.currentId)
    const entries = job ? gallery.cards(job, memory, this.data.l) : []
    const selected = entries.filter(e => e.selected)
    if (memory) memory.selected = new Set(selected.map(e => e.n))
    const downloading = gallery.downloading(job?.state)
    const qualityOpen = this.data.qualityOpen && !changed && !downloading && selected.some(e => e.kind === 'video')
    this.setData({
      current: job ? { id: job.id, state: job.state, title: job.title || '', label: progressText(job.progress, t) || stateName(job.state),
        example: job.id === example.id } : null,
      entries, downloading, selectedCount: selected.length, imageCount: gallery.availableImages(entries).length,
      qualityOpen,
      failure: job?.error ? message(job.error) : '',
      ...(changed ? { denied: false, systemDenied: false, error: '' } : {}),
    })
    this.loadPreviews()
  },
  loadPreviews() {
    if (!this.visible || !this.currentId) return
    const id = this.currentId
    const { previews } = this.memory.get(id)
    for (const entry of this.data.entries) {
      if (this.activePreviews >= 3) break
      if (!entry.preview || previews.has(entry.n)) continue
      previews.set(entry.n, null)
      this.activePreviews++
      this.api.preview(id, entry.n).catch(() => '').then(src => {
        this.activePreviews--
        previews.set(entry.n, src)
        if (this.visible && this.currentId === id) this.updatePreview(entry.n, src)
        this.loadPreviews()
      })
    }
  },
  updatePreview(n, src) {
    const index = this.data.entries.findIndex(e => e.n === n)
    if (index < 0) return
    this.setData({ ['entries[' + index + '].src']: src, ['entries[' + index + '].previewFailed']: !src })
  },
  previewError(e) {
    const { index, key } = e.currentTarget.dataset
    const item = this.data.entries[index]
    if (!item || item.key !== key) return
    this.memory.get(this.currentId).previews.set(item.n, '')
    this.updatePreview(item.n, '')
  },
  retry() {
    const memory = this.memory.get(this.currentId)
    if (memory) {
      for (const [n, src] of memory.previews) if (src === '') memory.previews.delete(n)
      this.loadPreviews()
    }
    return this.refresh()
  },
  async tapEntry(e) {
    const { index, key } = e.currentTarget.dataset
    const item = this.data.entries[index]
    if (!item || (key && key !== item.key) || item.pending || item.saved ||
        this.data.qualityOpen || this.data.busy || this.data.saving) return
    if (item.ready) {
      const saved = await this.saveFiles([item])
      if (saved && item.kind === 'video') {
        await new Promise(resolve => wx.showModal({
          title: t('视频保存成功'), content: t('视频已保存到相册。'), showCancel: false, complete: resolve,
        }))
      }
      return this.finishBatch()
    }
    const { selected } = this.memory.get(this.currentId)
    if (item.selected) selected.delete(item.n)
    else selected.add(item.n)
    this.setData({ ['entries[' + index + '].selected']: !item.selected, selectedCount: selected.size })
  },
  async refresh(attempt = 0) {
    clearTimeout(this.timer)
    const version = ++this.version
    let delay = 0
    let nextAttempt = 0
    try {
      const { jobs } = await this.api.request('GET', '/jobs')
      if (!this.visible || version !== this.version) return
      this.render(jobs)
      this.setData({ syncError: '', authenticated: true })
      this.live.watch(jobs)
      if (jobs.some(j => pending.includes(j.state))) delay = this.live.online() ? 10000 : 1500
      await this.finishBatch()
    } catch (err) {
      if (!this.visible || version !== this.version) return
      // Only retry initial sign-in/list loading, never replay a write.
      if (!this.data.authenticated && err.message === 'domain_not_allowed' && startupRetries[attempt]) {
        delay = startupRetries[attempt]
        nextAttempt = attempt + 1
        this.setData({ syncError: '' })
        return
      }
      if (err.retryable !== false && err.message !== 'missing_server') delay = 5000
      this.setData({ syncError: message(err.message),
        ...(['login_failed', 'unauthorized'].includes(err.message) ? { authenticated: false } : {}) })
    } finally {
      if (this.visible && version === this.version && delay) this.timer = setTimeout(() => this.refresh(nextAttempt), delay)
    }
  },
  submit() { return this.resolveLink(shareLink(this.data.text)) },
  async resolveLink(text) {
    if (this.readAttempt || !this.visible || !this.data.authenticated || this.data.busy || this.data.saving || this.data.qualityOpen) return
    if (!text) return this.setData({ error: message('invalid_link') })
    if (text === example.url) {
      if (this.data.downloading) return
      this.touchTool()
      this.pendingRequest = null
      this.setData({ text, overseas: false, error: '', focus: false })
      if (this.currentId !== example.id) this.showExample()
      return
    }
    this.pendingRequest = this.pendingRequest || Date.now().toString(36) + '-' + Math.random().toString(36).slice(2)
    const data = { text, requestId: this.pendingRequest }
    if (this.data.overseas) data.overseasConsent = true
    const attempt = {}
    this.readAttempt = attempt
    this.setData({ busy: true, reading: true, error: '' })
    try {
      const job = await this.api.request('POST', '/jobs', data)
      if (this.unloaded || this.readAttempt !== attempt) return
      this.pendingRequest = null
      attempt.id = job.id
      if (!this.memory.has(job.id)) this.memory.set(job.id, gallery.session())
      this.memory.get(job.id).platform = platform(text)
      this.setData({ busy: false })
      await this.acceptJob(job)
    } catch (err) {
      if (this.unloaded || this.readAttempt !== attempt) return
      this.releaseRead()
      // A new server route requires a fresh tap on the inline action.
      if (err.message === 'overseas_confirmation_required' && !data.overseasConsent) {
        if (this.visible && this.pendingRequest === data.requestId) this.setData({ overseas: true })
      } else this.setData({ error: message(err.message) })
    }
  },
  prepare() {
    const selected = this.data.entries.filter(e => e.selected)
    if (!selected.length || this.data.busy || this.data.saving || this.data.downloading || this.data.qualityOpen) return
    if (this.currentId === example.id) {
      this.showExample(true)
      return this.saveImages()
    }
    if (selected.some(e => e.kind === 'video')) {
      const qualities = qualityOptions(this.tasks.get(this.currentId), selected.map(e => e.n), this.data.l.best)
      this.setData({ qualityOpen: true, quality: 0, qualities })
      return
    }
    return this.download(selected, '')
  },
  chooseQuality(e) {
    const quality = Number(e.detail.value)
    if (this.data.qualityOpen && this.data.qualities[quality]) this.setData({ quality })
  },
  cancelQuality() { this.setData({ qualityOpen: false, quality: 0 }) },
  confirmQuality() {
    if (!this.data.qualityOpen) return
    const quality = this.data.qualities[this.data.quality].value
    this.cancelQuality()
    return this.download(this.data.entries.filter(e => e.selected), quality)
  },
  async download(selected, quality) {
    if (!selected.length || this.data.busy || this.data.saving || this.data.downloading) return
    const entries = selected.map(e => e.n)
    this.setData({ busy: true, error: '' })
    try {
      const job = await this.api.request('POST', '/jobs/' + this.currentId + '/download', { entries, quality })
      if (this.unloaded) return
      const memory = this.memory.get(job.id)
      for (const n of entries) memory?.selected.delete(n)
      await this.acceptJob(job, selected)
    } catch (err) { this.setData({ error: message(err.message) }) }
    finally { if (!this.unloaded) this.setData({ busy: false }) }
  },
  async acceptJob(job, selected) {
    this.version++
    this.currentId = job.id
    this.pendingBatch = this.visible ? selected : null
    this.setData({ denied: false, systemDenied: false, qualityOpen: false })
    this.render([job, ...Array.from(this.tasks.values()).filter(j => j.id !== job.id)])
    await this.refresh()
  },
  saveImages() {
    if (this.data.busy || this.data.downloading || this.data.qualityOpen) return
    return this.saveImageBatch(gallery.availableImages(this.data.entries))
  },
  finishBatch() {
    // A previous file can still be in the native album dialog when a batch finishes.
    if (!this.pendingBatch || this.data.downloading || this.data.saving || !this.visible) return
    const batch = this.pendingBatch
    this.pendingBatch = null
    const images = new Set(batch.filter(e => e.kind === 'image').map(e => e.n))
    if (!images.size) {
      if (batch.every(e => this.data.entries.some(card => card.key === e.key && card.ready && !card.saved))) {
        wx.showToast({ title: t('视频已就绪，点击卡片保存'), icon: 'none' })
      }
      return
    }
    // Keep the original selection count even if some downloads failed.
    const entries = gallery.availableImages(this.data.entries).filter(item => images.has(item.n))
    return this.saveImageBatch(entries, images.size)
  },
  async saveImageBatch(entries, total = entries.length) {
    if (!total || !this.visible || this.data.saving) return
    const id = this.currentId
    const { saved } = this.memory.get(id)
    await this.saveFiles(entries)
    if (!this.visible || this.currentId !== id) return
    const count = entries.filter(item => saved.has(item.n)).length
    showImageResult(total, count, entries.length ? this.data.error : this.data.failure)
  },
  markSaved(n) {
    const entries = this.data.entries
    const index = entries.findIndex(e => e.n === n)
    if (index < 0) return
    this.setData({
      ['entries[' + index + '].saved']: true,
      imageCount: gallery.availableImages(entries).filter(e => e.n !== n).length,
    })
  },
  async saveFiles(entries) {
    if (!entries.length || this.data.saving) return
    const id = this.currentId
    const { saved } = this.memory.get(id)
    const savingVideo = entries[0].kind === 'video' ? entries[0].key : ''
    this.setData({ saving: this.data.l.saving, savingVideo, error: '', denied: false, systemDenied: false })
    try {
      await album.authorize(wx)
      await this.writeFiles(id, entries, saved)
      return this.visible && this.currentId === id && saved.has(entries[0].n)
    } catch (err) {
      this.pendingBatch = null
      if (this.unloaded || this.currentId !== id) return
      const code = album.reason(wx, err)
      const diagnostics = []
      if (code === 'privacy_missing' && err.method) diagnostics.push(err.method)
      if (Number.isInteger(err.errno)) diagnostics.push(err.errno)
      const detail = diagnostics.length ? ' (' + diagnostics.join(' · ') + ')' : ''
      this.setData({ denied: code === 'album_denied', systemDenied: code === 'system_denied', error: message(code) + detail })
    } finally {
      this.keepAwake(false)
      if (!this.unloaded) this.setData({ saving: '', savingVideo: '' })
    }
  },
  async writeFiles(id, entries, saved) {
    let firstError
    for (const [i, item] of entries.entries()) {
      if (this.unloaded || this.currentId !== id || (!this.visible && item.kind !== 'video')) break
      if (saved.has(item.n)) continue
      if (item.kind === 'image') this.setData({ saving: this.data.l.saving + ' ' + (i + 1) + '/' + entries.length })
      try {
        await this.api.save(id, item.fileIndex, item.kind, item.mime, item.kind === 'video' ? {
          foreground: () => this.awaitVideoPage(id),
          progress: percent => {
            if (this.unloaded || this.currentId !== id) return
            const saving = percent < 100 ? t('传输中 {percent}%').replace('{percent}', percent) : this.data.l.saving
            this.setData({ saving })
          },
        } : undefined)
      } catch (error) {
        if (!album.fileFailure(album.reason(wx, error))) throw error
        firstError = firstError || error
        continue
      }
      saved.add(item.n)
      if (this.visible && this.currentId === id) this.markSaved(item.n)
    }
    if (firstError) throw firstError
  },
  openSystemSettings() {
    if (!wx.openAppAuthorizeSetting) return this.setData({ error: message('system_denied') })
    wx.openAppAuthorizeSetting({ fail: () => this.setData({ error: message('system_denied') }) })
  },
  settingsChanged(e) {
    if (e.detail.authSetting?.['scope.writePhotosAlbum']) this.setData({ denied: false, error: '' })
  },
  privacy() {
    if (!wx.openPrivacyContract) return this.setData({ error: message('upgrade') })
    wx.openPrivacyContract({ fail: () => this.setData({ error: t('隐私保护指引暂不可用') }) })
  },
})
