const gallery = require('../../lib/gallery')
const album = require('../../lib/album')
const { t } = require('../../lib/i18n')

function labels() {
  return {
    pay: t('支付 ¥0.50 并查看内容'), checkPayment: t('已付款？查询结果'),
    loggingIn: t('正在微信自动登录'),
    fee: t('确认有素材后需支付 ¥0.50，与是否下载无关；无素材不收费。'),
    paymentInfo: t('已发现可下载内容，支付后展示素材。'),
    title: t('多媒体助手'), placeholder: t('粘贴帖子分享链接或整段分享文案'),
    platforms: t('支持 B 站、X、Instagram、小红书、抖音、微博图片、Threads 和 TikTok'),
    rights: t('请仅保存自己创作或已获授权的公开内容。'),
    notice: t('微信用户标识用于登录和区分个人任务。提交时只发送链接，保存时才请求相册写入权限。'),
    agree: t('同意并读取链接'), feedback: t('问题与侵权反馈'), about: t('关于'),
    unavailable: t('付费服务暂不可用，暂时无法读取新链接。'),
    link: t('分享链接'), clear: t('清空'), resolve: t('读取链接'), jobs: t('最近的任务'), refresh: t('刷新'),
    get: t('下载所选素材'), best: t('自动选择'), image: t('图片'), video: t('视频'),
    frame: t('视频首帧'), cover: t('视频封面'), loading: t('加载预览中'), noPreview: t('预览暂不可用'),
    guide: t('点击缩略图可多选。图片按原图保存到相册，视频选好清晰度后可单独保存。'),
    choose: t('点击选择'), selected: t('已选择'), waiting: t('正在下载'), again: t('下载失败，可重新选择'),
    ready: t('已下载 · 点击保存'), batch: t('批量保存图片'), saved: t('已保存到相册'),
    qualityTitle: t('选择下载清晰度'), quality: t('清晰度'), cancel: t('取消'), start: t('开始下载'),
    auto: t('当前视频仅支持自动选择清晰度。'), retry: t('重试'), settings: t('打开相册权限设置'),
    systemSettings: t('打开手机设置'),
    privacy: t('隐私保护指引'), saving: t('正在保存'), limits: t('文件保留约 1 小时，每个任务最多 48 项、合计 190 MiB。'),
  }
}
function stateName(state) {
  return {
    probe_queued: t('等待读取'), probing: t('正在读取帖子'), select: t('可以选择内容'),
    download_queued: t('等待下载'), downloading: t('服务器正在准备文件'),
    payment_required: t('待支付 ¥0.50'), ready: t('文件已就绪'), failed: t('下载失败'),
  }[state]
}
function message(code) {
  const names = {
    conflict: t('任务已变化，请刷新后重试。'), bad_selection: t('请重新选择素材或清晰度。'),
    payment_unavailable: t('微信支付尚未开通，请稍后使用或联系提供方。'),
    payment_pending: t('支付结果确认中，请点击查询结果，不要重复创建任务。'),
    payment_cancelled: t('已取消支付，内容尚未解锁。'), payment_failed: t('支付未完成，请重试。'),
    payment_expired: t('支付订单已超时，请重新读取链接。'),
    https_required: t('收费模式需要有效的 HTTPS 服务地址。'),
    need_login: t('来源平台要求登录'), need_verify: t('来源平台要求验证'), drm: t('内容受 DRM 保护'),
    unsupported: t('暂时不支持这个分享链接'), no_media: t('未发现可下载的图片、动图或视频，请尝试其他链接。'),
    xhs_images_unavailable: t('未能从小红书分享页读取到可下载的图片或视频。请确认笔记可公开访问，重新复制分享链接后再试。'),
    invalid_link: t('请粘贴完整的分享链接'), unsupported_media: t('暂时无法保存这种媒体格式'),
    too_large: t('素材超过大小或数量上限'), rate_limited: t('请求过于频繁，请稍后再试'),
    missing_server: t('请先配置服务端地址'), login_failed: t('微信登录失败，请重试'),
    device_server_required: t('当前 IP 服务地址仅供电脑调试，手机端需配置 HTTPS 域名'),
    domain_not_allowed: t('微信未通过服务域名校验，请重新打开小程序或稍后重试。'),
    tls_error: t('服务器安全连接失败，请联系维护者检查 HTTPS 证书'),
    invalid_response: t('服务入口返回异常，请联系维护者检查域名接入'),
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

// Only the first shared URL leaves the device. The server still decides the route.
function shareLink(text) {
  return text.match(/https?:\/\/[^\s<>"【】「」，。！？、]+/)?.[0] || ''
}
function usesAWS(link) {
  return /^https?:\/\/(?:www\.)?(?:x\.com|twitter\.com|instagram\.com|threads\.(?:com|net)|(?:(?:vt|vm)\.)?tiktok\.com)\//i.test(link)
}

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
    text: '', overseas: false, focus: false, jobs: [], current: null, entries: [], selectedCount: 0, imageCount: 0,
    qualities: [], quality: 0, qualityOpen: false, downloading: false, failure: '', syncError: '',
    authenticated: false, charging: false, paymentBlocked: false, busy: false, error: '', saving: '', saved: false,
    denied: false, systemDenied: false, reading: false,
  },
  onLoad() {
    this.setData({ l: labels() })
    wx.setNavigationBarTitle({ title: this.data.l.title })
    this.api = getApp().api
    this.tasks = new Map()
    this.memory = new Map()
    this.activePreviews = 0
    this.version = 0
  },
  onShow() { this.visible = true; return this.refresh() },
  onHide() {
    this.visible = false
    this.version++
    this.lastShown = null
    this.autoImages = null
    clearTimeout(this.timer)
  },
  onUnload() { this.onHide(); this.unloaded = true },
  input(e) {
    const text = e.detail.value
    this.pendingRequest = null
    if (!text.trim()) this.releaseRead()
    this.setData({ text, overseas: usesAWS(shareLink(text)) })
  },
  blur() { this.setData({ focus: false }) },
  clearInput() {
    this.pendingRequest = null
    this.releaseRead()
    this.setData({ text: '', overseas: false, focus: true, error: '' })
  },
  releaseRead() {
    if (!this.readAttempt) return
    // Only the creation POST owns busy. A later download or payment can own it instead.
    const creating = !this.readAttempt.id
    this.readAttempt = null
    this.setData({ reading: false, ...(creating ? { busy: false } : {}) })
  },
  selectJob(e) {
    const id = e.currentTarget.dataset.id
    if (this.data.busy || this.data.saving || this.data.qualityOpen || !this.tasks.has(id)) return
    this.showTask(this.tasks.get(id))
  },
  render(jobs) {
    const list = jobs.map(gallery.displayJob)
    this.tasks = new Map(list.map(job => [job.id, job]))
    if (this.readAttempt?.id) {
      const state = this.tasks.get(this.readAttempt.id)?.state
      if (state !== 'probe_queued' && state !== 'probing') this.releaseRead()
    }
    for (const id of this.memory.keys()) if (!this.tasks.has(id)) this.memory.delete(id)
    // Keep the history small. Previews and file receipts belong to the active gallery only.
    this.setData({ jobs: list.map(job => ({
      id: job.id, title: job.title || '', label: job.error === 'no_media' ? message(job.error) : stateName(job.state),
    })) })
    this.showTask(this.tasks.get(this.currentId) || list[0])
  },
  showTask(job) {
    const snapshot = JSON.stringify(job || null)
    if (snapshot === this.lastShown) return
    this.lastShown = snapshot
    const changed = this.currentId !== job?.id
    if (changed) this.autoImages = null
    this.currentId = job?.id
    if (job && !this.memory.has(job.id)) this.memory.set(job.id, gallery.session())
    const memory = this.memory.get(this.currentId)
    const entries = job ? gallery.cards(job, memory, this.data.l) : []
    const selected = entries.filter(e => e.selected)
    if (memory) memory.selected = new Set(selected.map(e => e.n))
    const qualities = gallery.qualityOptions(job, this.data.l.best)
    const downloading = gallery.downloading(job?.state)
    const qualityOpen = this.data.qualityOpen && !changed && !downloading && selected.some(e => e.kind === 'video')
    this.setData({
      current: job ? { id: job.id, state: job.state, title: job.title || '', label: stateName(job.state) } : null,
      entries, downloading, selectedCount: selected.length, imageCount: gallery.availableImages(entries).length,
      saved: entries.length > 0 && entries.every(e => e.saved),
      qualities, qualityOpen, quality: qualityOpen && qualities[this.data.quality] ? this.data.quality : 0,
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
      await this.saveFiles([item])
      return this.savePendingImages()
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
      const { jobs, billing } = await this.api.request('GET', '/jobs')
      if (!this.visible || version !== this.version) return
      this.render(jobs)
      this.setData({ syncError: '', authenticated: true, ...(billing ? {
        charging: billing.enabled, paymentBlocked: billing.enabled && !billing.paymentReady,
      } : {}) })
      if (jobs.some(j => pending.includes(j.state))) delay = 1500
      await this.savePendingImages()
    } catch (err) {
      if (!this.visible || version !== this.version) return
      // Only retry initial sign-in/list loading, never replay a write or payment.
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
  async submit() {
    if (this.readAttempt || !this.visible || !this.data.authenticated || this.data.paymentBlocked || this.data.busy || this.data.saving || this.data.qualityOpen) return
    const text = shareLink(this.data.text)
    if (!text) return this.setData({ error: message('invalid_link') })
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
  async pay() {
    if (this.data.busy || this.data.paymentBlocked || this.data.current?.state !== 'payment_required') return
    this.setData({ busy: true, error: '' })
    try { await this.api.pay(this.currentId); await this.refresh() }
    catch (err) { this.setData({ error: message(err.message) }) }
    finally { this.setData({ busy: false }) }
  },
  async checkPayment() {
    if (this.data.busy) return
    this.setData({ busy: true, error: '' })
    try {
      const result = await this.api.request('POST', '/jobs/' + this.currentId + '/payment-status', {})
      if (!result.paid) this.setData({ error: message('payment_pending') })
      await this.refresh()
    } catch (err) { this.setData({ error: message(err.message) }) }
    finally { this.setData({ busy: false }) }
  },
  prepare() {
    const selected = this.data.entries.filter(e => e.selected)
    if (!selected.length || this.data.busy || this.data.saving || this.data.downloading || this.data.qualityOpen) return
    if (selected.some(e => e.kind === 'video')) {
      this.setData({ qualityOpen: true, quality: 0 })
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
    const images = selected.filter(e => e.kind === 'image').map(e => e.n)
    this.setData({ busy: true, error: '' })
    try {
      const job = await this.api.request('POST', '/jobs/' + this.currentId + '/download', { entries, quality })
      if (this.unloaded) return
      const memory = this.memory.get(job.id)
      for (const n of entries) memory?.selected.delete(n)
      await this.acceptJob(job, images)
    } catch (err) { this.setData({ error: message(err.message) }) }
    finally { if (!this.unloaded) this.setData({ busy: false }) }
  },
  async acceptJob(job, images) {
    this.version++
    this.currentId = job.id
    this.autoImages = this.visible && images?.length ? new Set(images) : null
    this.setData({ denied: false, systemDenied: false, qualityOpen: false })
    this.render([job, ...Array.from(this.tasks.values()).filter(j => j.id !== job.id)])
    await this.refresh()
  },
  saveImages() {
    if (this.data.busy || this.data.downloading || this.data.qualityOpen) return
    return this.saveImageBatch(gallery.availableImages(this.data.entries))
  },
  savePendingImages() {
    // A previous file can still be in the native album dialog when a batch finishes.
    if (!this.autoImages || this.data.downloading || this.data.saving || !this.visible) return
    const batch = this.autoImages
    this.autoImages = null
    // Keep the original selection count even if some downloads failed.
    const entries = gallery.availableImages(this.data.entries).filter(item => batch.has(item.n))
    return this.saveImageBatch(entries, batch.size)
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
      saved: entries.every(e => e.n === n || e.saved),
    })
  },
  async saveFiles(entries) {
    if (!entries.length || this.data.saving) return
    const id = this.currentId
    const { saved } = this.memory.get(id)
    this.setData({ saving: this.data.l.saving, error: '', denied: false, systemDenied: false })
    try {
      await album.authorize(wx)
      await this.writeFiles(id, entries, saved)
    } catch (err) {
      this.autoImages = null
      if (this.unloaded || this.currentId !== id) return
      const code = album.reason(wx, err)
      const diagnostics = []
      if (code === 'privacy_missing' && err.method) diagnostics.push(err.method)
      if (Number.isInteger(err.errno)) diagnostics.push(err.errno)
      const detail = diagnostics.length ? ' (' + diagnostics.join(' · ') + ')' : ''
      this.setData({ denied: code === 'album_denied', systemDenied: code === 'system_denied', error: message(code) + detail })
    } finally { if (!this.unloaded) this.setData({ saving: '' }) }
  },
  async writeFiles(id, entries, saved) {
    let firstError
    for (const [i, item] of entries.entries()) {
      if (!this.visible || this.currentId !== id) break
      if (saved.has(item.n)) continue
      this.setData({ saving: this.data.l.saving + ' ' + (i + 1) + '/' + entries.length })
      try {
        await this.api.save(id, item.fileIndex, item.kind, item.mime)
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
