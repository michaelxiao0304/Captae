const { t } = require('../../lib/i18n')

function labels() {
  return {
    pay: t('支付 ¥0.50 并查看内容'), checkPayment: t('已付款？查询结果'),
    loggingIn: t('正在微信自动登录'), loggedIn: t('已通过微信登录'),
    fee: t('确认有素材后需支付 ¥0.50，与是否下载无关；无素材不收费。'),
    free: t('当前免费使用'), paymentInfo: t('已发现可下载内容，支付后展示素材。'),
    title: t('多媒体助手'), placeholder: t('粘贴帖子分享链接或整段分享文案'),
    platforms: t('支持 B 站、X、Instagram、小红书、Threads 和 TikTok'),
    resolve: t('读取链接'), jobs: t('最近的任务'), get: t('准备文件'), save: t('保存到相册'),
    all: t('全部素材'), best: t('最高可用'), image: t('图片'), video: t('视频'),
    entry: t('选择内容'), quality: t('清晰度'), retry: t('重试'), settings: t('打开相册权限设置'),
    privacy: t('隐私保护指引'), saving: t('正在保存'), saved: t('已保存到相册'),
  }
}
function stateName(state) {
  return {
    probe_queued: t('等待读取'), probing: t('正在读取帖子'), select: t('可以选择内容'),
    download_queued: t('等待下载'), downloading: t('服务器正在准备文件'),
    payment_required: t('待支付 ¥0.50'), ready: t('可以保存到相册'), failed: t('下载失败'),
  }[state]
}
function message(code) {
  const names = { payment_unavailable: t('微信支付尚未开通，请稍后使用或联系提供方。'),
    payment_pending: t('支付结果确认中，请点击查询结果，不要重复创建任务。'),
    payment_cancelled: t('已取消支付，内容尚未解锁。'), payment_failed: t('支付未完成，请重试。'),
    payment_expired: t('支付订单已超时，请重新读取链接。'),
    https_required: t('收费模式需要有效的 HTTPS 服务地址。'),
    need_login: t('来源平台要求登录'), need_verify: t('来源平台要求验证'), drm: t('内容受 DRM 保护'),
    unsupported: t('暂时不支持这个分享链接'), no_media: t('未发现可下载的图片、动图或视频，请尝试其他链接。'),
    invalid_link: t('请粘贴完整的分享链接'), unsupported_media: t('暂时无法保存这种媒体格式'),
    too_large: t('素材超过大小或数量上限'), rate_limited: t('请求过于频繁，请稍后再试'),
    missing_server: t('请先配置服务端地址'), login_failed: t('微信登录失败，请重试'),
    device_server_required: t('当前 IP 服务地址仅供电脑调试，手机端需配置 HTTPS 域名'),
    domain_not_allowed: t('服务域名尚未在微信后台登记，请联系维护者'),
    tls_error: t('服务器安全连接失败，请联系维护者检查 HTTPS 证书'),
    invalid_response: t('服务入口返回异常，请联系维护者检查域名接入'),
    wechat_unavailable: t('暂时无法连接微信服务，请稍后重试'),
    request_failed: t('服务请求失败，请稍后重试'), save_failed: t('保存到相册失败，请重试'),
    geo: t('内容有地区限制'), unavailable: t('帖子不可用'), interrupted: t('服务重启，请重新读取链接'),
    blocked: t('来源平台拒绝了请求'), timeout: t('读取超时，请重试'),
    not_found: t('任务已过期，请重新读取链接'), live: t('暂不支持正在直播的内容'),
    network: t('网络连接失败，请重试'), busy: t('下载服务繁忙，请稍后再试'),
  }
  return names[code] || t('操作未完成，请稍后重试')
}
const pending = ['probe_queued', 'probing', 'download_queued', 'downloading']
function displayJob(job) {
  const items = job.state === 'select' ? job.entries : job.state === 'ready' ? job.files : null
  if (['select', 'ready'].includes(job.state) && !(items || []).some(item => ['image', 'video'].includes(item.kind))) {
    return { ...job, state: 'failed', error: 'no_media', entries: [], qualities: [], files: [] }
  }
  return job
}

