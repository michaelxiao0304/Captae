import { useEffect, useState, type FormEvent } from 'react'
import { AdCard, type Creative } from './Promotions'
import { Switch } from './components/liquid-glass/controls/Switch'
import { Button, Panel } from './ui'
import { t } from '../i18n.js'

type Channel = 'miniapp' | 'web'
type Slot = 'entry' | 'home_top'
type Campaign = Creative & { channel: Channel; slot: Slot; start: number; end: number; priority: number }
type Version = { version: number; published: number; content: Campaign }
type Row = { id: number; draft: Campaign | null; live: Campaign | null; history: Version[] }
type Dashboard = { revision: number; switches: Record<string, boolean>; campaigns: Row[]; hosts: string[] }
type Props = { api: <T>(method: string, path: string, data?: unknown) => Promise<T>; logout: () => void }
type Editor = { id?: number; content: Campaign }
const channelName = { miniapp: t('微信小程序'), web: t('网页') }
const slots = { entry: t('独立首页'), home_top: t('主页上方') }
const positions = [
  ['miniapp.entry', t('小程序首页')], ['miniapp.home_top', t('小程序横幅')],
  ['web.entry', t('网页首页')], ['web.home_top', t('网页横幅')],
]
const empty: Campaign = { channel: 'miniapp', slot: 'entry', title: '', brand: '', image: '', desktop: '', detail: '', url: '', start: 0, end: 0, priority: 0 }
const asset = (name: string) => '/captae/admin/api/promotions/images/' + name
const format = (seconds: number) => seconds ? new Date((seconds + 28800) * 1000).toISOString().slice(0,16) : ''
const parse = (input: string) => input ? Date.parse(input + '+08:00') / 1000 : 0
const time = (n: number) => format(n).replace('T',' ')
const errors: Record<string,string> = {
  conflict: t('另一位管理员已更新配置，请刷新后重试。'),
  schedule_conflict: t('同一广告位已有重叠排期，请调整时间或优先级。'),
  bad_request: t('请检查图片格式、起止时间、内容长度与链接域名。'),
  too_large: t('图片不能超过 2 MiB。'),
}
function selected(rows: Row[], position: string, now: number, omit?: number) {
  return rows.filter(row => row.id !== omit).map(row => row.live).filter((ad): ad is Campaign =>
    !!ad && ad.channel + '.' + ad.slot === position && ad.start <= now && (!ad.end || now < ad.end)
  ).sort((a,b) => b.priority - a.priority)[0]
}

