import { t, translatePage } from './i18n.js'
import { isMobile, canShareFiles, shareFile } from './save.js'
translatePage()
const $ = id => document.getElementById(id)
const pending = new Set(['probe_queued', 'probing', 'download_queued', 'downloading'])
const states = { probe_queued: t('等待读取'), probing: t('正在读取帖子'), select: t('可以选择内容'),
  download_queued: t('等待下载'), downloading: t('正在准备文件'), ready: t('文件已就绪'), failed: t('下载失败') }
const errors = { token_required: t('请填写提供方发放的单次 token。'), token_invalid: t('token 无效、已消耗、正在使用或已绑定其他浏览器。'),
  https_required: t('收费模式需要通过 HTTPS 地址访问，请联系提供方。'), need_login: t('来源平台要求登录，暂时无法获取这条内容。'),
  need_verify: t('来源平台要求验证，请稍后重试。'), blocked: t('来源平台拒绝了请求，请尝试其他公开链接。'),
  unsupported: t('暂时无法解析这个链接，可能受来源平台限制。'), unavailable: t('帖子已失效或不可访问。'),
  invalid_link: t('请粘贴完整的分享链接。'), no_media: t('未发现可下载的图片、动图或视频，请尝试其他链接。'),
  too_large: t('素材超过 48 项或 190 MiB 上限。'), rate_limited: t('请求过于频繁，请稍后重试。'),
  busy: t('服务繁忙，请稍后重试。'), timeout: t('处理超时，请重试。'), network: t('网络连接失败，请重试。'),
  not_found: t('任务已过期，请重新读取链接。'), unauthorized: t('会话已过期，请刷新页面。'),
  forbidden: t('当前访问地址未启用，请使用提供的网页地址。'),
  interrupted: t('服务已重启，请重新读取链接。'), unsupported_media: t('暂时无法处理这种媒体格式。'),
  live: t('暂不支持正在直播的内容。'), geo: t('内容有地区限制。'), drm: t('内容受 DRM 保护。') }
let jobs = [], currentId = '', rendered = '', timer, session, requestId, syncing = false, revision = 0, resync = false
const mobile = isMobile(navigator), selections = new Map()
let preparing = false, closeSheet = () => {}
function message(error) { return errors[error.message || error] || t('操作未完成，请稍后重试。') }
function displayJob(job) {
  if (!job) return job
  const items = job.state === 'select' ? job.entries : job.state === 'ready' ? job.files : null
  if (['select', 'ready'].includes(job.state) && !items?.some(item => ['image', 'video'].includes(item.kind))) {
    return { ...job, state: 'failed', error: 'no_media', entries: [], qualities: [], files: [] }
  }
  return job
}
function showError(error) { $('error').textContent = error ? message(error) : ''; $('error').hidden = !error }
function element(tag, text, className) {
  const node = document.createElement(tag)
  if (text) node.textContent = text
  if (className) node.className = className
  return node
}
async function send(method, path, data) {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), 25000)
  try {
    const response = await fetch('./api' + path, { method, credentials: 'same-origin', signal: controller.signal,
      headers: { 'Content-Type': 'application/json', 'X-Captae-Request': '1' }, body: data === undefined ? undefined : JSON.stringify(data) })
    let body
    try { body = await response.json() } catch { throw new Error('network') }
    return { response, body }
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('timeout')
    if (error instanceof TypeError) throw new Error('network')
    throw error
  }
  finally { clearTimeout(timeout) }
}
function identify() {
  if (!session) session = send('POST', '/session', {}).then(({ response, body }) => {
    if (!response.ok) throw new Error(body.error || 'network')
  }).catch(error => { session = null; throw error })
  return session
}
async function api(method, path, data) {
  await identify()
  let result = await send(method, path, data)
  if (result.response.status === 401) { session = null; await identify(); result = await send(method, path, data) }
  if (!result.response.ok) throw new Error(result.body.error || 'network')
  return result.body
}
function history() {
  $('history').replaceChildren()
  if (!jobs.length) { $('history').append(element('p', t('暂无任务，粘贴链接开始。'), 'muted')); return }
  for (const job of jobs.map(displayJob)) {
    const button = element('button', '', 'job' + (job.id === currentId ? ' active' : ''))
    button.append(element('span', job.title || t('新任务'), 'job-title'), element('span', job.error === 'no_media' ? message(job.error) : states[job.state], 'job-state'))
    button.onclick = () => { currentId = job.id; history(); render() }
    $('history').append(button)
  }
}
function downloadLink(job, index, title) {
  const link = element('a', title, 'download')
  link.href = './api/jobs/' + job.id + (index === 'archive' ? '/archive' : '/files/' + index)
  link.download = ''
  return link
}

