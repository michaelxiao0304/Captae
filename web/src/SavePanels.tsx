import { type ComponentProps, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { GlassDialog, GlassDialogClose, GlassDialogFooter, GlassDialogTitle } from './components/liquid-glass/glass-dialog'
import { GlassLayer } from './components/liquid-glass/glass-layer'
import { GlassSelect } from './components/liquid-glass/glass-select'
import { GlassPopover, GlassPopoverTrigger, GlassPopoverContent, GlassPopoverTitle, GlassPopoverClose } from './components/liquid-glass/glass-popover'
import { t } from '../i18n.js'
import { qualityOptions } from '../../miniapp/lib/quality.js'
import { isAppleMobile, isMobile, canShareFiles, shareFile, imageShareLimits, loadImageFiles, downloadImages, imageFileUrl } from '../save.js'
import { Button, DialogContent } from './ui'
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
type ImageGroup = { job: Job; images: ImageFile[]; offset: number; advance: (offset: number) => void }
type ShareState = { mode: 'loading' | 'unavailable' | 'retry'; message: string }
  | { mode: 'ready'; files: File[] }

function useImageGroup({ job, images, offset }: ImageGroup) {
  const [state, setState] = useState<ShareState>({ mode: 'loading', message: t('正在准备系统分享…') })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 240000)
    let active = true
    setState({ mode: 'loading', message: t('正在准备系统分享…') })
    loadImageFiles(job, images.slice(offset), {
      ...imageShareLimits(navigator), signal: controller.signal,
      progress: (done, n) => {
        if (active) setState({ mode: 'loading', message: t('正在准备原图（{done}/{n}）…', { done, n }) })
      },
    }).then(files => {
      if (!active) return
      if (canShareFiles(navigator, window.isSecureContext, files)) setState({ mode: 'ready', files })
      else setState({ mode: 'unavailable', message: t('当前浏览器不支持批量分享这些图片，可将原图下载到文件。') })
    }).catch(error => {
      if (!active) return
      setState(error.message === 'too_large'
        ? { mode: 'unavailable', message: t('单张原图过大，无法通过系统菜单保存。请下载到文件。') }
        : { mode: 'retry', message: t('图片准备失败，可重试或下载到文件。') })
    }).finally(() => clearTimeout(timeout))
    return () => { active = false; controller.abort(); clearTimeout(timeout) }
  }, [job, images, offset, attempt])
  return { state, retry: () => setAttempt(n => n + 1) }
}

function AlbumSave(props: ImageGroup) {
  const { job, images, offset, advance } = props
  const { state, retry } = useImageGroup(props)
  const [result, setResult] = useState<'idle' | 'sharing' | 'shared' | 'cancelled' | 'failed'>('idle')
  const [expanded, setExpanded] = useState(false)
  const files = state.mode === 'ready' ? state.files : []
  const end = offset + files.length, n = images.length
  const split = offset > 0 || end < n
  const fallback = state.mode === 'unavailable'

  async function save() {
    if (state.mode === 'retry') { retry(); return }
    if (state.mode !== 'ready' || result === 'sharing') return
    setResult('sharing')
    try {
      // Keep navigator.share in the tap. Only advance after a successful handoff.
      const outcome = await shareFile(navigator, state.files)
      if (outcome === 'shared' && end < n) advance(end)
      else setResult(outcome)
    } catch {
      setResult('failed')
      setExpanded(true)
    }
  }

  function label() {
    if (state.mode === 'loading') return state.message
    if (state.mode === 'retry') return t('重新准备图片')
    if (result === 'sharing') return t('正在打开系统菜单…')
    if (result === 'shared') return t('再次保存（{n} 张）', { n: files.length })
    if (split && files.length === 1) return t('保存第 {end} 张（共 {n} 张）', { end, n })
    return split ? t('保存第 {start}–{end} 张（共 {n} 张）', { start: offset + 1, end, n }) : t('保存到相册（{n} 张）', { n })
  }

  function message() {
    if (state.mode === 'loading') return ''
    if (state.mode !== 'ready') return state.message
    if (result === 'shared') return t('已交给系统，请在相册中确认保存结果。')
    if (result === 'cancelled') return t('已取消，可再次打开系统菜单。')
    if (result === 'failed') return t('无法打开系统菜单，请重试或下载到文件。')
    return isAppleMobile(navigator)
      ? t('在系统菜单中选择「存储图像」，确认保存这批原图。')
      : t('在系统菜单中选择相册或图片保存应用。若没有合适的选项，可改用文件下载。')
  }

  return <>
    {state.mode === 'ready' && split && result !== 'shared' && <p>{offset
      ? t('已提交前 {n} 张，请继续保存剩余图片。', { n: offset }) : t('受单次分享限制，需要分批保存。')}</p>}
    {!fallback && <Button primary className="save-primary w-full" disabled={state.mode === 'loading' || result === 'sharing'} onClick={save}>{label()}</Button>}
    <p className="muted empty:hidden" role="status">{message()}</p>
    {!fallback && <Button className="save-option" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? t('收起下载选项') : t('其他下载方式')}
    </Button>}
    <div className="file-options" hidden={!fallback && !expanded}>
      <FileDownloads job={job} images={images.slice(offset)} primary={fallback} />
    </div>
  </>
}

