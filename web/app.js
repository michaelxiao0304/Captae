import { t, translatePage } from './i18n.js'
translatePage()
const $ = id => document.getElementById(id)
const pending = new Set(['probe_queued', 'probing', 'download_queued', 'downloading'])
const states = { probe_queued: t('等待读取'), probing: t('正在读取帖子'), select: t('可以选择内容'),
  download_queued: t('等待下载'), downloading: t('正在准备文件'), ready: t('文件已就绪'), failed: t('下载失败') }
const errors = { need_login: t('来源平台要求登录，暂时无法获取这条内容。'),
  need_verify: t('来源平台要求验证，请稍后重试。'), blocked: t('来源平台拒绝了请求，请尝试其他公开链接。'),
  unsupported: t('暂时无法解析这个链接，可能受来源平台限制。'), unavailable: t('帖子已失效或不可访问。'),
  invalid_link: t('请粘贴完整的分享链接。'), no_media: t('没有找到可下载的图片或视频。'),
  too_large: t('素材超过 48 项或 190 MiB 上限。'), rate_limited: t('请求过于频繁，请稍后重试。'),
  busy: t('服务繁忙，请稍后重试。'), timeout: t('处理超时，请重试。'), network: t('网络连接失败，请重试。'),
  not_found: t('任务已过期，请重新读取链接。'), unauthorized: t('会话已过期，请刷新页面。'),
  forbidden: t('当前访问地址未启用，请使用提供的网页地址。'),
  interrupted: t('服务已重启，请重新读取链接。'), unsupported_media: t('暂时无法处理这种媒体格式。'),
  live: t('暂不支持正在直播的内容。'), geo: t('内容有地区限制。'), drm: t('内容受 DRM 保护。') }
let jobs = [], currentId = '', rendered = '', timer, session, requestId, syncing = false, revision = 0, resync = false
function message(error) { return errors[error.message || error] || t('操作未完成，请稍后重试。') }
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
  for (const job of jobs) {
    const button = element('button', '', 'job' + (job.id === currentId ? ' active' : ''))
    button.append(element('span', job.title || t('新任务'), 'job-title'), element('span', states[job.state], 'job-state'))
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
function render() {
  const job = jobs.find(job => job.id === currentId) || jobs[0]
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
    const controls = element('div', '', 'controls')
    const choose = (title, options) => {
      const field = element('div', '', 'field'), select = element('select')
      const label = element('label', title)
      select.id = title === t('选择内容') ? 'entry' : 'quality'
      label.htmlFor = select.id
      for (const [value, text] of options) { const option = element('option', text); option.value = value; select.append(option) }
      field.append(label, select); controls.append(field); return select
    }
    const entries = (job.entries || []).map(e => [e.n, e.title || ((e.kind === 'video' ? t('视频') : t('图片')) + ' ' + e.n)])
    if (job.album) entries.unshift([0, t('全部素材')])
    const entry = choose(t('选择内容'), entries.length ? entries : [[0, t('当前素材')]])
    const quality = choose(t('清晰度'), [['', t('自动选择')], ...(job.qualities || []).map(q => [q.label, q.label])])
    const actions = element('div', '', 'actions'), prepare = element('button', t('准备下载'))
    prepare.onclick = async () => {
      prepare.disabled = true; showError(null)
      try {
        const updated = await api('POST', '/jobs/' + job.id + '/download', { entry: Number(entry.value), quality: quality.value })
        revision++
        jobs = jobs.map(j => j.id === updated.id ? updated : j); rendered = ''; render(); await refresh()
      } catch (error) { showError(error); prepare.disabled = false }
    }
    actions.append(prepare); root.append(controls, actions)
  }
  if (job.state === 'ready') {
    if (job.files.length > 1) root.append(downloadLink(job, 'archive', t('整组下载 ZIP')))
    const files = element('div', '', 'files')
    job.files.forEach((file, index) => {
      const card = element('article', '', 'file'), preview = element('div', '', 'preview')
      const kind = file.mime === 'image/gif' ? t('动图') : file.kind === 'video' ? t('视频') : t('图片')
      if (file.kind === 'image') {
        const img = element('img'); img.loading = 'lazy'; img.alt = kind + ' ' + (index + 1)
        img.src = './api/jobs/' + job.id + '/files/' + index + '?inline=1'; preview.append(img)
      } else preview.append(element('span', 'MP4 · ' + kind))
      const info = element('div', '', 'file-info')
      info.append(element('span', kind + ' ' + (index + 1)), downloadLink(job, index, t('下载文件')))
      card.append(preview, info); files.append(card)
    })
    root.append(files)
  }
  if (job.state === 'failed') root.append(element('p', t('可以粘贴其他链接重试，或稍后重新读取。'), 'muted'))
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
$('share').addEventListener('input', () => { requestId = null })
$('share-form').addEventListener('submit', async event => {
  event.preventDefault()
  if ($('read').disabled || !$('share').value.trim()) return
  $('read').disabled = true; showError(null)
  requestId ||= Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
  try {
    const job = await api('POST', '/jobs', { text: $('share').value, requestId })
    revision++
    currentId = job.id; requestId = null; jobs = [job, ...jobs.filter(j => j.id !== job.id)]
    rendered = ''; render(); history(); await refresh()
  } catch (error) { showError(error) }
  finally { $('read').disabled = false }
})
$('refresh').onclick = refresh
document.addEventListener('visibilitychange', () => { clearTimeout(timer); if (!document.hidden) refresh() })
render(); refresh()