function sheet(title) {
  closeSheet()
  $('sheet-title').textContent = title
  $('sheet-body').replaceChildren()
  closeSheet = () => {}
  if (!$('sheet').open) $('sheet').showModal()
  return $('sheet-body')
}
$('close-sheet').onclick = () => $('sheet').close()
$('sheet').addEventListener('close', () => { closeSheet(); closeSheet = () => {} })

async function prepare(job, entry, quality) {
  if (preparing) return
  preparing = true; showError(null)
  document.querySelectorAll('[data-prepare]').forEach(button => { button.disabled = true })
  try {
    const updated = await api('POST', '/jobs/' + job.id + '/download', { entry, quality })
    revision++
    jobs = jobs.map(j => j.id === updated.id ? updated : j)
    $('sheet').close(); rendered = ''; render(); await refresh()
  } catch (error) { showError(error); $('sheet').close() }
  finally { preparing = false; rendered = ''; render() }
}

function chooseDownload(job, entry) {
  const selected = (job.entries || []).filter(e => !entry || e.n === entry)
  if (selected.length && selected.every(e => e.kind === 'image')) return prepare(job, entry, '')
  const body = sheet(t('选择下载清晰度'))
  const label = element('label', t('清晰度')), quality = element('select')
  label.htmlFor = quality.id = 'quality'
  for (const [value, text] of [['', t('自动选择')], ...(job.qualities || []).map(q => [q.label, q.label])]) {
    const option = element('option', text); option.value = value; quality.append(option)
  }
  const button = element('button', t('开始下载'))
  button.dataset.prepare = '1'; button.onclick = () => prepare(job, entry, quality.value)
  body.append(label, quality, element('p', t('仅列出来源平台当前可用的画质。'), 'muted'), button)
  quality.focus()
}

function preview(job, entry, original) {
  const box = element('div', '', 'preview')
  const fallback = element('span', entry.kind === 'video' ? t('视频预览暂不可用') : t('图片预览暂不可用'), 'preview-fallback')
  box.append(fallback)
  if (original || entry.preview) {
    const img = element('img')
    img.alt = entry.kind === 'video' ? (entry.preview === 'frame' ? t('视频首帧') : t('视频封面')) : t('图片预览')
    img.loading = 'lazy'; img.decoding = 'async'
    img.src = original || './api/jobs/' + job.id + '/previews/' + entry.n
    img.onload = () => { fallback.hidden = true }
    img.onerror = () => { img.remove(); fallback.hidden = false }
    box.append(img)
  }
  if (entry.kind === 'video') box.append(element('span', '▶ ' + t('视频'), 'media-badge'))
  return box
}

