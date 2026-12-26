const config = require('./config')
const { createClient } = require('./lib/client')
const { clearAbandonedVideos } = require('./lib/video')

App({
  onLaunch() {
    clearAbandonedVideos(wx)
    const local = !config.apiBase && wx.getAccountInfoSync?.()?.miniProgram?.envVersion === 'develop' &&
      wx.getDeviceInfo?.()?.platform === 'devtools'
    this.api = createClient(wx, local ? config.simulatorBase : config.apiBase, local)
  },
})
