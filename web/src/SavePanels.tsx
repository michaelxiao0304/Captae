import { type ComponentProps, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogFooter, GlassDialogTitle } from './components/liquid-glass/glass-dialog'
import { GlassLayer } from './components/liquid-glass/glass-layer'
import { GlassSelect } from './components/liquid-glass/glass-select'
import { GlassPopover, GlassPopoverTrigger, GlassPopoverContent, GlassPopoverTitle, GlassPopoverClose } from './components/liquid-glass/glass-popover'
import { t } from '../i18n.js'
import { isAppleMobile, isMobile, canShareFiles, shareFile, loadImageFiles, downloadImages, imageFileUrl } from '../save.js'
import { Button } from './ui'
import type { ImageFile, Job, Modal } from './types'

function FileLink({ children, ...props }: ComponentProps<'a'>) {
  // Keep each file independent of buttons at the same screen position behind the popover.
  return <a {...props} data-glass-host="" className="save-option inline-flex h-12 max-w-full shrink-0 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-500 active:brightness-95">
    <GlassLayer material="tinted" swell={false} />
    <span className="truncate">{children}</span>
  </a>
}
function DownloadLink({ job, image, children }: { job: Job; image: ImageFile; children: string }) {
  return <FileLink href={imageFileUrl(job, image)} download={`captae-${job.id.slice(0, 8)}-${image.file.name}`}>{children}</FileLink>
}
function ImageBatch({ job, images, missing }: { job: Job; images: ImageFile[]; missing?: boolean }) {
  const individual = isAppleMobile(navigator)
  const allowShare = isMobile(navigator) && window.isSecureContext && !!navigator.share && !!navigator.canShare
  const [next, setNext] = useState(0), [requests, setRequests] = useState('')
  const [status, setStatus] = useState(''), [files, setFiles] = useState<File[]>([])
  const [mode, setMode] = useState<'loading' | 'ready' | 'retry' | 'unavailable'>(allowShare ? 'loading' : 'unavailable')
  const [attempt, setAttempt] = useState(0), [sharing, setSharing] = useState(false)
  useEffect(() => {
    if (!allowShare) return
    const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 240000)
    let active = true
    setFiles([]); setMode('loading')
    setStatus(t('正在准备原图（{done}/{n}）…', { done: 0, n: images.length }))
    loadImageFiles(job, images, { signal: controller.signal, progress: (done: number, n: number) => {
      if (active) setStatus(t('正在准备原图（{done}/{n}）…', { done, n }))
    } }).then(loaded => {
      if (!active) return
      if (!canShareFiles(navigator, window.isSecureContext, loaded)) { setMode('unavailable'); setStatus(''); return }
      setFiles(loaded); setMode('ready'); setStatus(t('一次提交全部图片，在系统菜单中确认保存；可用的保存位置由手机系统提供。'))
    }).catch(error => {
      if (!active) return
      setMode(error.message === 'too_large' ? 'unavailable' : 'retry')
      setStatus(error.message === 'too_large' ? t('图片较大，请批量下载到文件，原图不会被压缩。') : t('图片准备失败，可重试或批量下载到文件。'))
    }).finally(() => clearTimeout(timeout))
    return () => { active = false; controller.abort(); clearTimeout(timeout) }
  }, [job, images, allowShare, attempt])
  return <div className="save-content">
    {missing && <p className="muted">{t('部分图片下载失败，可在缩略图中重新选择失败项。')}</p>}
    <p>{t('已准备 {n} 张图片，使用来源平台提供的原图。', { n: images.length })}</p>
    <p className="muted" role="status">{status || (isMobile(navigator) ? t('当前页面无法直接批量写入相册，可将原图分别下载到文件。') : t('图片将分别保存为独立文件，保留原格式。'))}</p>
    {mode !== 'unavailable' && <Button primary className="save-primary w-full" disabled={mode === 'loading' || sharing} onClick={async () => {
      if (mode === 'retry') { setAttempt(n => n + 1); return }
      // Call in the user gesture, before any fetch/await; otherwise iOS rejects sharing.
      const promise = shareFile(navigator, files); setSharing(true)
      try { setStatus(await promise === 'shared' ? t('已交给系统，请在相册中确认保存结果。') : t('已取消，可再次打开系统菜单。')) }
      catch { setStatus(t('系统保存不可用，可重试或批量下载到文件。')) }
      finally { setSharing(false) }
    }}>{mode === 'loading' ? t('正在准备系统分享…') : mode === 'retry' ? t('重新准备图片') : t('打开系统保存菜单')}</Button>}
    <Button primary={mode === 'unavailable'} className={mode === 'unavailable' ? 'save-primary' : 'save-option'} disabled={individual && next === images.length} onClick={() => {
      if (individual) {
        if (next >= images.length) return
        downloadImages(job, [images[next]])
        setNext(next + 1)
        setRequests(t('已发起 {done}/{n} 张图片的下载请求，请在浏览器下载记录中确认。', { done: next + 1, n: images.length }))
      } else {
        downloadImages(job, images)
        setRequests(t('已向浏览器发起 {n} 个文件下载，请在下载记录中确认。', { n: images.length }))
      }
    }}>{individual ? next === images.length ? t('本批下载请求已发起') : t('下载第 {n} 张（共 {total} 张）', { n: next + 1, total: images.length }) : t('批量下载到文件（{n}）', { n: images.length })}</Button>
    <p className="muted">{individual ? t('请依次点击下载每张图片，并确认浏览器提示。无需重新选择素材；取消或失败时可重新下载，或展开单张链接补下。') : t('若浏览器询问，请允许下载多个文件。数量不足时可重试，或展开单张链接补下。')}</p>
    {requests && <p role="status" className="muted">{requests}</p>}
    {individual && next > 0 && <DownloadLink job={job} image={images[next - 1]}>{t('重新下载第 {n} 张', { n: next })}</DownloadLink>}
    <GlassPopover><GlassPopoverTrigger data-glass-fill="" className="save-option">{t('查看单张下载链接（{n}）', { n: images.length })}</GlassPopoverTrigger>
      <GlassPopoverContent over="edge" side="top"><GlassPopoverTitle>{t('下载文件')}</GlassPopoverTitle>
        <div className="image-file-links">{images.map(image => <DownloadLink key={image.index} job={job} image={image}>{t('下载 {name}', { name: image.file.name })}</DownloadLink>)}</div>
        <GlassPopoverClose variant="solid">{t('关闭')}</GlassPopoverClose>
      </GlassPopoverContent></GlassPopover>
  </div>
}
function SingleSave({ job, index }: { job: Job; index: number }) {
  const file = job.files[index], url = imageFileUrl(job, { index }) + '?inline=1'
  const [shared, setShared] = useState<File | null>(null), [loading, setLoading] = useState(false), [status, setStatus] = useState('')
  const video = useRef<HTMLVideoElement>(null)
  useEffect(() => {
    const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 120000)
    let active = true
    const player = video.current
    if (window.isSecureContext && typeof navigator.share === 'function' && typeof navigator.canShare === 'function') {
      setLoading(true)
      fetch(url, { credentials: 'same-origin', signal: controller.signal }).then(async response => {
        if (!response.ok) throw new Error('network')
        const blob = await response.blob()
        const item = new File([blob], `captae-${job.id.slice(0, 8)}-${file.name}`, { type: file.mime })
        if (active && canShareFiles(navigator, window.isSecureContext, item)) setShared(item)
      }).catch(() => {}).finally(() => { clearTimeout(timeout); if (active) setLoading(false) })
    }
    return () => { active = false; controller.abort(); clearTimeout(timeout); if (player) { player.pause(); player.removeAttribute('src'); player.load() } }
  }, [file, url, job.id])
  return <div className="save-content">
    {file.kind === 'video' ? <video ref={video} className="save-preview" src={url} controls playsInline preload="metadata" /> : <img className="save-preview" src={url} alt={t('长按图片保存')} />}
    <p className="muted">{file.kind === 'video' ? t('打开视频后，使用系统分享菜单选择保存视频；若没有该选项，请先下载文件，再从文件应用保存或导入相册。') : t('长按图片，选择存储图像或保存图片。安卓下载的图片是否自动显示在相册，取决于浏览器和系统。')}</p>
    <div className="actions"><FileLink href={url} target="_blank" rel="noopener">{file.kind === 'video' ? t('打开视频') : t('打开原图')}</FileLink>
      <DownloadLink job={job} image={{ file, index }}>{t('下载到文件')}</DownloadLink></div>
    {(shared || loading) && <Button primary className="save-primary" disabled={loading} onClick={async () => {
      const sharing = shareFile(navigator, shared)
      try { setStatus(await sharing === 'shared' ? t('已交给系统，请在相册中确认保存结果。') : t('已取消，可再次打开系统菜单。')) }
      catch { setStatus(t('系统分享不可用，请使用上方的打开或下载按钮。')) }
    }}>{loading ? t('正在准备系统分享…') : t('打开系统保存菜单')}</Button>}
    {status && <p className="muted" role="status">{status}</p>}
  </div>
}
export function SavePanels({ modal: active, close, prepare }: { modal: (Modal & { instance: number }) | null; close: () => void; prepare: (job: Job, entries: number[], quality: string) => Promise<void> }) {
  const [quality, setQuality] = useState('auto'), [open, setOpen] = useState(false)
  const finalFocus = useRef(document.activeElement as HTMLElement)
  const last = useRef(active), closing = useRef(false)
  if (active) last.current = active
  const modal = active || last.current
  useLayoutEffect(() => {
    if (!active) return
    finalFocus.current = document.activeElement as HTMLElement
    closing.current = false; setQuality('auto'); setOpen(true)
  }, [active])
  // Keep one SDK modal root mounted; content changes only after the previous exit.
  return <GlassDialog open={open} onOpenChange={value => { closing.current = !value; setOpen(value) }}
    onOpenChangeComplete={value => {
      // The popover measures its trigger during the dialog's scale-in. CSS transforms don't fire ResizeObserver.
      if (value && modal?.kind === 'images') window.dispatchEvent(new Event('resize'))
      if (!value && closing.current) { closing.current = false; close() }
    }}>
    <GlassDialogContent className="save-dialog" tint={0.98} dim={0.42} finalFocus={() => finalFocus.current?.isConnected ? finalFocus.current : document.getElementById('share')}>
      <GlassDialogTitle>{modal?.kind === 'quality' ? t('选择下载清晰度') : modal?.kind === 'images' ? t('批量保存图片') : t('保存到手机')}</GlassDialogTitle>
      <div key={modal?.instance} className="min-h-0 overflow-y-auto dialog-body">
        {modal && (modal.kind === 'quality' ? <div className="save-content"><GlassSelect label={t('清晰度')} className="w-full" value={quality} onValueChange={value => setQuality(value || 'auto')}
          options={[{ value: 'auto', label: t('自动选择') }, ...(modal.job.qualities || []).map(q => ({ value: q.label, label: q.label }))]} />
          <p className="muted">{t('仅列出来源平台当前可用的画质。')}</p></div>
          : modal.kind === 'images' ? <ImageBatch job={modal.job} images={modal.images} missing={modal.missing} /> : <SingleSave job={modal.job} index={modal.index} />)}
      </div>
      <GlassDialogFooter><GlassDialogClose className="save-dismiss">{modal?.kind === 'quality' ? t('取消') : t('关闭')}</GlassDialogClose>
        {modal?.kind === 'quality' && <GlassDialogClose variant="solid" action={() => prepare(modal.job, modal.entries, quality === 'auto' ? '' : quality)}>{t('开始下载')}</GlassDialogClose>}
      </GlassDialogFooter>
    </GlassDialogContent>
  </GlassDialog>
}
