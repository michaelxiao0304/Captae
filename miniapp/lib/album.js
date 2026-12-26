const extensions = new Map([['image/jpeg', 'jpg'], ['image/png', 'png'], ['image/gif', 'gif'], ['video/mp4', 'mp4']])
let sequence = 0

// The server's file URL ends in a numeric index. Give WeChat an explicit
// local filename based on the receipt, never on a user-supplied path.
function mediaPath(wx, mime) {
  const ext = extensions.get(mime)
  if (!ext || !wx.env?.USER_DATA_PATH || !wx.getFileSystemManager) return
  return wx.env.USER_DATA_PATH + '/captae-' + Date.now() + '-' + (++sequence) + '.' + ext
}

async function removeFile(wx, filePath) {
  if (!filePath) return
  // Cleanup must not turn a completed album write into a second save on retry.
  try {
    const fs = wx.getFileSystemManager()
    await new Promise(resolve => fs.unlink({ filePath, success: resolve, fail: resolve }))
  } catch (_) {}
}

function systemDenied(wx) {
  try { return wx.getAppAuthorizeSetting?.()?.albumAuthorized === 'denied' }
  catch (_) { return false }
}

function permissionIssue(wx, error, fallback) {
  const detail = error?.errMsg || error?.message || ''
  if (error?.errno === 112 || /(?:not|needs? to be) declared.*privacy|privacy.*not declared|未声明.*隐私|隐私.*未声明/i.test(detail)) return 'privacy_missing'
  if (fallback === 'privacy_denied' || /privacy|隐私/i.test(detail)) return 'privacy_denied'
  if (/system (?:deny|denied|permission)|系统.*权限/i.test(detail) || systemDenied(wx)) return 'system_denied'
  if (/cancel|取消/i.test(detail)) return 'save_cancelled'
  if (/auth (?:deny|denied)|authorize:fail|permission denied|未授权/i.test(detail)) return 'album_denied'
  return fallback
}

function reason(wx, err) {
  if (err.message !== 'save_failed') return err.message
  const detail = err.errMsg || ''
  const issue = permissionIssue(wx, err)
  if (issue) return issue
  if (/invalid (?:file|image)|file (?:not found|type|format)|no such file|decode/i.test(detail)) return 'album_file'
  return 'save_failed'
}

async function authorize(wx) {
  if (!wx.requirePrivacyAuthorize) throw new Error('upgrade')
  function request(method, fallback, options = {}) {
    return new Promise((success, reject) => wx[method]({
      ...options, success, fail(result) {
        const error = new Error(permissionIssue(wx, result, fallback))
        error.method = method
        if (Number.isInteger(result?.errno)) error.errno = result.errno
        reject(error)
      },
    }))
  }
  await request('requirePrivacyAuthorize', 'privacy_denied')
  if (wx.authorize) await request('authorize', 'album_denied', { scope: 'scope.writePhotosAlbum' })
}

function fileFailure(code) {
  return code === 'album_file' || code === 'save_failed'
}

async function writeImage(wx, invoke, filePath) {
  try {
    await invoke('saveImageToPhotosAlbum', { filePath })
  } catch (error) {
    // Retry just the rejected file with its explicit media type on newer clients.
    if (!fileFailure(reason(wx, error)) || !wx.saveMediaToPhotosAlbum ||
        (wx.canIUse && !wx.canIUse('saveMediaToPhotosAlbum'))) throw error
    await invoke('saveMediaToPhotosAlbum', { sources: [{ type: 'image', filePath }] })
  }
}

module.exports = { mediaPath, removeFile, reason, authorize, fileFailure, writeImage }
