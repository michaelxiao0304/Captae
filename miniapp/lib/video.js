const album = require('./album')

// Commit one bounded response at a time. A background interruption can lose
// the in-flight request, but never the previous writes in this page session.
const chunkSize = 2 * 1024 * 1024
// Leave headroom on clients with a 100 MB user-file quota. WeChat's
// native temporary downloads use a separate budget for larger videos.
const userFileLimit = 96 * 1024 * 1024

// A process killed in the background cannot run the save's finally block.
function clearAbandonedVideos(wx) {
  const dirPath = wx.env?.USER_DATA_PATH
  if (!dirPath) return
  const started = Date.now()
  try {
    wx.getFileSystemManager?.().readdir?.({
      dirPath, fail() {}, success({ files }) {
        for (const name of files) {
          const match = /^captae-(\d+)-\d+\.mp4$/.exec(name)
          if (match && Number(match[1]) < started) album.removeFile(wx, dirPath + '/' + name)
        }
      },
    })
  } catch (_) { /* Cleanup must not prevent login. */ }
}

function totalSize(response, offset, last, total) {
  const { header = {}, data } = response
  const field = name => header[Object.keys(header).find(key => key.toLowerCase() === name)]
  const match = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(field('content-range'))
  if (response.statusCode !== 206 || !match || !/^video\/mp4(?:;|$)/i.test(field('content-type'))) {
    throw new Error('invalid_video')
  }
  const size = Number(match[3])
  const end = Math.min(last, size - 1)
  if (!Number.isSafeInteger(size) || size <= offset ||
      (total && total !== size) || Number(match[1]) !== offset || Number(match[2]) !== end ||
      !(data instanceof ArrayBuffer) || data.byteLength !== end - offset + 1) {
    throw new Error('invalid_video')
  }
  return size
}

function fileOperation(fs, method, options) {
  return new Promise((success, reject) => fs[method]({
    ...options, success, fail(result) {
      const detail = result.errMsg || ''
      if (result.errno === 1300202 || /file storage limit|quota exceeded/i.test(detail)) {
        return reject(new Error('user_file_limit'))
      }
      reject(new Error(/no space|disk full|enospc/i.test(detail) ? 'storage_full' : 'album_file'))
    },
  }))
}

async function receive(read, foreground) {
  for (let attempt = 0; ; attempt++) {
    await foreground()
    try { return await read() }
    catch (error) {
      if (attempt >= 2 || !['interrupted_download', 'network', 'timeout'].includes(error.message)) throw error
      // onHide can arrive just after the network error.
      await new Promise(resolve => setTimeout(resolve, 300 * (attempt + 1)))
    }
  }
}

async function transfer(fs, filePath, range, foreground, progress) {
  let offset = 0, total = 0, fd
  try {
    do {
      const last = offset + chunkSize - 1
      const response = await receive(() => range('bytes=' + offset + '-' + last), foreground)
      if (offset === 0 && response.statusCode === 200) return {} // No range support.
      total = totalSize(response, offset, last, total)
      if (total > userFileLimit) return { total }
      if (!offset) fd = (await fileOperation(fs, 'open', { filePath, flag: 'w' })).fd
      const length = response.data.byteLength
      const { bytesWritten } = await fileOperation(fs, 'write', { fd, position: offset, data: response.data })
      if (bytesWritten !== length) throw new Error('invalid_video')
      offset += length
      progress(Math.floor(offset * 100 / total))
    } while (offset < total)
    return { total, complete: true }
  } catch (error) {
    if (error.message !== 'user_file_limit') throw error
    return { total }
  } finally {
    if (fd != null) await fileOperation(fs, 'close', { fd })
  }
}

async function saveVideo(wx, { range, download, write }, { foreground = () => {}, progress = () => {} } = {}) {
  const fs = wx.getFileSystemManager?.()
  let filePath = fs?.open && fs.write && fs.close && fs.stat && fs.unlink && album.mediaPath(wx, 'video/mp4')
  try {
    const { complete, total } = filePath ? await transfer(fs, filePath, range, foreground, progress) : {}
    if (!complete && filePath) {
      await album.removeFile(wx, filePath)
      filePath = undefined
    }
    const local = complete ? filePath : await receive(() => download(progress), foreground)
    if (total) {
      const { stats } = await fileOperation(fs, 'stat', { path: local })
      if (stats.size !== total) throw new Error('invalid_video')
    }
    await foreground()
    // A failed network read can be retried. Never replay a native album write.
    await write(local)
  } finally {
    await album.removeFile(wx, filePath)
  }
}

module.exports = { saveVideo, clearAbandonedVideos }
