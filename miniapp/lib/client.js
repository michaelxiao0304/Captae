const album = require('./album')
const { example } = require('./links')
const { saveVideo } = require('./video')

function failure(code, errMsg = '') {
  const error = new Error(code)
  error.errMsg = errMsg
  error.retryable = !['missing_server', 'device_server_required', 'domain_not_allowed', 'tls_error', 'invalid_response'].includes(code)
  return error
}

function nativeFailure(method, result) {
  const detail = result && (result.errMsg || result.message) || ''
  let code = method === 'login' ? 'login_failed' : 'save_failed'
  if (method === 'request' || method === 'downloadFile') {
    code = 'network'
    // NSURLErrorDomain also appears in ordinary iOS network failures.
    if (result?.errno === 600003 || /fail interrupted/i.test(detail)) code = 'interrupted_download'
    else if (/\burl not in domain list\b|\bdomain (?:is )?not allowed\b/i.test(detail)) code = 'domain_not_allowed'
    else if (/ssl|tls|certificat|hand[ -]?shake|-120[0-6]/i.test(detail)) code = 'tls_error'
    else if (/timeout|timed out/i.test(detail)) code = 'timeout'
  }
  if (/no space|storage (?:limit|full)|disk full|quota exceeded|enospc|exceed.*file storage/i.test(detail)) code = 'storage_full'
  const error = failure(code, detail)
  error.method = method
  if (Number.isInteger(result?.errno)) error.errno = result.errno
  return error
}

function statusError(result) {
  const fallback = { 401: 'unauthorized', 404: 'not_found', 410: 'expired', 429: 'rate_limited', 503: 'busy' }
  return failure(result.data?.error || fallback[result.statusCode] || 'request_failed')
}

function createClient(wx, base, local) {
  let session = null
  function invoke(method, options = {}, progress) {
    return new Promise((resolve, reject) => {
      if (typeof wx[method] !== 'function') return reject(failure('upgrade'))
      const task = wx[method]({ ...options, success: resolve, fail: result => reject(nativeFailure(method, result)) })
      if (progress) task?.onProgressUpdate?.(event => progress(event.progress))
    })
  }
  function call(method, path, data, token) {
    return invoke('request', {
      url: base.replace(/\/$/, '') + '/v1' + path, method, data,
      header: token ? { Authorization: 'Bearer ' + token } : {},
    }).then(result => {
      if ([401, 429, 502, 503, 504].includes(result.statusCode)) return result
      if (!result.data || typeof result.data !== 'object' || Array.isArray(result.data)) throw failure('invalid_response')
      return result
    })
  }
  async function login() {
    if (!base || (!local && !/^https:\/\//i.test(base))) throw failure('missing_server')
    const device = wx.getDeviceInfo && wx.getDeviceInfo()
    const ip = /^https:\/\/(?:\[[^\]]+\]|(?:\d{1,3}\.){3}\d{1,3})(?::\d+)?(?:\/|$)/i.test(base)
    if (!local && device && device.platform !== 'devtools' && ip) throw failure('device_server_required')
    const code = local ? 'simulator' : (await invoke('login')).code
    if (!code) throw failure('login_failed')
    const res = await call('POST', '/session', { code })
    if (res.statusCode !== 200) throw statusError(res)
    if (typeof res.data.token !== 'string' || !res.data.token) throw failure('invalid_response')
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
      throw statusError(result)
    }
    return result
  }
  function resourceURL(id, resource, index) {
    return base.replace(/\/$/, '') + '/v1/jobs/' + id + '/' + resource + '/' + index
  }
  async function download(id, resource, index, filePath, timeout = 120000, progress) {
    const options = { timeout, ...(filePath ? { filePath } : {}) }
    const res = id === example.id
      ? await invoke('downloadFile', { ...options, url: example.url })
      : await authorized(t => invoke('downloadFile', {
        ...options, url: resourceURL(id, resource, index), header: { Authorization: 'Bearer ' + t },
      }, progress))
    const localPath = res.filePath || res.tempFilePath
    if (res.statusCode !== 200 || !localPath) throw failure('invalid_response')
    return localPath
  }
  return {
    activity(receive, end) {
      if (!wx.connectSocket || !/^https:\/\//i.test(base)) return end()
      let task, closed = false
      token().then(value => {
        if (closed) return
        task = wx.connectSocket({
          url: base.replace(/^https:/i, 'wss:').replace(/\/$/, '') + '/v1/events',
          header: { Authorization: 'Bearer ' + value },
          success() {}, fail: end,
        })
        task.onMessage(event => receive(event.data))
        task.onClose(end)
        task.onError(end)
        if (closed) task.close()
      }).catch(end)
      return () => { closed = true; task?.close() }
    },
    async request(method, path, data) {
      const res = await authorized(t => call(method, path, data, t))
      return res.data
    },
    preview(id, entry) { return download(id, 'previews', entry, undefined, 25000) },
    async save(id, index, kind, mime, options) {
      if (kind === 'video') {
        return saveVideo(wx, {
          range: bytes => authorized(t => invoke('request', {
            url: resourceURL(id, 'files', index), method: 'GET', responseType: 'arraybuffer', timeout: 60000,
            header: { Authorization: 'Bearer ' + t, Range: bytes },
          })),
          download: progress => download(id, 'files', index, undefined, 600000, progress),
          write: filePath => invoke('saveVideoToPhotosAlbum', { filePath }),
        }, options)
      }
      if (kind !== 'image') throw new Error('unsupported_media')
      const target = album.mediaPath(wx, mime)
      try {
        const filePath = await download(id, 'files', index, target)
        await album.writeImage(wx, invoke, filePath)
      } finally {
        await album.removeFile(wx, target)
      }
    },
  }
}
module.exports = { createClient }
