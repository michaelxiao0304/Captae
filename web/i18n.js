import en from './en.js'
const english = !(navigator.language || 'zh').toLowerCase().startsWith('zh')
export function t(text) { return english ? en[text] || text : text }
export function translatePage() {
  document.documentElement.lang = english ? 'en' : 'zh-CN'
  document.querySelectorAll('[data-i18n]').forEach(node => { node.textContent = t(node.dataset.i18n) })
  document.querySelectorAll('[data-placeholder]').forEach(node => { node.placeholder = t(node.dataset.placeholder) })
  document.querySelectorAll('[data-aria-label]').forEach(node => { node.setAttribute('aria-label', t(node.dataset.ariaLabel)) })
}
