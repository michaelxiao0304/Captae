export function isAppleMobile(nav) {
  return /iPhone|iPad|iPod/i.test(nav.userAgent || '') ||
    (/Macintosh/i.test(nav.userAgent || '') && nav.maxTouchPoints > 1)
}

export function isMobile(nav) {
  return isAppleMobile(nav) || /Android/i.test(nav.userAgent || '')
}

export function canShareFiles(nav, secure, file) {
  const files = Array.isArray(file) ? file : [file]
  if (!secure || !nav.share || !nav.canShare || !files.length || files.some(f => !(f instanceof File))) return false
  try { return nav.canShare({ files }) } catch { return false }
}

// Call synchronously from the second tap, after the file has finished loading.
export function shareFile(nav, file) {
  return nav.share({ files: Array.isArray(file) ? file : [file] }).then(() => 'shared', error => {
    if (error.name === 'AbortError') return 'cancelled'
    throw error
  })
}

export function imageFiles(job, entries) {
  return (job.files || []).map((file, index) => ({ file, index }))
    .filter(({ file }) => file.kind === 'image' && (!entries || entries.includes(file.entry)))
}

export function imageFileUrl(job, image) {
  return './api/jobs/' + job.id + '/files/' + image.index
}

export function imageDownloadLink(job, image) {
  const link = document.createElement('a')
  link.href = imageFileUrl(job, image)
  link.download = 'captae-' + job.id.slice(0, 8) + '-' + image.file.name
  return link
}

// Native downloads keep files separate and avoid buffering every image in browser memory.
// This starts requests; the browser may ask to allow multiple downloads. It cannot confirm disk writes.
export function downloadImages(job, images) {
  for (const image of images) {
    const link = imageDownloadLink(job, image)
    document.body.append(link); link.click(); link.remove()
  }
}

// Keep mobile sharing memory bounded. Larger originals can still be downloaded individually.
/**
 * @param {import('./src/types').Job} job
 * @param {import('./src/types').ImageFile[]} images
 * @param {{signal?: AbortSignal, progress?: (done: number, total: number) => void, fetcher?: typeof fetch, maxBytes?: number}} options
 */
export async function loadImageFiles(job, images, { signal, progress = (_done, _total) => {}, fetcher = fetch, maxBytes = 64 * 1024 * 1024 } = {}) {
  const files = []
  let bytes = 0
  for (const { file, index } of images) {
    const response = await fetcher(imageFileUrl(job, { index }) + '?inline=1', { credentials: 'same-origin', signal })
    if (!response.ok || response.headers.get('Content-Type')?.split(';')[0] !== file.mime) throw new Error('network')
    if (bytes + Number(response.headers.get('Content-Length') || 0) > maxBytes) {
      await response.body?.cancel(); throw new Error('too_large')
    }
    const reader = response.body.getReader(), chunks = []
    try {
      while (true) {
        signal?.throwIfAborted()
        const { done, value } = await reader.read()
        if (done) break
        bytes += value.byteLength
        if (bytes > maxBytes) throw new Error('too_large')
        chunks.push(value)
      }
    } finally { await reader.cancel() }
    files.push(new File(chunks, 'captae-' + job.id.slice(0, 8) + '-' + file.name, { type: file.mime }))
    progress(files.length, images.length)
  }
  return files
}