function ImageBatch({ job, images, missing }: { job: Job; images: ImageFile[]; missing?: boolean }) {
  const [offset, advance] = useState(0)
  const allowShare = isMobile(navigator) && window.isSecureContext && typeof navigator.share === 'function' && typeof navigator.canShare === 'function'
  return <div className="save-content">
    {missing && <p className="muted">{t('部分图片下载失败，可在缩略图中重新选择失败项。')}</p>}
    <p>{t('共 {n} 张原图，保留原始格式。', { n: images.length })}</p>
    {allowShare ? <AlbumSave key={offset} job={job} images={images} offset={offset} advance={advance} /> : <>
      <p className="muted" role="status">{isMobile(navigator) ? t('当前浏览器不支持批量分享这些图片，可将原图下载到文件。') : t('图片将分别保存为独立文件，保留原格式。')}</p>
      <FileDownloads job={job} images={images} primary />
    </>}
  </div>
}

function FileDownloads({ job, images, primary }: { job: Job; images: ImageFile[]; primary: boolean }) {
  const individual = isAppleMobile(navigator)
  const [next, setNext] = useState(0), [requests, setRequests] = useState('')
  return <>
    <Button primary={primary} className={primary ? 'save-primary' : 'save-option'} disabled={individual && next === images.length} onClick={() => {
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
      <GlassPopoverContent className="file-menu" over="edge" side="top"><GlassPopoverTitle>{t('下载文件')}</GlassPopoverTitle>
        <div className="image-file-links">{images.map(image => <DownloadLink key={image.index} job={job} image={image}>{t('下载 {name}', { name: image.file.name })}</DownloadLink>)}</div>
        <GlassPopoverClose variant="solid">{t('关闭')}</GlassPopoverClose>
      </GlassPopoverContent></GlassPopover>
  </>
}
function useSingleFile(url: string, name: string, mime: string, isVideo: boolean, attempt: number) {
  const video = useRef<HTMLVideoElement>(null)
  const supportsShare = window.isSecureContext && typeof navigator.share === 'function' && typeof navigator.canShare === 'function'
  const [shared, setShared] = useState<File | null>(null), [loading, setLoading] = useState(supportsShare)
  const [localVideo, setLocalVideo] = useState('')
  const preparing = useRef<AbortController | null>(null)
  const preferDirect = () => preparing.current?.abort()
  useEffect(() => {
    const player = video.current
    const releasePlayer = () => {
      if (player) { player.pause(); player.removeAttribute('src'); player.load() }
    }
    if (!supportsShare) return releasePlayer
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), isVideo ? 600000 : 120000)
    let objectUrl = ''
    let active = true
    if (isVideo) preparing.current = controller
    setLoading(true)
    fetch(url, { credentials: 'same-origin', signal: controller.signal }).then(async response => {
      if (response.status !== 200 || response.headers.has('Content-Range')) return
      const length = Number(response.headers.get('Content-Length'))
      const blob = await response.blob()
      if (!active || controller.signal.aborted || !blob.size) return
      if (length && !response.headers.has('Content-Encoding') && length !== blob.size) return
      if (isVideo && (mime !== 'video/mp4' || blob.type.split(';')[0] !== mime)) return
      const item = new File([blob], name, { type: mime })
      if (isVideo) {
        objectUrl = URL.createObjectURL(item)
        setLocalVideo(objectUrl)
      }
      if (canShareFiles(navigator, window.isSecureContext, item)) setShared(item)
    }).catch(() => { /* Keep the direct file links available. */ }).finally(() => {
      clearTimeout(timeout)
      if (preparing.current === controller) preparing.current = null
      if (active) setLoading(false)
    })
    return () => {
      active = false; controller.abort(); clearTimeout(timeout)
      releasePlayer()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [mime, url, name, isVideo, supportsShare, attempt])
  return { shared, loading, video, localVideo, preferDirect, supportsShare }
}

function SingleSave({ job, index }: { job: Job; index: number }) {
  const file = job.files[index], url = imageFileUrl(job, { index }) + '?inline=1'
  const name = `captae-${job.id.slice(0, 8)}-${file.name}`
  const [status, setStatus] = useState('')
  const [attempt, retry] = useState(0)
  const { shared, loading, video, localVideo, preferDirect, supportsShare } = useSingleFile(url, name, file.mime, file.kind === 'video', attempt)
  // Until sharing is ready, show the existing thumbnail instead of starting a second MP4 request.
  const poster = job.entries?.some(entry => entry.n === file.entry && entry.preview)
    ? `/captae/api/jobs/${job.id}/previews/${file.entry}` : undefined
  return <div className="save-content">
    {file.kind === 'video' ? <video key={attempt} ref={video} className="save-preview" src={localVideo || url} controls playsInline poster={poster}
      onPlay={preferDirect} preload={supportsShare && !localVideo ? 'none' : 'metadata'} /> : <img className="save-preview" src={url} alt={t('长按图片保存')} />}
    <p className="muted">{file.kind === 'video' ? t('打开视频后，使用系统分享菜单选择保存视频；若没有该选项，请先下载文件，再从文件应用保存或导入相册。') : t('长按图片，选择存储图像或保存图片。安卓下载的图片是否自动显示在相册，取决于浏览器和系统。')}</p>
    <div className="actions"><FileLink href={localVideo || url} onClick={preferDirect} target="_blank" rel="noopener">{file.kind === 'video' ? t('打开视频') : t('打开原图')}</FileLink>
      <FileLink href={localVideo || imageFileUrl(job, { index })} onClick={preferDirect} download={name}>{t('下载到文件')}</FileLink></div>
    {file.kind === 'video' && supportsShare && !loading && !localVideo &&
      <Button className="save-option" onClick={() => retry(n => n + 1)}>{t('重新准备系统分享')}</Button>}
    {(shared || loading) && <Button primary className="save-primary" disabled={loading} onClick={async () => {
      const sharing = shareFile(navigator, shared)
      try { setStatus(await sharing === 'shared' ? t('已交给系统，请在相册中确认保存结果。') : t('已取消，可再次打开系统菜单。')) }
      catch { setStatus(t('系统分享不可用，请使用上方的打开或下载按钮。')) }
    }}>{loading ? t('正在准备系统分享…') : t('打开系统保存菜单')}</Button>}
    {status && <p className="muted" role="status">{status}</p>}
  </div>
}
function qualityHint(options: { value: string }[]) {
  const resolutions = options.filter(option => option.value !== 'auto')
  if (!resolutions.length) return t('没有可切换的清晰度，将按可用画质下载。')
  // A mixed selection can have a different maximum for each video.
  if (options[0].value === 'auto') return t('仅列出来源平台当前可用的画质。')
  const highest = resolutions[0].value
  return resolutions.length === 1 ? t('当前仅提供 {quality}。', { quality: highest })
    : t('共 {count} 种清晰度，最高 {quality}。', { count: resolutions.length, quality: highest })
}

export function SavePanels({ modal: active, close, prepare }: { modal: (Modal & { instance: number }) | null; close: () => void; prepare: (job: Job, entries: number[], quality: string) => Promise<void> }) {
  const [selection, setSelection] = useState<string | null>(null), [open, setOpen] = useState(false)
  const finalFocus = useRef(document.activeElement as HTMLElement)
  const last = useRef(active), closing = useRef(false)
  if (active) last.current = active
  const modal = active || last.current
  const qualities = modal?.kind === 'quality'
    ? qualityOptions(modal.job, modal.entries, t('自动选择')).map(q => ({ ...q, value: q.value || 'auto' })) : []
  const quality = selection ?? qualities[0]?.value
  useLayoutEffect(() => {
    if (!active) return
    finalFocus.current = document.activeElement as HTMLElement
    closing.current = false; setSelection(null); setOpen(true)
  }, [active])
  // Keep one SDK modal root mounted; content changes only after the previous exit.
  return <GlassDialog open={open} onOpenChange={value => { closing.current = !value; setOpen(value) }}
    onOpenChangeComplete={value => { if (!value && closing.current) { closing.current = false; close() } }}>
    <DialogContent className="save-dialog" finalFocus={() => finalFocus.current?.isConnected ? finalFocus.current : document.getElementById('share')}>
      <GlassDialogTitle>{modal?.kind === 'quality' ? t('选择下载清晰度') : modal?.kind === 'images' ? t('批量保存图片') : t('保存到手机')}</GlassDialogTitle>
      <div key={modal?.instance} className="min-h-0 overflow-y-auto dialog-body">
        {modal && (modal.kind === 'quality' ? <div className="save-content"><GlassSelect label={t('清晰度')} className="w-full" value={quality} onValueChange={setSelection}
          disabled={qualities.length === 1} options={qualities} />
          <p className="muted">{qualityHint(qualities)}</p></div>
          : modal.kind === 'images' ? <ImageBatch job={modal.job} images={modal.images} missing={modal.missing} /> : <SingleSave job={modal.job} index={modal.index} />)}
      </div>
      <GlassDialogFooter><GlassDialogClose className="dialog-dismiss">{modal?.kind === 'quality' ? t('取消') : t('关闭')}</GlassDialogClose>
        {modal?.kind === 'quality' && <GlassDialogClose variant="solid" className="dialog-confirm" action={() => prepare(modal.job, modal.entries, quality === 'auto' ? '' : quality)}>{t('开始下载')}</GlassDialogClose>}
      </GlassDialogFooter>
    </DialogContent>
  </GlassDialog>
}
