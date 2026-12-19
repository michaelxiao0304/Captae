const { t } = require('../../lib/i18n')

Page({
  onLoad() {
    wx.setNavigationBarTitle({ title: t('关于') })
    this.setData({ title: t('多媒体助手'), source: t('开源代码') })
  },
})
