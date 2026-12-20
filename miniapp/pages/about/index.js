const { t } = require('../../lib/i18n')

Page({
  onLoad() {
    wx.setNavigationBarTitle({ title: t('关于') })
    this.setData({
      title: t('多媒体助手'), source: t('开源代码'),
      transfer: t('读取 X、Instagram、Threads 或 TikTok 时，分享链接、随机任务编号和素材由新加坡 AWS 处理，约 1 小时后过期。'),
    })
  },
})
