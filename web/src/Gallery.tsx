import { useState } from 'react'
import { Checkbox } from './components/liquid-glass/controls/Checkbox'
import { t } from '../i18n.js'
import { Button } from './ui'
import type { Entry, Job } from './types'

function Preview({ job, entry }: { job: Job; entry: Entry }) {
  const [failed, setFailed] = useState(false)
  return <div className="preview">
    {entry.preview && !failed ? <img src={`/captae/api/jobs/${job.id}/previews/${entry.n}`} loading="lazy" decoding="async"
      alt={entry.kind === 'video' ? entry.preview === 'frame' ? t('视频首帧') : t('视频封面') : t('图片预览')}
      onError={() => setFailed(true)} /> : <span className="preview-fallback">{entry.kind === 'video' ? t('视频预览暂不可用') : t('图片预览暂不可用')}</span>}
    {entry.kind === 'video' && <span className="media-badge">▶ {t('视频')}</span>}
  </div>
}
export function Gallery({ job, selected, onSelect, busy, onDownload, onSave, onSaveImages }: {
  job: Job; selected: number[]; onSelect: (n: number) => void; busy: boolean;
  onDownload: (entries: number[]) => void; onSave: (index: number) => void; onSaveImages: () => void
}) {
  const entries = (job.entries || []).filter(e => ['image', 'video'].includes(e.kind))
  const receipts = new Map(job.files.map((file, index) => [file.entry, index]))
  const downloading = new Set(job.downloadEntries || [])
  const selection = selected.filter(n => entries.some(e => e.n === n) && !receipts.has(n) && !downloading.has(n))
  const images = job.files.filter(f => f.kind === 'image').length
  const pending = busy || ['download_queued', 'downloading'].includes(job.state)
  return <div className="selection" role="group" aria-label={t('选择内容')} onKeyDown={event => {
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return
    const controls = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('.media-choice button:not(:disabled)')]
    const at = controls.indexOf(document.activeElement as HTMLButtonElement)
    if (at < 0) return
    event.preventDefault()
    controls[(at + (['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : 1) + controls.length) % controls.length]?.focus()
  }}>
    <p className="muted">{t('点击缩略图选择或取消，可同时选择多项。')}</p>
    <div className="files">{entries.map(entry => {
      const index = receipts.get(entry.n), ready = index !== undefined, waiting = !ready && downloading.has(entry.n)
      const title = entry.title || `${entry.kind === 'image' ? t('图片') : t('视频')} ${entry.n || 1}`
      const checked = selection.includes(entry.n)
      return <article key={entry.n} className="media-choice" data-entry={entry.n}
        data-state={ready ? 'ready' : waiting ? 'pending' : job.downloadErrors?.[entry.n] ? 'failed' : 'select'} data-selected={checked}
        onClick={event => {
          if ((event.target as HTMLElement).closest('button,input,label,a')) return
          if (ready) onSave(index); else if (!waiting && !busy) onSelect(entry.n)
        }}>
        <Preview job={job} entry={entry} />
        <div className="media-caption">{ready ? <><span className="media-title">{title} · {t('已下载')}</span>
          <Button size="md" className="w-full text-blue-700 dark:text-blue-300" aria-label={t('{title}，已下载，点击保存', { title })}
            onClick={() => onSave(index)}>{t('点击保存')}</Button></>
          : <><Checkbox label={title} checked={checked} disabled={waiting || busy} onChange={() => onSelect(entry.n)} size="md" />
            <span className="media-state">{waiting ? t('正在下载…') : job.downloadErrors?.[entry.n] ? t('下载失败，可重新选择') : checked ? t('已选择') : t('点击选择')}</span></>}
        </div>
      </article>
    })}</div>
    <div className="actions"><Button primary disabled={pending || !selection.length} onClick={() => onDownload(selection)}>{t('下载所选素材（{n}）', { n: selection.length })}</Button>
      {!!images && <Button disabled={pending} onClick={onSaveImages}>{t('批量保存图片（{n}）', { n: images })}</Button>}</div>
    <p className="muted fine-print">{t('已下载表示文件已准备好，点击缩略图保存到手机或电脑。')}</p>
  </div>
}
