// Chinese source strings are the keys, following docs/I18N.md.
const english = require('./en')
function t(source) {
  const language = wx.getAppBaseInfo?.()?.language || 'zh_CN'
  return /^zh/i.test(language) ? source : (english[source] || source)
}
module.exports = { t }
