import { t } from './i18n.js'

// Cards stay mounted for the lifetime of the current task. Selecting only updates attributes/text.
export function createGallery({ root, preview, selected, onDownload, onSave, onSaveImages, archiveLink }) {
  const cards = new Map()
  let current, busy = false
  function node(tag, text, className) {
    const result = document.createElement(tag)
    if (text) result.textContent = text
    if (className) result.className = className
    return result
  }
  const group = node('div', '', 'selection')
  group.setAttribute('role', 'group'); group.setAttribute('aria-label', t('选择内容'))
  const hint = node('p', t('点击缩略图选择或取消，可同时选择多项。'), 'muted')
  const grid = node('div', '', 'files')
  const actions = node('div', '', 'actions')
  const download = node('button', '', '')
  download.dataset.prepare = '1'
  download.onclick = () => onDownload(current, [...cards.keys()].filter(n => selected.has(n)))
  const archive = archiveLink()
  const saveImages = node('button', '', 'secondary')
  saveImages.onclick = () => onSaveImages(current)
  actions.append(download, saveImages, archive)
  group.append(hint, grid, actions, node('p', t('已下载表示文件已准备好，点击缩略图保存到手机或电脑。'), 'muted'))
  root.append(group)
  group.onkeydown = event => {
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return
    const buttons = [...cards.values()].map(c => c.button).filter(button => !button.disabled)
    const at = buttons.indexOf(document.activeElement)
    if (at < 0) return
    event.preventDefault()
    buttons[(at + (['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : 1) + buttons.length) % buttons.length].focus()
  }
  function add(entry) {
    const button = node('button', '', 'media-choice')
    button.dataset.entry = entry.n; button.type = 'button'
    const title = entry.title || (entry.kind === 'image' ? t('图片') : t('视频')) + ' ' + (entry.n || 1)
    const state = node('span', '', 'media-state')
    button.append(preview(current, entry), node('span', title, 'media-title'), state, node('span', '✓', 'selected-mark'))
    const card = { button, state, title, file: null, index: -1 }
    button.onclick = () => {
      if (card.file) return onSave(current, card.index, card.file)
      if (button.disabled) return
      if (selected.has(entry.n)) selected.delete(entry.n); else selected.add(entry.n)
      update(current, busy)
    }
    cards.set(entry.n, card); grid.append(button)
  }
  function update(job, preparing) {
    current = job; busy = preparing
    const entries = (job.entries || []).filter(e => ['image', 'video'].includes(e.kind))
    const files = new Map((job.files || []).map((file, index) => [file.entry, { file, index }]))
    const pending = new Set(job.downloadEntries || [])
    for (const n of selected) if (!entries.some(e => e.n === n) || files.has(n) || pending.has(n)) selected.delete(n)
    for (const [n, card] of cards) if (!entries.some(e => e.n === n)) { card.button.remove(); cards.delete(n) }
    for (const entry of entries) {
      if (!cards.has(entry.n)) add(entry)
      const card = cards.get(entry.n), receipt = files.get(entry.n)
      card.file = receipt?.file; card.index = receipt?.index
      const isPending = !receipt && pending.has(entry.n)
      card.button.dataset.state = receipt ? 'ready' : isPending ? 'pending' : job.downloadErrors?.[entry.n] ? 'failed' : 'select'
      card.button.disabled = isPending
      card.button.setAttribute('role', receipt ? 'button' : 'checkbox')
      card.button.setAttribute('aria-label', receipt ? t('{title}，已下载，点击保存', { title: card.title }) : card.title)
      if (receipt) card.button.removeAttribute('aria-checked')
      else card.button.setAttribute('aria-checked', String(selected.has(entry.n)))
      card.state.textContent = receipt ? t('已下载 · 点击保存') : isPending ? t('正在下载…')
        : job.downloadErrors?.[entry.n] ? t('下载失败，可重新选择') : selected.has(entry.n) ? t('已选择') : t('点击选择')
    }
    download.textContent = t('下载所选素材（{n}）', { n: selected.size })
    download.disabled = preparing || !selected.size || ['download_queued', 'downloading'].includes(job.state)
    archive.hidden = (job.files || []).length < 2
    const images = (job.files || []).filter(f => f.kind === 'image').length
    saveImages.hidden = !images
    saveImages.disabled = preparing || ['download_queued', 'downloading'].includes(job.state)
    saveImages.textContent = t('批量保存图片（{n}）', { n: images })
  }
  return { update }
}
