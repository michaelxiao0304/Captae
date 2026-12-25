// Exercise the actual page lifecycle and WeChat's setData path updates without a logged-in IDE.
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { createRequire } = require('node:module')

function createPage(api = {}, native = {}) {
  const filename = path.resolve(__dirname, '../pages/download/index.js')
  const load = createRequire(filename)
  let page
  let timer
  const scheduled = []
  const patches = []
  const modals = []
  const toasts = []
  const wx = {
    setNavigationBarTitle() {}, requirePrivacyAuthorize({ success }) { success() },
    showModal(options) { modals.push(options); options.complete?.() }, showToast(options) { toasts.push(options) }, ...native,
  }
  vm.runInNewContext(fs.readFileSync(filename, 'utf8'), {
    wx, getApp: () => ({ api }), Page: value => { page = value },
    require: name => name === '../../lib/i18n' ? { t: key => key } : load(name),
    clearTimeout() { timer = null },
    setTimeout(fn, delay) { scheduled.push(delay); timer = fn },
  }, { filename })
  page.setData = (changes, callback) => {
    patches.push(Object.keys(changes))
    for (const [key, value] of Object.entries(changes)) {
      const parts = key.replace(/\[(\d+)\]/g, '.$1').split('.')
      const prop = parts.pop()
      const parent = parts.reduce((obj, part) => obj[part], page.data)
      parent[prop] = value
    }
    if (callback) callback()
  }
  page.onLoad()
  page.visible = true
  return { page, patches, scheduled, modals, toasts, runTimer: () => timer?.() }
}

const tap = index => ({ currentTarget: { dataset: { index } } })
const tick = () => new Promise(resolve => setImmediate(resolve))
module.exports = { createPage, tap, tick }