Page({
  data: { text: '', jobs: [], current: null, entries: [], qualities: [], entry: 0, quality: 0,
    authenticated: false, charging: false, busy: false, error: '', saving: '', saved: false, denied: false },
  onLoad() {
    this.setData({ l: labels() })
    wx.setNavigationBarTitle({ title: this.data.l.title })
    this.api = getApp().api
  },
  onShow() { this.visible = true; this.refresh() },
  onHide() { this.visible = false; clearTimeout(this.timer) },
  onUnload() { this.onHide() },
  input(e) { this.pendingRequest = null; this.setData({ text: e.detail.value }) },
  chooseEntry(e) { this.setData({ entry: Number(e.detail.value) }) },
  chooseQuality(e) { this.setData({ quality: Number(e.detail.value) }) },
  selectJob(e) {
    this.currentId = e.currentTarget.dataset.id
    this.render(this.data.jobs)
  },
  render(jobs) {
    const list = jobs.map(displayJob).map(j => ({ ...j, label: j.error === 'no_media' ? message(j.error) : stateName(j.state) }))
    const current = list.find(j => j.id === this.currentId) || list[0] || null
    const entries = []
    const qualities = [{ label: this.data.l.best, value: '' }]
    if (current && current.state === 'select') {
      if (current.album) entries.push({ n: 0, label: this.data.l.all })
      for (const e of current.entries || []) {
        if (!['image', 'video'].includes(e.kind)) continue
        const type = e.kind === 'image' ? this.data.l.image : this.data.l.video
        entries.push({ n: e.n, label: e.title || (type + ' ' + e.n) })
      }
      for (const q of current.qualities || []) {
        const size = q.bytes ? ' · ' + Math.round(q.bytes / 1048576) + ' MB' : ''
        qualities.push({ label: q.label + size, value: q.label })
      }
    }
    const changed = (current && current.id) !== (this.data.current && this.data.current.id)
    this.currentId = current && current.id
    this.setData({ jobs: list, current, entries, qualities, failure: current && current.error ? message(current.error) : '',
      ...(changed ? { entry: 0, quality: 0, saved: false, denied: false } : {}) })
  },
  async refresh() {
    clearTimeout(this.timer)
    const version = this.version = (this.version || 0) + 1
    let delay = 0
    try {
      const { jobs, billing } = await this.api.request('GET', '/jobs')
      if (this.visible && version === this.version) { this.render(jobs); this.setData({ syncError: '', authenticated: true, ...(billing ? { charging: billing.enabled } : {}) }) }
      if (jobs.some(j => pending.includes(j.state))) delay = 1500
    } catch (err) {
      if (err.retryable !== false && err.message !== 'missing_server') delay = 5000
      if (this.visible && version === this.version) this.setData({ syncError: message(err.message) })
    } finally {
      if (this.visible && version === this.version && delay) {
        this.timer = setTimeout(() => this.refresh(), delay)
      }
    }
  },
  async submit() {
    if (!this.data.authenticated || !this.data.text.trim() || this.data.busy) return
    this.pendingRequest = this.pendingRequest || Date.now().toString(36) + '-' + Math.random().toString(36).slice(2)
    await this.action('/jobs', { text: this.data.text, requestId: this.pendingRequest }, true)
  },
  async pay() {
    if (this.data.busy || this.data.current?.state !== 'payment_required') return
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
  async prepare() {
    if (this.data.current?.state !== 'select' || !this.data.entries.length || this.data.busy) return
    const choice = this.data.entries[this.data.entry]
    await this.action('/jobs/' + this.currentId + '/download',
      { entry: choice ? choice.n : 0, quality: this.data.qualities[this.data.quality].value }, false)
  },
  async action(path, data, reset) {
    this.setData({ busy: true, error: '' })
    try {
      const job = await this.api.request('POST', path, data)
      this.currentId = job.id
      this.render([job, ...this.data.jobs.filter(j => j.id !== job.id)])
      if (reset) this.pendingRequest = null
      await this.refresh()
    } catch (err) { this.setData({ error: message(err.message) }) }
    finally { this.setData({ busy: false }) }
  },
  async save() {
    const job = this.data.current
    if (!job || job.state !== 'ready' || !job.files?.length || this.data.saving) return
    this.setData({ saving: this.data.l.saving, error: '', denied: false, saved: false })
    try {
      if (wx.requirePrivacyAuthorize) await new Promise((success, fail) => wx.requirePrivacyAuthorize({ success, fail }))
      // Remember successful entries during a partial save so retry does not duplicate them.
      this.savedIndices = this.savedIndices || {}
      const done = this.savedIndices[job.id] || (this.savedIndices[job.id] = {})
      for (let i = 0; i < job.files.length; i++) {
        if (!['image', 'video'].includes(job.files[i].kind)) continue
        if (done[i]) continue
        this.setData({ saving: this.data.l.saving + ' ' + (i + 1) + '/' + job.files.length })
        await this.api.save(job.id, i, job.files[i].kind)
        done[i] = true
      }
      this.setData({ saved: this.currentId === job.id })
    } catch (err) {
      const denied = /auth deny|auth denied|authorize:fail|permission denied/i.test(err.errMsg || '')
      this.setData({ denied, error: denied ? this.data.l.settings : message(err.message) })
    } finally { this.setData({ saving: '' }) }
  },
  privacy() { wx.openPrivacyContract({ fail: () => this.setData({ error: t('隐私保护指引暂不可用') }) }) },
})
