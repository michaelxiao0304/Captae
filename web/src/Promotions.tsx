import { useEffect, useState } from 'react'
import { createPromotions } from '../../miniapp/lib/promotions.js'
import { t } from '../i18n.js'
import { Button } from './ui'

export type Creative = { title: string; brand: string; detail: string; url: string; image: string; desktop: string }
type Card = Creative & { src: string }
type View = { promoEntry: Card | null; promoTop: Card | null; promoDetail: Card | null }

async function fetchConfig() {
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), 2000)
  try {
    const res = await fetch('/v1/promotions?channel=web', { credentials: 'omit', cache: 'no-store', signal: controller.signal })
    if (!res.ok) throw new Error('unavailable')
    return await res.json()
  } finally { clearTimeout(timeout) }
}
function preload(path: string) {
  const image = new Image()
  image.src = path
  return image.decode().then(() => path)
}
export function usePromotions() {
  const [view, render] = useState<View>({ promoEntry: null, promoTop: null, promoDetail: null })
  const [controller] = useState(() => createPromotions({
    fetchConfig, preload, render, desktop: window.matchMedia('(min-width: 768px)').matches,
    read: (key: string) => localStorage.getItem(key),
    write: (key: string, day: string) => localStorage.setItem(key, day),
  }))
  useEffect(() => {
    if (location.hash || location.search) controller.touch()
    const change = () => { if (document.hidden) controller.hide(); else void controller.show() }
    change()
    document.addEventListener('visibilitychange', change)
    return () => { document.removeEventListener('visibilitychange', change); controller.hide() }
  }, [controller])
  const { promoEntry, promoTop, promoDetail } = view
  const splash = promoDetail || promoEntry
  return {
    touch: controller.touch,
    overlay: splash && <main className="ad-landing">
      <div className="ad-actions"><Button size="md" onClick={controller.enter}>{t('关闭广告')}</Button></div>
      <AdCard ad={splash} mode={promoDetail ? 'detail' : 'entry'} close={controller.enter} info={() => controller.info('entry')} />
      <Button primary onClick={controller.enter}>{promoDetail ? t('返回存图咪') : t('进入存图咪')}</Button>
    </main>,
    banner: !splash && promoTop && <div className="ad-strip-wrap">
      <AdCard ad={promoTop} mode="strip" close={controller.dismiss} info={() => controller.info('home_top')} />
    </div>,
  }
}

type CardProps = { ad: Card; mode: 'detail' | 'entry' | 'strip'; close?: () => void; info?: () => void }
export function AdCard({ ad, mode, close, info }: CardProps) {
  const banner = mode === 'strip'
  return <section className={'panel ad-card ad-' + mode} aria-label={t('广告')}>
    <img src={ad.src} alt="" onError={close} />
    <div className="ad-copy">
      <div className="ad-credit"><span>{t('广告')}</span> {ad.brand}</div>
      <h2>{ad.title}</h2>
      {mode === 'detail' ? <p>{ad.detail}</p> : ad.url && ad.url.startsWith('https://') && info ?
        <a className="ad-link" href={ad.url} target="_blank" rel="noopener noreferrer">{t('查看详情')} ↗</a> :
        (ad.detail || ad.url) && <button className="ad-link" type="button" disabled={!info} onClick={info}>{t('查看详情')}</button>}
    </div>
    {banner && <button type="button" aria-label={t('关闭广告')} className="ad-x" disabled={!close} onClick={close}>×</button>}
  </section>
}
