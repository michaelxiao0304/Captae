const config = require('./config')
const { createClient } = require('./lib/client')

App({
  onLaunch() {
    const local = wx.getAccountInfoSync().miniProgram.envVersion === 'develop' &&
      wx.getDeviceInfo().platform === 'devtools' && !config.apiBase
    this.api = createClient(wx, local ? config.simulatorBase : config.apiBase, local)
  },
})
