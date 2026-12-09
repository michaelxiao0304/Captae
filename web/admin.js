import { t, translatePage } from '../i18n.js'
translatePage()
const $ = id => document.getElementById(id)
let enabled = false
const errors = { login_failed: t('用户名或密码错误。'), unauthorized: t('请先登录管理控制台。'),
  https_required: t('管理和收费功能需要 HTTPS，或通过本机 SSH 隧道访问。'),
  rate_limited: t('尝试过于频繁，请 15 分钟后重试。'), admin_unavailable: t('管理账号尚未配置，请联系维护者。'),
  conflict: t('状态已经变化，请刷新后重试。'), forbidden: t('请求来源校验失败，请刷新页面。') }
function show(error) { $('admin-error').hidden = !error; $('admin-error').textContent = error ? errors[error.message] || t('操作未完成，请稍后重试。') : '' }
function loggedIn(value) {
  $('console').hidden = !value; $('login-form').hidden = value
  if (!value) { $('issued-tokens').value = ''; $('issued').hidden = true; $('password-form').reset() }
}
async function api(method, path, data) {
  if (location.protocol !== 'https:' && !['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)) throw new Error('https_required')
  const response = await fetch('./api/' + path, { method, credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-Captae-Request': '1' },
    body: data === undefined ? undefined : JSON.stringify(data) })
  const body = await response.json()
  if (!response.ok) { if (response.status === 401) loggedIn(false); throw new Error(body.error) }
  return body
}
async function run(button, action) {
  if (button.disabled) return
  button.disabled = true; show(null)
  try { await action() } catch (error) { show(error) } finally { button.disabled = false }
}
function row(text, detail) {
  const item = document.createElement('div'); item.className = 'admin-item'
  const label = document.createElement('strong'); label.textContent = text
  const meta = document.createElement('p'); meta.className = 'muted'; meta.textContent = detail
  item.append(label, meta); return item
}
async function refresh() {
  const config = await api('GET', 'settings'); enabled = config.enabled; loggedIn(true)
  $('charging-state').textContent = enabled ? t('收费已开启') : t('收费已关闭')
  $('toggle-charging').textContent = enabled ? t('关闭收费') : t('开启收费')
  $('payment-readiness').textContent = config.paymentReady ? t('微信支付凭据已配置，仍需完成真实支付验收。') : t('微信支付尚未配置；收费开启后，小程序会提示暂不可支付。')
  const { tokens } = await api('GET', 'tokens')
  $('token-list').replaceChildren()
  const states = { available: t('可用'), reserved: t('读取中'), used: t('已消耗'), revoked: t('已撤销') }
  for (const token of tokens) {
    const item = row(token.prefix + '…', [states[token.state], token.bound ? t('已绑定浏览器') : t('未绑定'), token.note,
      new Date(token.created * 1000).toLocaleString()].filter(Boolean).join(' · '))
    if (['available', 'reserved'].includes(token.state)) {
      const button = document.createElement('button'); button.className = 'secondary'; button.textContent = t('撤销')
      button.onclick = () => run(button, async () => { await api('POST', 'tokens/' + token.id + '/revoke', {}); await refresh() })
      item.append(button)
    }
    $('token-list').append(item)
  }
  if (!tokens.length) $('token-list').textContent = t('暂无 token。')
  const { orders } = await api('GET', 'orders')
  $('order-list').replaceChildren()
  for (const order of orders) {
    const status = order.reconciliation ? t('已收款，任务不可用，请核对并在商户平台退款。') : order.state === 'paid' ? t('已支付') : t('待确认支付')
    $('order-list').append(row(order.id, '¥0.50 · ' + status + ' · ' + new Date(order.created * 1000).toLocaleString()))
  }
  if (!orders.length) $('order-list').textContent = t('暂无支付订单。')
}
$('login-form').onsubmit = event => { event.preventDefault(); run(event.submitter, async () => {
  await api('POST', 'login', { username: $('username').value, password: $('password').value })
  $('password').value = ''; await refresh()
}) }
$('logout').onclick = () => run($('logout'), async () => { await api('POST', 'logout', {}); loggedIn(false) })
$('toggle-charging').onclick = () => {
  if (!enabled) { $('billing-confirm').showModal(); return }
  run($('toggle-charging'), async () => { await api('POST', 'settings', { enabled: false }); await refresh() })
}
$('cancel-on').onclick = () => $('billing-confirm').close()
$('confirm-on').onclick = () => run($('confirm-on'), async () => {
  await api('POST', 'settings', { enabled: true }); $('billing-confirm').close(); await refresh()
})
$('issue-form').onsubmit = event => { event.preventDefault(); run(event.submitter, async () => {
  const result = await api('POST', 'tokens', { count: Number($('token-count').value), note: $('token-note').value })
  $('issued-tokens').value = result.tokens.map(item => item.token).join('\n'); $('issued').hidden = false
  await refresh(); $('issued-tokens').focus(); $('issued-tokens').select()
}) }
$('copy-tokens').onclick = () => run($('copy-tokens'), async () => {
  $('issued-tokens').focus(); $('issued-tokens').select()
  if (navigator.clipboard) { await navigator.clipboard.writeText($('issued-tokens').value); $('copy-tokens').textContent = t('已复制') }
})
$('refresh-tokens').onclick = () => run($('refresh-tokens'), refresh)
$('password-form').onsubmit = event => { event.preventDefault(); run(event.submitter, async () => {
  await api('POST', 'password', { current: $('old-password').value, password: $('new-password').value }); loggedIn(false)
}) }
refresh().catch(error => { if (error.message !== 'unauthorized') show(error) })
