import { useEffect, useState } from 'react'
import { Switch } from './components/liquid-glass/controls/Switch'
import { GlassDialog, GlassDialogTitle, GlassDialogDescription, GlassDialogFooter, GlassDialogClose } from './components/liquid-glass/glass-dialog'
import { Button, DialogContent, Header, Panel, TextField } from './ui'
import { request } from './model'
import { t } from '../i18n.js'
import type { Billing } from './types'
import { PromotionAdmin } from './PromotionAdmin'

type Token = { id: string; prefix: string; state: string; bound: boolean; note: string; created: number }
type Order = { id: string; amount: number; reconciliation: boolean; state: string; created: number }
const errors: Record<string, string> = {
  login_failed: t('用户名或密码错误。'), unauthorized: t('请先登录管理控制台。'),
  https_required: t('管理和收费功能需要 HTTPS，或通过本机 SSH 隧道访问。'),
  rate_limited: t('尝试过于频繁，请 15 分钟后重试。'), admin_unavailable: t('管理账号尚未配置，请联系维护者。'),
  conflict: t('状态已经变化，请刷新后重试。'), forbidden: t('请求来源校验失败，请刷新页面。')
}
export function Admin() {
  const [logged, setLogged] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState('')
  const [config, setConfig] = useState<Billing>({ enabled: false }), [confirm, setConfirm] = useState(false)
  const [username, setUsername] = useState('admin'), [password, setPassword] = useState('')
  const [count, setCount] = useState('1'), [note, setNote] = useState(''), [issued, setIssued] = useState(''), [copied, setCopied] = useState(false)
  const [current, setCurrent] = useState(''), [next, setNext] = useState('')
  const [tokens, setTokens] = useState<Token[]>([]), [orders, setOrders] = useState<Order[]>([])
  function logout() { setLogged(false); setIssued(''); setCurrent(''); setNext(''); setPassword(''); setConfirm(false); setTokens([]); setOrders([]) }
  async function api<T>(method: string, path: string, data?: unknown): Promise<T> {
    if (location.protocol !== 'https:' && !['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)) throw new Error('https_required')
    try { return await request('/captae/admin/api/', method, path, data) }
    catch (e) { if (e instanceof Error && e.message === 'unauthorized') logout(); throw e }
  }
  async function refresh() {
    const settings = await api<Billing>('GET', 'settings'); setConfig(settings); setLogged(true)
    const result = await api<{ tokens: Token[] }>('GET', 'tokens'); setTokens(result.tokens)
    const payments = await api<{ orders: Order[] }>('GET', 'orders'); setOrders(payments.orders)
  }
  async function run(action: () => Promise<void>) {
    if (busy) return
    setBusy(true); setError('')
    try { await action() } catch (e) { setError(errors[e instanceof Error ? e.message : ''] || t('操作未完成，请稍后重试。')) }
    finally { setBusy(false) }
  }
  useEffect(() => { void refresh().catch(e => { if (e.message !== 'unauthorized') setError(errors[e.message] || t('操作未完成，请稍后重试。')) }) }, [])
  const states: Record<string, string> = { available: t('可用'), reserved: t('读取中'), used: t('已消耗'), revoked: t('已撤销') }
  const [ads, setAds] = useState(false)
  return <><Header admin /><main className="admin-main"><section className="intro"><span className="eyebrow">{t('控制台')}</span>
    <div className="section-head admin-title"><h1>{logged && ads ? t('广告管理') : t('使用与收费管理')}</h1>
      {logged && <Button size="md" onClick={() => { setError(''); setAds(!ads) }}>{ads ? t('使用与收费管理') : t('广告管理')}</Button>}
    </div></section>
    {error && <p id="admin-error" role="alert" className="error">{error}</p>}
    {!logged ? <form id="login-form" className="panel admin-form login-panel" onSubmit={e => { e.preventDefault(); void run(async () => {
      await api('POST', 'login', { username, password }); setPassword(''); await refresh()
    }) }}><h2>{t('管理员登录')}</h2>
      <TextField label={t('用户名')} value={username} onValueChange={setUsername} autoComplete="username" required maxLength={80} />
      <TextField label={t('密码')} type="password" value={password} onValueChange={setPassword} autoComplete="current-password" required maxLength={128} />
      <Button primary type="submit" disabled={busy}>{t('登录')}</Button>
    </form> : ads ? <PromotionAdmin api={api} logout={() => run(async () => { await api('POST', 'logout', {}); logout() })} /> : <div id="console" className="admin-grid">
      <Panel className="admin-form wide"><div className="section-head"><h2>{t('网页收费开关')}</h2><Button size="md" disabled={busy} onClick={() => run(async () => { await api('POST', 'logout', {}); logout() })}>{t('退出登录')}</Button></div>
        <div className="billing-row"><p id="charging-state" role="status">{config.enabled ? t('收费已开启') : t('收费已关闭')}</p>
          <Switch checked={config.enabled || confirm} disabled={busy} label={config.enabled ? t('关闭收费') : t('开启收费')} onChange={value => {
            if (value) setConfirm(true)
            else void run(async () => { await api('POST', 'settings', { enabled: false }); await refresh() })
          }} /></div>
        <p>{t('网页读取到可下载的素材时消耗一个 token，无素材不消耗。')}</p>
        <p className="muted">{t('开关仅影响网页新任务，小程序始终免费。')}</p>
      </Panel>
      <form className="panel admin-form" id="issue-form" onSubmit={e => { e.preventDefault(); void run(async () => {
        const result = await api<{ tokens: { token: string }[] }>('POST', 'tokens', { count: Number(count), note })
        setIssued(result.tokens.map(item => item.token).join('\n')); setCopied(false); await refresh()
      }) }}><h2>{t('生成网页 token')}</h2><p className="muted">{t('首次提交绑定当前浏览器，有素材即消耗；无素材或解析失败可重试。')}</p>
        <TextField label={t('数量（1–100）')} type="number" value={count} onValueChange={setCount} min={1} max={100} required clearable={false} />
        <TextField label={t('备注（选填）')} value={note} onValueChange={setNote} maxLength={120} />
        <Button primary type="submit" disabled={busy}>{t('生成 token')}</Button>
        {issued && <div id="issued" className="save-content"><p className="muted">{t('完整 token 仅显示这一次，请复制后交给使用者。')}</p>
          <pre id="issued-tokens" tabIndex={0}>{issued}</pre>
          <Button onClick={() => run(async () => { await navigator.clipboard.writeText(issued); setCopied(true) })}>{copied ? t('已复制') : t('复制 token')}</Button></div>}
      </form>
      <form className="panel admin-form" id="password-form" onSubmit={e => { e.preventDefault(); void run(async () => {
        await api('POST', 'password', { current, password: next }); logout()
      }) }}><h2>{t('修改管理密码')}</h2>
        <TextField label={t('当前密码')} type="password" value={current} onValueChange={setCurrent} autoComplete="current-password" required maxLength={128} />
        <TextField label={t('新密码（至少 8 位）')} type="password" value={next} onValueChange={setNext} autoComplete="new-password" required minLength={8} maxLength={128} />
        <Button type="submit" disabled={busy}>{t('修改并重新登录')}</Button>
      </form>
      <Panel><div className="section-head"><h2>{t('最近 500 个 token')}</h2><Button size="md" disabled={busy} onClick={() => run(refresh)}>{t('刷新')}</Button></div>
        <div className="admin-list" id="token-list">{tokens.length ? tokens.map(token => <div className="admin-item" key={token.id}>
          <div><strong>{token.prefix}…</strong><p className="muted">{[states[token.state], token.bound ? t('已绑定浏览器') : t('未绑定'), token.note, new Date(token.created * 1000).toLocaleString()].filter(Boolean).join(' · ')}</p></div>
          {['available', 'reserved'].includes(token.state) && <Button size="md" disabled={busy} onClick={() => run(async () => { await api('POST', `tokens/${token.id}/revoke`, {}); await refresh() })}>{t('撤销')}</Button>}
        </div>) : <p className="muted">{t('暂无 token。')}</p>}</div>
      </Panel>
      {orders.length > 0 && <Panel><h2>{t('最近 100 笔历史订单')}</h2><div className="admin-list" id="order-list">{orders.map(order => <div className="admin-item" key={order.id}><div><strong>{order.id}</strong>
        <p className="muted">¥{(order.amount / 100).toFixed(2)} · {order.reconciliation ? t('已收款，任务不可用，请核对并在商户平台退款。') : order.state === 'paid' ? t('已支付') : t('待确认支付')} · {new Date(order.created * 1000).toLocaleString()}</p>
      </div></div>)}</div></Panel>}
    </div>}
  </main><GlassDialog alert open={confirm} onOpenChange={setConfirm}><DialogContent>
    <GlassDialogTitle>{t('开启收费')}</GlassDialogTitle><GlassDialogDescription className="dialog-description">{t('开启后，读取链接需要 token。仅对网页新任务生效，小程序继续免费使用。')}</GlassDialogDescription>
    <GlassDialogFooter><GlassDialogClose className="dialog-dismiss">{t('取消')}</GlassDialogClose><GlassDialogClose variant="solid" className="dialog-confirm" disabled={busy} action={() => run(async () => { await api('POST', 'settings', { enabled: true }); await refresh() })}>{t('确认开启')}</GlassDialogClose></GlassDialogFooter>
  </DialogContent></GlassDialog></>
}
