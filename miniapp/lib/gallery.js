// An entry number identifies source media (zero is valid). The file index is
// assigned in completion order and is only used for the authenticated file URL.
const downloading = state => state === 'download_queued' || state === 'downloading'
const isMedia = item => item.kind === 'image' || item.kind === 'video'

function displayJob(job) {
  if (!downloading(job.state) && job.state !== 'select' && job.state !== 'ready') {
    // Unsupported states from other server versions must never expose media.
    if (!['probe_queued', 'probing', 'failed'].includes(job.state)) {
      return { id: job.id, state: 'failed', error: 'task_unavailable' }
    }
    return { id: job.id, state: job.state, error: job.error, title: job.title }
  }
  const files = job.files || []
  const entries = (job.entries || []).filter(isMedia)
  // Older completed tasks may have receipts but no source list.
  if (!entries.length && job.state === 'ready') {
    files.forEach((file, index) => {
      if (isMedia(file)) entries.push({ n: file.entry ?? index + 1, kind: file.kind, index })
    })
  }
  if (!downloading(job.state) && (!entries.length || (job.state === 'ready' && !files.some(isMedia)))) {
    return { id: job.id, state: 'failed', error: 'no_media' }
  }
  return { ...job, entries, files }
}

function session() {
  return { selected: new Set(), saved: new Set(), previews: new Map() }
}

function summary(job, platform, l) {
  const entries = job.entries || []
  const images = entries.filter(entry => entry.kind === 'image').length
  const videos = entries.length - images
  return [l.sites[platform], images && l.images.replace('{n}', images),
    videos && l.videos.replace('{n}', videos)].filter(Boolean).join(' · ')
}

function cards(job, memory, l) {
  const files = new Map((job.files || []).map((file, index) => [file.entry, index]))
  const waiting = new Set(job.downloadEntries || [])
  return (job.entries || []).map(entry => {
    const { n, kind, preview } = entry
    const fileIndex = entry.index ?? files.get(n)
    const ready = fileIndex !== undefined && job.files[fileIndex]?.kind === kind
    const pending = !ready && waiting.has(n)
    const path = memory.previews.get(n)
    const type = kind === 'image' ? l.image : l.video
    return {
      n, kind, key: job.id + ':' + n, label: type + ' ' + (n || 1),
      preview: preview || '', src: path || '', previewFailed: !preview || path === '',
      ready, fileIndex: ready ? fileIndex : -1, mime: ready ? job.files[fileIndex].mime || '' : '',
      pending, saved: ready && memory.saved.has(n),
      selected: !ready && !pending && memory.selected.has(n),
      failed: !ready && !pending && !!job.downloadErrors?.[n],
    }
  })
}

function availableImages(entries) {
  return entries.filter(entry => entry.kind === 'image' && entry.ready && !entry.saved)
}

module.exports = { downloading, displayJob, session, summary, cards, availableImages }
