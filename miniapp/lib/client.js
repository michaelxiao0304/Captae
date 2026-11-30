function createClient(wx, base, local) {
  let session = null
  function invoke(method, options = {}) {
    return new Promise((resolve, reject) => wx[method]({ ...options, success: resolve, fail: reject }))
  }
  function call(method, path, data, token) {
    return invoke('request', {
      url: base.replace(/\/$/, '') + '/v1' + path, method, data,
      header: token ? { Authorization: 'Bearer ' + token } : {},
    })
  }
  async function login() {
    if (!base || (!local && !/^https:\/\//i.test(base))) throw new Error('missing_server')
    const code = local ? 'simulator' : (await invoke('login')).code
    const res = await call('POST', '/session', { code })
    if (res.statusCode !== 200 || !res.data.token) throw new Error(res.data.error || 'login_failed')
    return res.data.token
  }
  function token() {
    if (!session) session = login().catch(err => { session = null; throw err })
    return session
  }
  async function authorized(send) {
    const pending = token()
    let result = await send(await pending)
    if (result.statusCode === 401) {
      if (session === pending) session = null
      result = await send(await token())
    }
    if (result.statusCode < 200 || result.statusCode >= 300) {
      throw new Error((result.data && result.data.error) || 'request_failed')
    }
    return result
  }
  return {
    async request(method, path, data) {
      const res = await authorized(t => call(method, path, data, t))
      return res.data
    },
    async save(id, index, kind) {
      const res = await authorized(t => invoke('downloadFile', {
        url: base.replace(/\/$/, '') + '/v1/jobs/' + id + '/files/' + index,
        header: { Authorization: 'Bearer ' + t }, timeout: 120000,
      }))
      if (kind !== 'image' && kind !== 'video') throw new Error('unsupported_media')
      await invoke(kind === 'image' ? 'saveImageToPhotosAlbum' : 'saveVideoToPhotosAlbum', { filePath: res.tempFilePath })
    },
  }
}
module.exports = { createClient }