export function PromotionAdmin({ api, logout }: Props) {
  const [data, setData] = useState<Dashboard>()
  const [editor, setEditor] = useState<Editor>()
  const [error, setError] = useState(''), [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [now, setNow] = useState(() => Math.floor(Date.now()/1000))
  async function perform(fn: () => Promise<void>) {
    if (busy) return
    setBusy(true); setError(''); setMessage('')
    try { await fn(); setNow(Math.floor(Date.now()/1000)) }
    catch (e) { setError(errors[e instanceof Error ? e.message : ''] || t('操作未完成，请稍后重试。')) }
    finally { setBusy(false) }
  }
  function refresh() {
    return perform(async () => { setData(await api<Dashboard>('GET', 'promotions')) })
  }
  useEffect(() => {
    void refresh()
    const timer = setInterval(() => setNow(Math.floor(Date.now()/1000)), 15000)
    return () => clearInterval(timer)
  }, [])
  function change(action: string, values: object) {
    return perform(async () => {
      const response = await api<Dashboard>('POST', 'promotions', { revision: data?.revision, action, ...values })
      setData(response)
      if (action !== 'switch') setEditor(undefined)
      setMessage(action === 'draft' ? t('草稿已保存，未影响当前投放。') : t('配置已更新。'))
    })
  }
  function toggle(key: string, label: string) {
    return <Switch label={label} checked={!!data?.switches[key]} disabled={busy}
      onChange={enabled => change('switch', { key, enabled })} />
  }
  function edit(content: Campaign, id?: number) {
    setMessage(''); setError(''); setEditor({ id, content })
  }
  function upload(key: 'image' | 'desktop', file: File) {
    return perform(async () => {
      if (file.size > 2097152) throw new Error('too_large')
      const result = await api<{ asset: string }>('POST', 'promotions/upload', file)
      setEditor(current => current && ({ ...current, content: { ...current.content, [key]: result.asset } }))
    })
  }
  const feedback = <>{error && <p role="alert" className="error">{error}</p>}{message && <p role="status">{message}</p>}</>
  return <div className="ads-console">
    <Panel className="admin-form">
      <div className="section-head">
        {data && toggle('all', t('全部广告'))}
        <div className="ad-tools"><Button size="md" disabled={busy} onClick={refresh}>{t('刷新')}</Button>
          <Button size="md" disabled={busy} onClick={logout}>{t('退出登录')}</Button></div>
      </div>
      {data && <>
        <p className="muted">{data.switches.all ? t('总开关已开启，仅展示已开启且在排期内的广告。') : t('总开关已关闭，两端均不展示广告。以下设置会保留。')}</p>
        <div className="ad-positions">{positions.map(([key,label]) => {
          const ad = selected(data.campaigns,key,now)
          return <div className="ad-position" key={key}>
            {toggle(key,label)}
            <div className="muted">{ad ? (data.switches.all && data.switches[key] ? t('展示中') : t('未展示')) + ' · ' + ad.title : t('暂无有效排期')}</div>
          </div>
        })}</div>
      </>}
      {!editor && feedback}
    </Panel>
    {data && (editor ? <EditorForm key={editor.id ?? 'new'} editor={editor} hosts={data.hosts} busy={busy}
      set={content => setEditor({ ...editor, content })} upload={upload}
      cancel={() => { setError(''); setEditor(undefined) }} save={action => change(action, { id: editor.id, campaign: editor.content })}>
      {feedback}
    </EditorForm> : <Panel className="admin-form">
      <div className="section-head"><h2>{t('广告素材与排期')}</h2><Button primary disabled={busy} onClick={() => edit(empty)}>{t('新建广告')}</Button></div>
      <small>{t('时间按北京时间显示。优先级高的广告优先展示。')}</small>
      {!data.campaigns.length && <p className="muted">{t('尚未添加广告。可先保存草稿，再预览发布。')}</p>}
      {data.campaigns.map(row => {
        const ad = row.draft || row.live || row.history[0].content
        const live = row.live
        const position = live && live.channel + '.' + live.slot
        const next = position && selected(data.campaigns, position, now, row.id)
        return <article className="ad-row" key={row.id}>
          <img src={asset(ad.image)} alt="" loading="lazy" />
          <div><strong>{ad.title}</strong><p className="muted">{ad.brand} · {channelName[ad.channel]} · {slots[ad.slot]} {row.draft && t('（草稿）')}</p>
            {live ? <p className="muted">{t('已发布')} · {live.title} · {channelName[live.channel]} · {slots[live.slot]} · {time(live.start) || t('立即')} — {time(live.end) || t('长期')} · {t('优先级')} {live.priority}</p> : row.history.length > 0 && <p>{t('已暂停')}</p>}
            {live && <small>{t('暂停后候选')} · {next ? next.title : t('无')}</small>}
          </div>
          <div className="ad-tools">
            <Button disabled={busy} size="md" onClick={() => edit(ad,row.id)}>{t('编辑')}</Button>
            <Button disabled={busy} size="md" onClick={() => edit(ad)}>{t('复制')}</Button>
            {live && <Button disabled={busy} size="md" onClick={() => change('pause',{id:row.id})}>{t('暂停')}</Button>}
          </div>
          {!!row.history.length && <details><summary>{t('发布历史')}</summary>
            {row.history.map(v => <div className="ad-history" key={v.version}>
              <img loading="lazy" src={asset(v.content.image)} alt=""/>
              <span>v{v.version} · {time(v.published)} · {v.content.title}</span>
              <Button size="md" disabled={busy} onClick={() => edit(v.content,row.id)}>{t('载入此版本')}</Button>
            </div>)}
          </details>}
        </article>
      })}
    </Panel>)}
  </div>
}

type FormProps = {
  editor: Editor; hosts: string[]; busy: boolean; children: React.ReactNode
  set: (next: Campaign) => void; cancel: () => void; save: (action: string) => void
  upload: (key: 'image' | 'desktop', file: File) => void
}
function EditorForm({ editor, hosts, busy, set, upload, cancel, save, children }: FormProps) {
  const ad = editor.content
  const [preview, setPreview] = useState('mobile')
  const [action, setAction] = useState(ad.url ? 'url' : ad.detail ? 'detail' : 'none')
  const web = ad.channel === 'web'
  function update(patch: Partial<Campaign>) { set({ ...ad, ...patch }) }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    save((event.nativeEvent as SubmitEvent).submitter?.id === 'publish-ad' ? 'publish' : 'draft')
  }
  function imageField(key: 'image' | 'desktop', label: string) {
    return <label>{label}
      <input id={'ad-' + key} type="file" accept="image/png,image/jpeg,image/webp" onChange={event => {
        const file = event.target.files?.[0]; event.target.value = ''
        if (file) upload(key, file)
      }}/>
      {ad[key] && <img src={asset(ad[key])} alt={label} className="ad-thumb" />}
    </label>
  }
  function dateField(key: 'start' | 'end', label: string) {
    return <label>{label}<input type="datetime-local" value={format(ad[key])} max="2099-12-31T23:59"
      onChange={e => update({ [key]: parse(e.target.value) })}/></label>
  }
  const mode = ad.slot === 'entry' ? 'entry' : 'strip'
  return <form id="ad-editor" className="panel admin-form" onSubmit={submit}>
    <h2>{editor.id ? t('编辑广告') : t('新建广告')}</h2>
    <fieldset disabled={busy} className="ad-fields">
      <label>{t('投放端')}<select id="ad-channel" value={ad.channel} onChange={e => {
        const channel = e.target.value as Channel
        if (channel === 'miniapp' && action === 'url') setAction('none')
        update({ channel, url: '', desktop: '' }); setPreview('mobile')
      }}>{Object.entries(channelName).map(([id,name]) => <option key={id} value={id}>{name}</option>)}</select></label>
      <label>{t('广告位')}<select id="ad-slot" value={ad.slot} onChange={e => update({slot:e.target.value as Slot})}>
        {Object.entries(slots).map(([id,name]) => <option key={id} value={id}>{name}</option>)}</select></label>
      <label>{t('广告主')}<input value={ad.brand} maxLength={32} required onChange={e => update({brand:e.target.value})}/></label>
      <label>{t('广告标题')}<input value={ad.title} maxLength={48} required onChange={e => update({title:e.target.value})}/></label>
      {imageField('image',t('主图'))}
      {web && <div>{imageField('desktop',t('电脑横图（选填）'))}
        {ad.desktop && <button type="button" className="ad-link" onClick={() => update({desktop:''})}>{t('使用主图')}</button>}</div>}
      <small className="ad-span">{t('支持 JPG、PNG、静态 WebP，单张不超过 2 MiB 和 800 万像素。请上传有权使用的素材。')}</small>
      <label>{t('点击行为')}<select value={action} onChange={e => { setAction(e.target.value); update({detail:'',url:''}) }}>
        <option value="none">{t('仅展示')}</option><option value="detail">{t('站内详情')}</option>
        {web && <option value="url">{t('跳转网页')}</option>}</select></label>
      <label>{t('优先级')}<input type="number" min="0" max="99" required value={ad.priority} onChange={e => update({priority:Number(e.target.value)})}/></label>
      {action === 'detail' && <label className="ad-span">{t('详情正文')}<textarea rows={4} value={ad.detail} required maxLength={600} onChange={e => update({detail:e.target.value})}/></label>}
      {action === 'url' && <label className="ad-span">{t('HTTPS 地址')}<input type="url" value={ad.url} maxLength={600} required placeholder={'https://' + hosts[0] + '/'} onChange={e => update({url:e.target.value})}/><small>{t('允许的域名')} · {hosts.join('、')}</small></label>}
      {dateField('start', t('开始时间（留空立即）'))}{dateField('end', t('结束时间（留空长期）'))}
      <small className="ad-span">{t('时间按北京时间显示。优先级高的广告优先展示。')}</small>
    </fieldset>
    {ad.image && <div className="ad-proof">
      <div className="ad-tools"><strong>{t('预览')}</strong>
        {web ? <><button type="button" aria-pressed={preview === 'mobile'} onClick={() => setPreview('mobile')}>{t('手机网页')}</button>
          <button type="button" aria-pressed={preview === 'pc'} onClick={() => setPreview('pc')}>{t('电脑网页')}</button></> : t('微信小程序')}</div>
      <div className={'ad-preview ' + (preview === 'pc' ? '' : 'ad-narrow') + (web ? '' : ' ad-mini')}>
        <AdCard ad={{ ...ad, src: asset(preview === 'pc' && ad.desktop || ad.image) }} mode={mode} />
      </div>
    </div>}
    {children}
    <div className="ad-tools">
      <Button type="button" disabled={busy} onClick={cancel}>{t('取消')}</Button>
      <Button type="submit" disabled={busy || !ad.image}>{t('保存草稿')}</Button>
      <Button primary id="publish-ad" type="submit" disabled={busy || !ad.image}>{t('发布广告')}</Button>
    </div>
  </form>
}
