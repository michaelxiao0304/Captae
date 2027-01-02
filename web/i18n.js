import en from './en.js'
const english = !(navigator.language || 'zh').toLowerCase().startsWith('zh')
export function t(text, values = {}) {
  const translated = english ? en[text] || text : text
  return translated.replace(/\{([A-Za-z_][A-Za-z0-9_]*)\}/g, (match, key) =>
    Object.prototype.hasOwnProperty.call(values, key) ? String(values[key]) : match)
}
export function translatePage() {
  document.documentElement.lang = english ? 'en' : 'zh-CN'
  document.querySelectorAll('[data-i18n]').forEach(node => { node.textContent = t(node.dataset.i18n) })
  document.querySelectorAll('[data-placeholder]').forEach(node => { node.placeholder = t(node.dataset.placeholder) })
  document.querySelectorAll('[data-aria-label]').forEach(node => { node.setAttribute('aria-label', t(node.dataset.ariaLabel)) })
}
