import { t } from '../i18n.js'
import { createActivity, progressText } from '../../miniapp/lib/activity.js'
import type { Job, Billing } from './types'

export const pending = new Set(['probe_queued', 'probing', 'download_queued', 'downloading'])
export const states: Record<string, string> = {
  probe_queued: t('等待读取'), probing: t('正在读取帖子'), select: t('可以选择内容'),
  download_queued: t('等待下载'), downloading: t('正在准备文件'), ready: t('文件已就绪'), failed: t('下载失败')
}
const errors: Record<string, string> = {
  token_required: t('请填写提供方发放的单次 token。'), token_invalid: t('token 无效、已消耗、正在使用或已绑定其他浏览器。'),
  https_required: t('收费模式需要通过 HTTPS 地址访问，请联系提供方。'), need_login: t('来源平台要求登录，暂时无法获取这条内容。'),
  need_verify: t('来源平台要求验证，请稍后重试。'), blocked: t('来源平台拒绝了请求，请尝试其他公开链接。'),
  unsupported: t('暂时无法解析这个链接，可能受来源平台限制。'), unavailable: t('帖子已失效或不可访问。'),
  xhs_images_unavailable: t('未能从小红书分享页读取到可下载的图片或视频。请确认笔记可公开访问，重新复制分享链接后再试。'),
  invalid_link: t('请粘贴完整的分享链接。'), no_media: t('未发现可下载的图片、动图或视频，请尝试其他链接。'),
  too_large: t('素材超过 48 项或 190 MiB 上限。'), rate_limited: t('请求过于频繁，请稍后重试。'),
  busy: t('服务繁忙，请稍后重试。'), timeout: t('处理超时，请重试。'), network: t('网络连接失败，请重试。'),
  not_found: t('任务已过期，请重新读取链接。'), unauthorized: t('会话已过期，请刷新页面。'),
  forbidden: t('当前访问地址未启用，请使用提供的网页地址。'), interrupted: t('服务已重启，请重新读取链接。'),
  unsupported_media: t('暂时无法处理这种媒体格式。'), live: t('暂不支持正在直播的内容。'),
  geo: t('内容有地区限制。'), drm: t('内容受 DRM 保护。')
}
export function message(error: unknown) {
  return errors[error instanceof Error ? error.message : String(error)] || t('操作未完成，请稍后重试。')
}
export function displayJob(job?: Job): Job | undefined {
  if (!job) return job
  const items = job.state === 'select' ? job.entries : job.state === 'ready' ? job.files : null
  if (['select', 'ready'].includes(job.state) && !items?.some(item => ['image', 'video'].includes(item.kind)))
    return { ...job, state: 'failed', error: 'no_media', entries: [], qualities: [], files: [] }
  return job
}

export async function request<T>(base: string, method: string, path: string, data?: unknown): Promise<T> {
  const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 25000)
  try {
    const file = typeof File !== 'undefined' && data instanceof File
    const response = await fetch(base + path, { method, credentials: 'same-origin', signal: controller.signal,
      headers: { 'Content-Type': file ? data.type : 'application/json', 'X-Captae-Request': '1' },
      body: file ? data : data === undefined ? undefined : JSON.stringify(data) })
    const body = await response.json()
    if (!response.ok) throw new Error(typeof body.error === 'string' ? body.error : 'network')
    return body
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') throw new Error('timeout')
    if (error instanceof TypeError || error instanceof SyntaxError) throw new Error('network')
    throw error
  } finally { clearTimeout(timer) }
}
let session: Promise<unknown> | undefined
async function identify() {
  session ||= request('/captae/api', 'POST', '/session', {}).catch(error => { session = undefined; throw error })
  await session
}
async function api<T>(method: string, path: string, data?: unknown): Promise<T> {
  await identify()
  try { return await request('/captae/api', method, path, data) }
  catch (error) {
    if (!(error instanceof Error) || error.message !== 'unauthorized') throw error
    session = undefined; await identify()
    return request('/captae/api', method, path, data)
  }
}