function saveOnPhone(job, index, file) {
  const body = sheet(t('保存到手机'))
  const url = './api/jobs/' + job.id + '/files/' + index + '?inline=1'
  const controller = new AbortController()
  let active = true, sharedFile
  const media = element(file.kind === 'video' ? 'video' : 'img')
  closeSheet = () => {
    active = false; controller.abort(); sharedFile = null
    if (file.kind === 'video') media.pause()
    media.removeAttribute('src')
    if (file.kind === 'video') media.load()
  }
  media.className = 'save-preview'
  if (file.kind === 'video') { media.controls = true; media.playsInline = true; media.preload = 'metadata' }
  else media.alt = t('长按图片保存')
  media.src = url
  const hint = element('p', file.kind === 'video'
    ? t('打开视频后，使用系统分享菜单选择保存视频；若没有该选项，请先下载文件，再从文件应用保存或导入相册。')
    : t('长按图片，选择存储图像或保存图片。安卓下载的图片是否自动显示在相册，取决于浏览器和系统。'), 'save-hint')
  const actions = element('div', '', 'actions')
  const open = element('a', file.kind === 'video' ? t('打开视频') : t('打开原图'), 'download secondary')
  open.href = url; open.target = '_blank'; open.rel = 'noopener'
  actions.append(open, downloadLink(job, index, t('下载到文件')))
  body.append(media, hint, actions)
  if (!window.isSecureContext || !navigator.share || !navigator.canShare) return
  const button = element('button', t('正在准备系统分享…'))
  button.disabled = true
  const result = element('p', '', 'muted'); result.setAttribute('role', 'status')
  body.append(button, result)
  const timeout = setTimeout(() => controller.abort(), 120000)
  fetch(url, { credentials: 'same-origin', signal: controller.signal }).then(async response => {
    if (!response.ok) throw new Error('network')
    const blob = await response.blob()
    if (!active) return
    sharedFile = new File([blob], 'captae-' + job.id.slice(0, 8) + '-' + file.name, { type: file.mime })
    if (!canShareFiles(navigator, window.isSecureContext, sharedFile)) {
      sharedFile = null; button.remove(); return
    }
    button.textContent = t('打开系统保存菜单'); button.disabled = false
  }).catch(() => { if (active) button.remove() }).finally(() => clearTimeout(timeout))
  button.onclick = () => {
    // No fetch before share: Safari requires this call in a fresh user gesture.
    const sharing = shareFile(navigator, sharedFile)
    button.disabled = true
    sharing.then(status => { if (active) result.textContent = status === 'shared'
      ? t('已交给系统，请在相册中确认保存结果。') : t('已取消，可再次打开系统菜单。')
    }).catch(() => { if (active) result.textContent = t('系统分享不可用，请使用上方的打开或下载按钮。') })
      .finally(() => { if (active) button.disabled = false })
  }
}
function render() {
  const job = displayJob(jobs.find(job => job.id === currentId) || jobs[0])
  currentId = job ? job.id : ''
  const key = JSON.stringify(job || null)
  if (key === rendered) return
  rendered = key
  const root = $('result')
  root.replaceChildren()
  if (!job) {
    const empty = element('div', '', 'empty')
    empty.append(element('div', '↓', 'empty-icon'), element('div', t('文件会出现在这里')), element('small', t('选择素材后，即可下载单个文件或整组打包。')))
    root.append(empty); return
  }
  root.append(element('h2', job.title || t('新任务')))
  root.append(element('div', job.error ? message(job.error) : states[job.state], 'status' + (job.error ? ' fail' : '')))
  if (job.state === 'select') {
    const entries = job.entries.filter(e => ['image', 'video'].includes(e.kind))
    const selected = selections.get(job.id) ?? (job.album ? 0 : entries[0].n)
    const group = element('div', '', 'selection'); group.setAttribute('role', 'radiogroup'); group.setAttribute('aria-label', t('选择内容'))
    group.onkeydown = event => {
      if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return
      const buttons = [...group.querySelectorAll('[role=radio]')], at = buttons.indexOf(document.activeElement)
      if (at < 0) return
      event.preventDefault()
      buttons[(at + (['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : 1) + buttons.length) % buttons.length].click()
    }
    const choose = (n, button) => {
      button.dataset.entry = n; button.setAttribute('role', 'radio')
      button.setAttribute('aria-checked', String(n === selected))
      button.tabIndex = n === selected ? 0 : -1
      button.onclick = () => {
        selections.set(job.id, n); rendered = ''; render()
        root.querySelector('[data-entry="' + n + '"]').focus({ preventScroll: true })
      }
    }
    if (job.album && entries.length > 1) {
      const all = element('button', t('全部素材'), 'secondary all-media'); choose(0, all); group.append(all)
    }
    group.append(element('p', t('点击缩略图选择素材，再点击下载。'), 'muted'))
    const grid = element('div', '', 'files')
    for (const entry of entries) {
      const button = element('button', '', 'media-choice')
      choose(entry.n, button)
      const title = entry.title || (entry.kind === 'image' ? t('图片') : t('视频')) + ' ' + (entry.n || 1)
      button.setAttribute('aria-label', title)
      button.append(preview(job, entry), element('span', title, 'media-title'), element('span', '✓', 'selected-mark'))
      grid.append(button)
    }
    group.append(grid)
    const actions = element('div', '', 'actions'), button = element('button', t('下载所选素材'))
    button.dataset.prepare = '1'; button.disabled = preparing
    button.onclick = () => chooseDownload(job, selected)
    actions.append(button); root.append(group, actions)
  }
  if (job.state === 'ready') {
    if (job.files.length > 1) root.append(downloadLink(job, 'archive', t('整组下载 ZIP')))
    const files = element('div', '', 'files')
    job.files.forEach((file, index) => {
      if (!['image', 'video'].includes(file.kind)) return
      const card = element('article', '', 'file')
      const kind = file.mime === 'image/gif' ? t('动图') : file.kind === 'video' ? t('视频') : t('图片')
      const entry = (job.entries || []).find(e => e.n === file.entry) || { kind: file.kind, n: index + 1 }
      const thumbnail = preview(job, entry, file.kind === 'image' ? './api/jobs/' + job.id + '/files/' + index + '?inline=1' : '')
      const info = element('div', '', 'file-info')
      const save = mobile ? element('button', t('保存到手机'), 'download') : downloadLink(job, index, t('下载文件'))
      if (mobile) save.onclick = () => saveOnPhone(job, index, file)
      info.append(element('span', kind + ' ' + (index + 1)), save)
      card.append(thumbnail, info); files.append(card)
    })
    root.append(files)
  }
  if (job.state === 'failed' && job.error !== 'no_media') root.append(element('p', t('可以粘贴其他链接重试，或稍后重新读取。'), 'muted'))
}
async function refresh() {
  clearTimeout(timer)
  if (syncing) { resync = true; return }
  syncing = true
  const version = revision
  let delay = 0
  try {
    const result = await api('GET', '/jobs')
    if (version !== revision) { resync = true; return }
    if (result.billing) { $('token-field').hidden = !result.billing.enabled; $('access-token').required = result.billing.enabled }
    jobs = result.jobs
    render(); history(); showError(null)
    if (jobs.some(j => pending.has(j.state))) delay = 1800
  } catch (error) { showError(error); delay = 6000 }
  finally {
    syncing = false
    if (!document.hidden && (resync || delay)) timer = setTimeout(refresh, resync ? 0 : delay)
    resync = false
  }
}
$('access-token').addEventListener('input', () => { requestId = null })
$('share').addEventListener('input', () => { requestId = null })
$('share-form').addEventListener('submit', async event => {
  event.preventDefault()
  if ($('read').disabled || !$('share').value.trim()) return
  $('read').disabled = true; showError(null)
  if (mobile) $('share').blur()
  requestId ||= Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
  try {
    const job = await api('POST', '/jobs', { text: $('share').value, requestId, accessToken: $('access-token').value.trim() })
    revision++
    currentId = job.id; requestId = null; jobs = [job, ...jobs.filter(j => j.id !== job.id)]
    rendered = ''; render(); history(); await refresh()
    if (mobile) $('result').scrollIntoView({ block: 'start' })
  } catch (error) { showError(error) }
  finally { $('read').disabled = false }
})
$('refresh').onclick = refresh
document.addEventListener('visibilitychange', () => { clearTimeout(timer); if (!document.hidden) refresh() })
render(); api('GET', '/config').then(config => { $('token-field').hidden = !config.enabled; $('access-token').required = config.enabled }).catch(showError); refresh()
