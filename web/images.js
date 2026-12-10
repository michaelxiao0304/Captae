import { t } from './i18n.js'
import { canShareFiles, shareFile, loadImageFiles, imageArchiveUrl } from './save.js'

// One user confirmation for all prepared originals. Never claim Photos was written by the browser.
export function showImageBatch(body, job, images) {
  function node(tag, text, className) {
    const result = document.createElement(tag)
    result.textContent = text
    if (className) result.className = className
    return result
  }
  const hint = node('p', t('已准备 {n} 张图片，使用来源平台提供的原图。', { n: images.length }), 'save-hint')
  const status = node('p', '', 'muted'); status.setAttribute('role', 'status')
  const actions = node('div', '', 'actions')
  const archive = node('a', t('下载本次图片 ZIP'), 'download secondary')
  archive.href = imageArchiveUrl(job, images); archive.download = ''
  actions.append(archive); body.append(hint, status, actions)
  const fallback = () => { status.textContent = t('当前浏览器无法批量保存到相册。可下载图片包，解压后保存。') }
  if (!window.isSecureContext || !navigator.share || !navigator.canShare) { fallback(); return () => {} }

  const button = node('button', t('正在准备系统分享…'))
  body.insertBefore(button, actions)
  let active = true, files = [], controller, timeout
  async function load() {
    controller?.abort(); controller = new AbortController(); files = []
    button.disabled = true; button.textContent = t('正在准备系统分享…')
    status.textContent = t('正在准备原图（{done}/{n}）…', { done: 0, n: images.length })
    timeout = setTimeout(() => controller.abort(), 240000)
    try {
      const loaded = await loadImageFiles(job, images, { signal: controller.signal,
        progress: (done, n) => { if (active) status.textContent = t('正在准备原图（{done}/{n}）…', { done, n }) } })
      if (!active) return
      if (!canShareFiles(navigator, window.isSecureContext, loaded)) { button.remove(); fallback(); return }
      files = loaded; button.textContent = t('打开系统保存菜单'); button.disabled = false
      status.textContent = t('一次提交全部图片，在系统菜单中确认保存；可用的保存位置由手机系统提供。')
    } catch (error) {
      if (!active) return
      if (error.message === 'too_large') {
        button.remove(); status.textContent = t('图片较大，请使用图片包保存，原图不会被压缩。')
      } else {
        button.textContent = t('重新准备图片'); button.disabled = false
        status.textContent = t('图片准备失败，可重试或下载图片包。')
      }
    } finally { clearTimeout(timeout) }
  }
  button.onclick = async () => {
    if (!files.length) return load()
    button.disabled = true
    try {
      // Invoke share before any await: Safari requires a fresh user activation.
      const result = await shareFile(navigator, files)
      if (active) status.textContent = result === 'shared'
        ? t('已交给系统，请在相册中确认保存结果。') : t('已取消，可再次打开系统菜单。')
    } catch {
      if (active) status.textContent = t('系统保存不可用，可重试或下载图片包。')
    } finally { if (active) button.disabled = false }
  }
  load()
  return () => { active = false; controller.abort(); clearTimeout(timeout); files = [] }
}
