// Only stage measurements come from the socket. State, files and permissions always come from HTTP.
const pending = new Set(['probe_queued', 'probing', 'download_queued', 'downloading'])

export function progressText(value, t) {
  if (!value) return ''
  const { stage, done, total, bytes, size } = value
  if (stage === 'previews') return t('正在生成预览') + ' · ' + done + '/' + total
  if (stage !== 'transfer' && stage !== 'convert') return ''
  let label = stage === 'convert' ? t('正在处理视频') : t('正在下载')
  if (total > 1) label += ' · ' + (done + 1) + '/' + total
  if (size && bytes) label += ' · ' + Math.floor(100 * bytes / size) + '%'
  else if (bytes) label += ' · ' + (bytes < 1048576 ? Math.ceil(bytes / 1024) + ' KiB' : (bytes / 1048576).toFixed(1) + ' MiB')
  return label
}

export function createActivity(open, refresh, paint) {
  let connection, expected, retryAt = 0

  function stop() {
    const old = connection
    connection = null
    old?.close?.()
  }
  function watch(jobs) {
    expected = new Map(jobs.filter(j => pending.has(j.state)).map(j => [j.id, j]))
    if (!expected.size) return stop()
    if (!open || connection || Date.now() < retryAt) return
    const current = { online: false }
    connection = current
    function lost() {
      if (connection !== current) return
      retryAt = Date.now() + 8000
      stop()
      if (current.online) refresh()
    }
    function receive(text) {
      if (connection !== current) return
      let active
      try { active = JSON.parse(text).active } catch { return lost() }
      if (!Array.isArray(active) || active.some(item => !item || typeof item.id !== 'string')) return lost()
      current.online = true
      if (active.length !== expected.size || active.some(item => {
        const job = expected.get(item.id)
        return !job || job.state !== item.state || (job.files?.length || 0) !== item.completed
      })) return refresh()
      paint(active)
    }
    try {
      current.close = open(receive, lost)
      if (connection !== current) current.close?.()
    } catch { lost() }
  }
  return { watch, stop, online: () => !!connection?.online }
}