type State = { jobs: Job[]; currentId: string; billing: Billing; error: string; reading: boolean; preparing: boolean }
let state: State = { jobs: [], currentId: '', billing: { enabled: false }, error: '', reading: false, preparing: false }
const listeners = new Set<() => void>()
export const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener) } }
export const snapshot = () => state
function update(next: Partial<State>) { state = { ...state, ...next }; listeners.forEach(fn => fn()) }
let timer: ReturnType<typeof setTimeout> | undefined, version = 0, syncing = false, resync = false, running = false
let requestId = ''
export const resetRequest = () => { requestId = '' }
// A POST accepts a task, not its result. History selection is independent of this lock.
let activeRead: { jobId: string } | undefined
export function clearRead() {
  resetRequest()
  activeRead = undefined
  update({ reading: false, error: '' })
}
function stillReading(jobs: Job[]) {
  if (activeRead?.jobId) {
    const job = jobs.find(j => j.id === activeRead?.jobId)
    if (job?.state !== 'probe_queued' && job?.state !== 'probing') activeRead = undefined
  }
  return !!activeRead
}
export const setCurrent = (currentId: string) => update({ currentId })
export const stateLabel = (job: Job) => progressText(job.progress, t) || states[job.state]
const live = createActivity((receive: (text: string) => void, lost: () => void) => {
  if (location.protocol !== 'https:') return lost()
  const socket = new WebSocket('wss://' + location.host + '/captae/api/events')
  socket.onmessage = event => receive(event.data)
  socket.onerror = socket.onclose = lost
  return () => socket.close()
}, () => void refresh(), (active: Pick<Job, 'id' | 'state' | 'progress'>[]) => {
  update({ jobs: state.jobs.map(job => {
    const item = active.find(a => a.id === job.id && a.state === job.state)
    return item ? { ...job, progress: item.progress } : job
  }) })
})
export async function refresh() {
  clearTimeout(timer)
  if (syncing) { resync = true; return }
  syncing = true
  const before = version
  let delay = 0
  try {
    const result = await api<{ jobs: Job[]; billing?: Billing }>('GET', '/jobs')
    if (before !== version) { resync = true; return }
    const jobs = result.jobs || []
    update({ jobs, billing: result.billing || state.billing, error: '', reading: stillReading(jobs),
      currentId: jobs.some(j => j.id === state.currentId) ? state.currentId : jobs[0]?.id || '' })
    if (running && !document.hidden) live.watch(jobs)
    if (jobs.some(j => pending.has(j.state))) delay = live.online() ? 10000 : 1800
  } catch (error) {
    if (before === version) update({ error: message(error) })
    delay = 6000
  }
  finally {
    syncing = false
    if (running && !document.hidden && (resync || delay)) timer = setTimeout(refresh, resync ? 0 : delay)
    resync = false
  }
}
export function start() {
  running = true
  const visible = () => { clearTimeout(timer); if (document.hidden) live.stop(); else void refresh() }
  document.addEventListener('visibilitychange', visible)
  void api<Billing>('GET', '/config').then(billing => update({ billing })).catch(error => update({ error: message(error) }))
  void refresh()
  return () => { running = false; live.stop(); clearTimeout(timer); document.removeEventListener('visibilitychange', visible) }
}
export async function read(text: string, token: string) {
  if (state.reading || !text.trim()) return
  const attempt = { jobId: '' }
  activeRead = attempt
  update({ reading: true, error: '' })
  try {
    requestId ||= Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
    const job = await api<Job>('POST', '/jobs', { text, requestId, accessToken: token.trim() })
    if (activeRead !== attempt) return
    version++; requestId = ''
    attempt.jobId = job.id
    update({ currentId: job.id, reading: stillReading([job]), jobs: [job, ...state.jobs.filter(j => j.id !== job.id)] })
    await refresh()
  } catch (error) {
    if (activeRead !== attempt) return
    activeRead = undefined
    update({ reading: false, error: message(error) })
    throw error
  }
}
export async function prepare(job: Job, entries: number[], quality: string) {
  if (state.preparing) return false
  update({ preparing: true, error: '' })
  try {
    const updated = await api<Job>('POST', '/jobs/' + job.id + '/download', { entries, quality })
    version++; update({ jobs: state.jobs.map(j => j.id === updated.id ? updated : j) })
    return true
  } catch (error) { update({ error: message(error) }); return false }
  finally { update({ preparing: false }); void refresh() }
}
