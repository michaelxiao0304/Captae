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
export async function shareFile(nav, file) {
  try {
    await nav.share({ files: Array.isArray(file) ? file : [file] })
    return 'shared'
  } catch (error) {
    if (error?.name === 'AbortError') return 'cancelled'
    throw error
  }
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

// Chromium checks these limits in share(), even when canShare() accepted the files.
export function imageShareLimits(nav) {
  return /Android/i.test(nav.userAgent) && /Chrom(e|ium)\//i.test(nav.userAgent)
    ? { maxFiles: 10, maxBytes: 50 * 1024 * 1024 }
    : { maxFiles: Infinity, maxBytes: 64 * 1024 * 1024 }
}

// A null result marks a size boundary. Network errors must never truncate a batch.
async function readImage(response, mime, remaining, signal) {
  if (!response.ok || !response.body || response.headers.get('Content-Type')?.split(';')[0] !== mime) throw new Error('network')
  const length = Number(response.headers.get('Content-Length'))
  const reader = response.body.getReader(), chunks = []
  let bytes = 0
  try {
    if (length > remaining) return null
    while (true) {
      signal?.throwIfAborted?.()
      const { done, value } = await reader.read()
      if (done) break
      bytes += value.byteLength
      if (bytes > remaining) return null
      chunks.push(value)
    }
  } finally { await reader.cancel() }
  if (!bytes || (length && !response.headers.has('Content-Encoding') && length !== bytes)) throw new Error('network')
  return chunks
}

// Prepare one bounded group. Resume at files.length only after the user shares it.
/**
 * @param {import('./src/types').Job} job
 * @param {import('./src/types').ImageFile[]} images
 * @param {{signal?: AbortSignal, progress?: (done: number, total: number) => void, fetcher?: typeof fetch, maxBytes?: number, maxFiles?: number}} options
 */
export async function loadImageFiles(job, images, { signal, progress, fetcher = fetch, maxBytes = 64 * 1024 * 1024, maxFiles = Infinity } = {}) {
  const files = []
  let remaining = maxBytes
  const group = images.slice(0, maxFiles)
  for (const { file, index } of group) {
    const response = await fetcher(imageFileUrl(job, { index }) + '?inline=1', { credentials: 'same-origin', signal })
    const chunks = await readImage(response, file.mime, remaining, signal)
    if (!chunks) {
      if (!files.length) throw new Error('too_large')
      break
    }
    const original = new File(chunks, 'captae-' + job.id.slice(0, 8) + '-' + file.name, { type: file.mime })
    files.push(original)
    remaining -= original.size
    progress?.(files.length, group.length)
    if (!remaining) break
  }
  return files
}
