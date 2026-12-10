export function isMobile(nav) {
  return /Android|iPhone|iPad|iPod/i.test(nav.userAgent || '') ||
    (/Macintosh/i.test(nav.userAgent || '') && nav.maxTouchPoints > 1)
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

export function imageArchiveUrl(job, images) {
  return './api/jobs/' + job.id + '/archive?images=' + images.map(({ file }) => file.entry).join(',')
}

// Keep mobile memory bounded. Larger originals remain available in the server ZIP.
export async function loadImageFiles(job, images, { signal, progress = () => {}, fetcher = fetch, maxBytes = 64 * 1024 * 1024 } = {}) {
  const files = []
  let bytes = 0
  for (const { file, index } of images) {
    const response = await fetcher('./api/jobs/' + job.id + '/files/' + index + '?inline=1', { credentials: 'same-origin', signal })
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
