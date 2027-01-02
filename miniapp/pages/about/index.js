const { t } = require('../../lib/i18n')
const { buildVersion } = require('../../config')

function currentVersion() {
  try {
    const info = wx.getAccountInfoSync?.()?.miniProgram
    if (info?.envVersion === 'release' && info.version) return info.version
  } catch {
    // Account information may be unavailable in older clients.
  }
  return buildVersion
}

Page({
  onLoad() {
    wx.setNavigationBarTitle({ title: t('关于') })
    this.setData({ version: currentVersion() })
  },
})
