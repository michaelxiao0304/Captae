import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { HugeiconsIcon } from '@hugeicons/react'
import { Download04Icon, RefreshIcon } from '@hugeicons/core-free-icons'
import { t } from '../i18n.js'
import { isMobile, imageFiles, downloadImages } from '../save.js'
import { Button, Header, Panel, TextField } from './ui'
import { Gallery } from './Gallery'
import { SavePanels } from './SavePanels'
import { GlassToaster, toast } from './components/liquid-glass/glass-toast'
import { usePromotions } from './Promotions'
import * as model from './model'
import type { Job, Modal } from './types'

export function App() {
  const ads = usePromotions()
  const state = useSyncExternalStore(model.subscribe, model.snapshot)
  const [text, setText] = useState(''), [token, setToken] = useState('')
  const shareInput = useRef<HTMLInputElement>(null)
  function changeLink(value: string) {
    setText(value)
    if (value.trim()) model.resetRequest()
    else model.clearRead()
  }
  const [selections, setSelections] = useState<Record<string, number[]>>({})
  const [modal, setModalState] = useState<(Modal & { instance: number }) | null>(null)
  const modalSequence = useRef(0)
  const nextModal = useRef<Modal | null>(null)
  function setModal(value: Modal) {
    // A tap during the old pane's exit must not overlap two modal/focus lifecycles.
    if (modal) { nextModal.current = value; return }
    setModalState({ ...value, instance: ++modalSequence.current })
  }
  useEffect(() => {
    if (!modal && nextModal.current) {
      const value = nextModal.current; nextModal.current = null
      setModalState({ ...value, instance: ++modalSequence.current })
    }
  }, [modal])
  const pendingBatches = useRef(new Map<string, { images: number[]; videos: number[] }>())
  const mobile = isMobile(navigator)
  const job = model.displayJob(state.jobs.find(j => j.id === state.currentId))
  useEffect(model.start, [])
  function saveImages(target: Job, entries?: number[], automatic = false) {
    const images = imageFiles(target, entries)
    if (!images.length) return
    if (!mobile && automatic) { downloadImages(target, images); return }
    setModal({ kind: 'images', job: target, images, missing: !!entries && images.length < entries.length })
  }
  useEffect(() => {
    for (const [id, { images, videos }] of pendingBatches.current) {
      const target = state.jobs.find(j => j.id === id)
      if (target && model.pending.has(target.state)) continue
      if (id === state.currentId && modal) continue
      pendingBatches.current.delete(id)
      if (!target || id !== state.currentId || document.hidden || modal) continue
      if (images.length) saveImages(target, images, true)
      // Keep the mobile image dialog as the only overlay for mixed selections.
      const imageDialog = mobile && images.some(n => target.files.some(f => f.entry === n && f.kind === 'image'))
      if (!imageDialog && videos.length && videos.every(n => target.files.some(f => f.entry === n && f.kind === 'video'))) {
        toast.success(t('视频已就绪，点击卡片保存'))
      }
    }
  }, [state.jobs, state.currentId, modal])
  async function prepare(target: Job, entries: number[], quality: string) {
    const selected = target.entries?.filter(e => entries.includes(e.n)) || []
    pendingBatches.current.set(target.id, {
      images: selected.filter(e => e.kind === 'image').map(e => e.n),
      videos: selected.filter(e => e.kind === 'video').map(e => e.n),
    })
    const ok = await model.prepare(target, entries, quality)
    if (!ok) pendingBatches.current.delete(target.id)
    else setSelections(prev => ({ ...prev, [target.id]: (prev[target.id] || []).filter(n => !entries.includes(n)) }))
  }
  function choose(entries: number[]) {
    if (!job || !entries.length) return
    if (job.entries?.filter(e => entries.includes(e.n)).every(e => e.kind === 'image')) void prepare(job, entries, '')
    else setModal({ kind: 'quality', job, entries })
  }
  return <><Header />{ads.overlay}<main hidden={!!ads.overlay} onPointerDownCapture={ads.touch} onFocusCapture={ads.touch} onKeyDownCapture={ads.touch}>
    <section className="intro"><span className="eyebrow">Bilibili · X · Instagram · {t('小红书')} · {t('抖音')} · {t('微博图片')} · {t('直播吧短视频')} · Threads · TikTok</span>
      <h1>{t('让喜欢的内容，留在手边。')}</h1><p>{t('粘贴分享链接，下载图片、动图与视频。')}</p></section>
    {ads.banner}
    <form id="share-form" className="panel composer" onSubmit={event => {
      event.preventDefault()
      if (mobile) (document.activeElement as HTMLElement)?.blur()
      void model.read(text, token).catch(() => {})
    }}>
      <div className="share-input-row">
        <TextField ref={shareInput} id="share" label={t('分享链接')} value={text} onValueChange={changeLink}
          clearable={false} placeholder={t('粘贴链接，或包含链接的完整分享文案')}
          maxLength={4096} required inputMode="url" autoCapitalize="off" spellCheck={false} />
        <Button type="button" aria-label={t('清空分享链接')} disabled={!text} onClick={() => {
          changeLink(''); shareInput.current?.focus({ preventScroll: true })
        }}>{t('清空')}</Button>
      </div>
      {state.billing.enabled && <div id="token-field" className="form-field">
        <TextField id="access-token" label={t('单次 token')} type="password" value={token} required autoComplete="off" maxLength={100}
          onValueChange={value => { setToken(value); model.resetRequest() }} />
        <small>{t('请向提供方获取 token。首次提交绑定此浏览器；读取出素材即消耗，与是否下载无关，无素材不消耗。')}</small></div>}
      <div className="composer-bottom"><small>{t('可读取公开帖子，受限内容以平台返回结果为准。')}</small>
        <Button id="read" primary type="submit" disabled={state.reading} aria-busy={state.reading}>{t('读取链接')}</Button></div>
    </form>
    {state.error && <p id="error" className="error" role="alert">{state.error}</p>}
    <div className="workspace"><Panel className="result"><div id="result" data-job-id={job?.id}>
      {job ? <><div className="result-heading"><span className="eyebrow">{t('下载任务')}</span><h2>{job.title || t('新任务')}</h2></div>
        <p className={`status ${job.error ? 'fail' : ''}`} role="status">{job.error ? model.message(job.error) : model.stateLabel(job)}</p>
        {!!job.entries?.length && <Gallery key={job.id} job={job} selected={selections[job.id] || []} busy={state.preparing}
          onSelect={n => setSelections(prev => { const list = prev[job.id] || []; return { ...prev, [job.id]: list.includes(n) ? list.filter(v => v !== n) : [...list, n] } })}
          onDownload={choose} onSave={index => {
            if (mobile) setModal({ kind: 'single', job, index })
            else downloadImages(job, [{ file: job.files[index], index }])
          }} onSaveImages={() => saveImages(job)} />}
        {job.state === 'failed' && job.error !== 'no_media' && <p className="muted">{t('可以粘贴其他链接重试，或稍后重新读取。')}</p>}
      </> : <div className="empty"><HugeiconsIcon icon={Download04Icon} size={32} /><h2>{t('文件会出现在这里')}</h2><p>{t('选择素材后，即可保存图片或视频。')}</p></div>}
    </div></Panel>
    <aside className="panel history"><div className="section-head"><h2>{t('最近的任务')}</h2>
      <Button size="md" className="w-10 !px-0" icon={<HugeiconsIcon icon={RefreshIcon} />} aria-label={t('刷新')} onClick={model.refresh} /></div>
      <div id="history">{state.jobs.length ? state.jobs.map(raw => { const item = model.displayJob(raw)!
        return <div key={item.id} className="history-item" data-current={item.id === state.currentId}>
          <Button size="md" className="w-full" onClick={() => model.setCurrent(item.id)} aria-pressed={item.id === state.currentId}>
            <span className="job-title">{item.title || t('新任务')}</span></Button>
          <span className="job-state">{item.error === 'no_media' ? model.message(item.error) : model.stateLabel(item)}</span></div>
      }) : <p className="muted">{t('暂无任务，粘贴链接开始。')}</p>}</div>
    </aside></div>
    <footer><p>{t('文件保留约 1 小时，每个任务最多 48 项、合计 190 MiB。')}</p><p>{t('手机保存需要在系统菜单中确认，网页无法自动写入相册。')}</p>
      <a href="https://github.com/michaelxiao0304/Captae/tree/codex/wechat-miniapp" target="_blank" rel="noopener">{t('开源代码')}</a> · AGPL-3.0-or-later</footer>
  </main><SavePanels modal={modal} close={() => setModalState(current => current === modal ? null : current)} prepare={prepare} />
    <GlassToaster gather={false} tint={1} align="center" labels={{ less: t('收起'), clear: t('清空') }} /></>
}
