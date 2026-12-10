import { t } from './i18n.js'
import { isAppleMobile, canShareFiles, shareFile, loadImageFiles, imageDownloadLink, downloadImages } from './save.js'

// Safari's download UI is outside WebKit automation. Request just one file per real tap on iOS.
// Advancing counts requests, not disk writes; a cancelled download remains available for retry.
function sequentialDownloads(button, retry, status, job, images) {
  let next = 0
  function label() {
    button.disabled = next === images.length
    button.textContent = button.disabled ? t('本批下载请求已发起')
      : t('下载第 {n} 张（共 {total} 张）', { n: next + 1, total: images.length })
  }
  label()
  button.onclick = () => {
    if (next === images.length) return
    const image = images[next], link = imageDownloadLink(job, image)
    downloadImages(job, [image]) // No await, timer, or second automatic download consumes this tap.
    next++
    retry.href = link.href; retry.download = link.download
    retry.textContent = t('重新下载第 {n} 张', { n: next }); retry.hidden = false
    status.textContent = t('已发起 {done}/{n} 张图片的下载请求，请在浏览器下载记录中确认。', { done: next, n: images.length })
    label()
  }
}

// One user confirmation for all prepared originals. Never claim Photos was written by the browser.
export function showImageBatch(body, job, images, { allowShare = true } = {}) {
  function node(tag, text, className) {
    const result = document.createElement(tag)
    result.textContent = text
    if (className) result.className = className
    return result
  }
  const hint = node('p', t('已准备 {n} 张图片，使用来源平台提供的原图。', { n: images.length }), 'save-hint')
  const status = node('p', '', 'muted'); status.setAttribute('role', 'status')
  const download = node('button', t('批量下载到文件（{n}）', { n: images.length }))
  const downloadStatus = node('p', '', 'muted'); downloadStatus.setAttribute('role', 'status')
  const individual = isAppleMobile(navigator)
  const help = node('p', individual
    ? t('请依次点击下载每张图片，并确认浏览器提示。无需重新选择素材；取消或失败时可重新下载，或展开单张链接补下。')
    : t('若浏览器询问，请允许下载多个文件。数量不足时可重试，或展开单张链接补下。'), 'muted')
  const retry = node('a', '', 'download secondary'); retry.hidden = true
  const details = node('details', '', 'image-file-list')
  const links = node('div', '', 'image-file-links')
  for (const image of images) {
    const link = imageDownloadLink(job, image)
    link.className = 'download secondary image-file-link'
    link.textContent = t('下载 {name}', { name: image.file.name }); links.append(link)
  }
  details.append(node('summary', t('查看单张下载链接（{n}）', { n: images.length })), links)
  if (individual) sequentialDownloads(download, retry, downloadStatus, job, images)
  else download.onclick = () => {
    downloadImages(job, images)
    downloadStatus.textContent = t('已向浏览器发起 {n} 个文件下载，请在下载记录中确认。', { n: images.length })
  }
  body.append(hint, status, download, help, downloadStatus, retry, details)
  const fallback = () => {
    download.className = ''
    status.textContent = allowShare ? t('当前页面无法直接批量写入相册，可将原图分别下载到文件。')
      : t('图片将分别保存为独立文件，保留原格式。')
  }
  if (!allowShare || !window.isSecureContext || !navigator.share || !navigator.canShare) { fallback(); return () => {} }

  const button = node('button', t('正在准备系统分享…'))
  download.className = 'secondary'
  body.insertBefore(button, download)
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
        button.remove(); download.className = ''; status.textContent = t('图片较大，请批量下载到文件，原图不会被压缩。')
      } else {
        button.textContent = t('重新准备图片'); button.disabled = false
        status.textContent = t('图片准备失败，可重试或批量下载到文件。')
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
      if (active) status.textContent = t('系统保存不可用，可重试或批量下载到文件。')
    } finally { if (active) button.disabled = false }
  }
  load()
  return () => { active = false; controller.abort(); clearTimeout(timeout); files = [] }
}
